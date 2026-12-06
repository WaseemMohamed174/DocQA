# ============== [DOCUMENTS ROUTES] ==============
# Routes only: receive the request, call ONE service, return the unified envelope.

from fastapi import APIRouter, Request, UploadFile

from core.errors import ConflictError, NotFoundError, ValidationError
from database.queries import documents as documents_queries
from database.queries import jobs as jobs_queries
from services import jobs_service, storage_service
from services.ai import outline_service
from services.pipeline import run_ingest_job
from shared.constants import MAX_UPLOAD_BYTES, STAGE_EXTRACT

router = APIRouter(prefix="/api/documents", tags=["documents"])

# C30 (V1): multipart overhead (boundary + part headers) on top of the declared body
# size - generous, the bounded read stays the real gate.
_UPLOAD_HEADER_SLACK = 1024 * 1024


@router.post("")
def upload_document(request: Request, file: UploadFile):
    """C30 (V1): the 500 MB cap is enforced BEFORE the body enters memory - an early
    declared Content-Length check (a 1 GB upload is refused with ZERO bytes read) plus
    a bounded read of MAX_UPLOAD_BYTES + 1 bytes and the SAME unified ValidationError
    the size check always raised. The cap value stays in shared/constants.py (FR-34)."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES + _UPLOAD_HEADER_SLACK:
        raise storage_service.size_limit_error()
    content = file.file.read(MAX_UPLOAD_BYTES + 1)   # bounded: never more than cap + 1
    if len(content) > MAX_UPLOAD_BYTES:
        raise storage_service.size_limit_error()
    safe_name, ext = storage_service.validate_upload(file.filename or "", len(content), content)
    duplicate = storage_service.find_duplicate(content)
    language = storage_service.detect_language_preview(content)
    if duplicate is not None and duplicate["status"] != "failed":
        return {
            "ok": True,
            "data": {
                "document_id": duplicate["id"],
                "job_id": None,
                "message": "duplicate: an identical document is already in the system",
            },
            "error": None,
        }
    # C26 (J1): a busy worker is rejected BEFORE any row is written (spawn stays the
    # atomic backstop for the race between this pre-check and the spawn).
    jobs_service.ensure_free("ingest")   # reading a file never needs the model: a running generation does not block it
    if duplicate is not None:
        # same content, previous ingest failed: reuse the row and retry the ingest
        doc_id = duplicate["id"]
        stored = storage_service.store_upload(safe_name, content, ext, doc_id)
        documents_queries.documents_update_status(doc_id, "uploaded")
        job_id = _spawn_ingest(doc_id, stored, ext, language)
        return {"ok": True, "data": {"document_id": doc_id, "job_id": job_id,
                                     "message": "retry: the previous ingest failed"},
                "error": None}
    doc_id = documents_queries.documents_next_id()
    stored = storage_service.store_upload(safe_name, content, ext, doc_id)
    documents_queries.documents_insert(
        safe_name, ext, len(content), storage_service.sha256_bytes(content),
        str(stored), language, doc_id,
    )
    job_id = _spawn_ingest(doc_id, stored, ext, language)
    return {
        "ok": True,
        "data": {"document_id": doc_id, "job_id": job_id, "message": "upload accepted"},
        "error": None,
    }


def _spawn_ingest(doc_id: str, stored, ext: str, language: str) -> str:
    """C26 (J1/J2): insert the job row and spawn atomically. A rejection leaves NO
    orphan job row (spawn deletes the loser row) and marks the document 'failed'
    with the readable conflict line - the retry path keys on status == 'failed', so
    the upload stays retryable instead of stuck on 'uploaded' forever."""
    job_id = jobs_queries.jobs_insert("ingest", doc_id, None, STAGE_EXTRACT, 5)
    try:
        jobs_service.spawn(job_id,
                           lambda: run_ingest_job(job_id, doc_id, str(stored), ext, language))
    except ConflictError as exc:
        documents_queries.documents_update_status(doc_id, "failed", exc.user_message)
        raise
    return job_id


@router.get("")
def list_documents():
    listing = documents_queries.documents_list()
    return {"ok": True, "data": {"items": [_row(r) for r in listing["items"]],
                                 "total": listing["total"]}, "error": None}


@router.get("/{doc_id}/outline")
def get_outline(doc_id: str):
    """The stored outline (FR-29) - the UI previews it and the harness picks one
    section for light-weight e2e runs on slow CPU models."""
    outline = outline_service.load_outline(doc_id)
    if outline is None:
        raise NotFoundError("no stored outline for this document")
    return {"ok": True, "data": outline, "error": None}


@router.delete("/{doc_id}")
def delete_document(doc_id: str):
    """Deleting a document deletes EVERYTHING made from it (chunks, runs, questions, stats -
    the FK cascade). A document with a job still queued/running is refused (409): the
    thread would otherwise write into rows that no longer exist."""
    if documents_queries.documents_get_by_id(doc_id) is not None \
            and jobs_queries.jobs_active_for_document(doc_id) > 0:
        raise ConflictError("this file has a job in progress - cancel it first")
    deleted = documents_queries.documents_delete(doc_id)
    if not deleted:
        raise ValidationError("document not found")
    return {"ok": True, "data": {"deleted": True}, "error": None}


def _row(row) -> dict:
    return dict(row)
