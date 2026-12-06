# ============== [GENERATION ROUTES] ==============
# The generate endpoint inserts the run + job rows and spawns the thread (FR-33);
# the response returns immediately. Limits are enforced server-side (FR-14).
# C32 (D10): the limits are SETTINGS read at call time; empty sections (= the e2e
# contract) cap to the first min(len(outline), max_sections) sections of the stored
# outline (FR-14 finally reaches the engine) and the truncation is recorded in the
# job's own message; explicit duplicates dedupe in order before total_planned.

from fastapi import APIRouter
from pydantic import BaseModel

from core.errors import ConflictError, ValidationError
from database.queries import jobs as jobs_queries
from database.queries import runs as runs_queries
from schemas.requests import GenerateRequest, effective_per_section, effective_max_sections
from services import jobs_service, live_metrics
from services.pipeline import run_generate_job
from shared.constants import STAGE_GENERATE

router = APIRouter(prefix="/api", tags=["generation"])


class ThinkingSwitch(BaseModel):
    enabled: bool
    restart: bool = False   # the owner confirmed: stop the question being written now and redo it


@router.post("/generate/thinking")
def set_thinking(body: ThinkingSwitch):
    """The Thinking-mode switch flipped DURING a run. restart=true (sent only after the
    owner confirmed the dialog) stops the call that is streaming right now - the same
    question starts again from its beginning in the new mode. Without restart the new
    value simply applies to the next call."""
    restarted = live_metrics.set_thinking(body.enabled, restart=body.restart)
    return {"ok": True, "data": {"thinking": live_metrics.thinking_enabled(),
                                 "restarted": restarted}, "error": None}


@router.post("/documents/{doc_id}/generate")
def generate(doc_id: str, request: GenerateRequest):
    try:
        request.validate_limits()
    except ValueError as exc:
        raise ValidationError(str(exc))
    from services.ai import outline_service
    from database.queries import documents as documents_queries
    document = documents_queries.documents_get_by_id(doc_id)
    if document is None:
        raise ValidationError("document not found")
    outline = outline_service.load_outline(doc_id)
    if outline is None and document["status"] not in documents_queries.READY_STATUSES:
        # no outline yet = the job will read the stored chunks: the upload must be done
        raise ValidationError("the document is not ready yet - wait for the upload to finish")
    known = [s.get("id") for s in (outline or {}).get("sections", []) if s.get("id")]
    truncated_note = None
    wanted = request.section_count or effective_max_sections()
    if request.sections:
        unknown = [s for s in request.sections if s not in known]
        if unknown:
            raise ValidationError(f"unknown sections: {', '.join(unknown)}")
        # D10-د: duplicates dedupe IN ORDER before any counting
        sections = list(dict.fromkeys(request.sections))
    elif known:
        # empty list = the stored outline, CAPPED (D10-ب) by the form's section_count
        # (F31) or the settings limit.
        sections = known[:min(wanted, effective_max_sections())]
        if len(sections) < len(known) and request.section_count is None:
            truncated_note = (
                f"the outline has {len(known)} sections - the run covers the first "
                f"{len(sections)} (the settings limit)")
    else:
        # F31: no outline yet. The upload never calls the LLM; the outline is built by
        # the generation job itself (stage 'outline'), then the first `wanted` sections
        # are generated. The planned total here is the upper bound and is corrected by
        # the job as soon as the real section count is known.
        sections = []
    types = list(dict.fromkeys(request.types))   # D10-د: order-preserving dedupe
    per_section = effective_per_section(request.per_section)   # D10-ج: the SETTING default
    total = _total_planned(sections or [None] * min(wanted, effective_max_sections()),
                           types, per_section)
    jobs_service.ensure_free()   # C26 (J1): a busy worker is rejected BEFORE any row
    run_id = runs_queries.runs_insert(
        doc_id, _current_model_tag(), sections, types,
        per_section, request.language, total,
    )
    job_id = jobs_queries.jobs_insert("generate", doc_id, run_id, STAGE_GENERATE, total,
                                      note=truncated_note)
    try:
        jobs_service.spawn(job_id, lambda: _run(job_id, run_id, doc_id, sections, types,
                                                per_section, request, wanted))
    except ConflictError:
        runs_queries.runs_delete(run_id)   # C26 (J1): no orphan run behind a rejected start
        raise
    return {"ok": True, "data": {"run_id": run_id, "job_id": job_id}, "error": None}


def _run(job_id: str, run_id: str, doc_id: str, sections: list[str], types: list[str],
         per_section: int, request: GenerateRequest, section_count: int | None = None) -> None:
    settings = _generation_settings()
    run_generate_job(
        job_id, run_id, doc_id, sections, types,
        per_section, request.language,
        settings["temperature"], settings["retry_count"], settings["max_tokens"],
        section_count=section_count, thinking=request.thinking,
    )


def _generation_settings() -> dict:
    from services import settings_service
    return {
        "temperature": float(settings_service.get_value("generation.temperature")),
        "retry_count": int(settings_service.get_value("generation.retry_count")),
        "max_tokens": int(settings_service.get_value("generation.max_tokens")),
    }


def _current_model_tag() -> str:
    from core.config import load_selected_model
    return load_selected_model()


def _total_planned(sections: list[str], types: list[str], per_section: int) -> int:
    """sections arrive RESOLVED (validated against the stored outline, deduped and
    capped) - the planned units are simply sections x types x per_section."""
    return max(1, len(sections) * len(types) * per_section)
