# tests/test_F24_stale_and_cancel.py
# CORE_FEATURE: F24
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 180
# CORE_TITLE: C33 D13 + F31: stale recovery repairs the linked state; the upload never calls the LLM; a cancel works INSIDE the (lazy) outline
"""Scratch-DB proofs for the two PROBE-proven F24 bugs and the coverage gaps:

1. stale_recovery_repairs_runs_and_documents - recover_stale used to cancel ONLY the
   job rows: the linked run stayed 'running' (DELETE /api/runs 409 forever) and a
   mid-ingest document stayed stuck in its pre-outline status (the C31 D6 guard made
   the deadlock permanent). D13-a repairs BOTH in the SAME transaction.
2. cancel_inside_outline_stops_llm_calls - F31: the outline is built by the GENERATION
   job (the upload no longer calls the LLM). A cancel landing during build_outline used
   to be ignored until every LLM call finished (PROBE: cancel at call 3, 11 calls ran).
   D13-b checks should_stop BEFORE every LLM call: the run + job end 'cancelled', no
   outline is stored and the document stays READY (it was never at fault).
3. cancel_before_outline_marks_document - a cancel landing during extract/chunk left
   the document 'uploaded' forever (PROBE-proven). D13-c marks it failed.
4. ingest_all_four_formats_with_scripted_client - pdf/docx/txt/md through the REAL
   extract -> chunk -> ready pipeline (F31: ZERO LLM calls, no outline yet).
5. malformed_upload_leaves_failed_document_no_chunks - broken bytes fail the document
   with a READABLE message (no traceback, no class name) and ZERO stored chunks.
"""
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f24_d13.db"

from database.init_db import initialize  # noqa: E402

initialize()

import services.pipeline as pipeline_module  # noqa: E402
from backend.api.runs import delete_run  # noqa: E402
from database.queries import chunks as chunks_queries  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402
from database.queries import jobs as jobs_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from database.queries.app_state import app_state_get  # noqa: E402
from services import jobs_service, stats_service  # noqa: E402
from services.pipeline import run_ingest_job  # noqa: E402
from shared.constants import DOC_STRUCTURE_PREFIX  # noqa: E402

TMP = Path(tempfile.mkdtemp())


def outline_stored(doc_id: str) -> bool:
    return app_state_get(f"{DOC_STRUCTURE_PREFIX}{doc_id}") is not None


def readable(message: str) -> bool:
    """The C17 contract: one clean line - no traceback, no exception class name."""
    import re
    return bool(message) and "Traceback" not in message \
        and not re.search(r"[A-Z][A-Za-z_]+Error", message) and "\n" not in message


class ScriptedIngestLLM:
    """The ingest double: sleeps briefly per call, answers summaries and the outline.
    on_call fires BEFORE returning so a cancel can land while a call is in flight."""

    def __init__(self, on_call=None, delay: float = 0.15):
        self.calls = 0
        self.on_call = on_call
        self.delay = delay

    def ask_json(self, system_prompt, user_prompt, max_tokens, temperature, json_mode=True):
        self.calls += 1
        time.sleep(self.delay)
        if self.on_call:
            self.on_call(self.calls)
        if json_mode:
            payload = json.dumps({"title": "Probe doc", "language": "en", "sections": [
                {"title": "Section one", "questions": 2},
                {"title": "Section two", "questions": 1}]})
            return type("R", (), {"text": payload, "tokens_generated": 12,
                                  "tokens_per_sec": 25.0})()
        return type("R", (), {"text": "a short summary line", "tokens_generated": 5,
                              "tokens_per_sec": 20.0})()


def run_ingest_with(llm, job_id: str, doc_id: str, path: Path, ext: str,
                    via_runner: bool = False) -> None:
    """The REAL pipeline with the scripted client injected (no daemon anywhere).
    via_runner=True goes through jobs_service.spawn so _run_wrapped's terminal
    handling runs too (the cancel guard on the job row); the default calls the
    pipeline function directly (the doc-side contract)."""
    pipeline_module.make_llm_client = lambda: llm
    if via_runner:
        jobs_service.spawn(job_id, lambda: run_ingest_job(job_id, doc_id, str(path),
                                                          ext, "en"))
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            status = jobs_queries.jobs_get_by_id(job_id)["status"]
            if status in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        else:
            raise AssertionError("the ingest job never reached a terminal state")
    else:
        run_ingest_job(job_id, doc_id, str(path), ext, "en")


def long_fixture(min_chunks: int = 8) -> Path:
    """A document that chunks into >= min_chunks pieces (the summaries path)."""
    text = "\n\n".join(
        f"# Chapter {index}\n\n" + ("photosynthesis converts light into energy. " * 30)
        for index in range(min_chunks))
    path = TMP / f"big_{time.monotonic_ns()}.txt"
    path.write_text(text, encoding="utf-8")
    return path


def minimal_pdf(text: str) -> bytes:
    """A ONE-PAGE pdf built by hand (no fixture library): one Helvetica Tj stream,
    xref offsets computed here. pypdf reads it with extract_text()."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("utf-8")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >> stream\n" + stream
        + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{index} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_at}\n%%EOF\n").encode()
    return bytes(out)


# ==================== 1) stale recovery repairs the linked state ====================
doc_run = documents_queries.documents_insert("ghost.txt", ".txt", 3, "sha-f24-a",
                                             "/tmp/ghost.txt", "en")
run_ghost = runs_queries.runs_insert(doc_run, "lfm3:1.7b", ["sec_1"], ["mcq"], 1, "en", 5)
runs_queries.runs_update_status(run_ghost, "running")
job_ghost = jobs_queries.jobs_insert("generate", doc_run, run_ghost, "generate", 5)

doc_upload = documents_queries.documents_insert("stuck_uploaded.txt", ".txt", 3,
                                                "sha-f24-b", "/tmp/stuck_up.txt", "en")
jobs_queries.jobs_insert("ingest", doc_upload, None, "extract", 5)
doc_processing = documents_queries.documents_insert("stuck_processing.txt", ".txt", 3,
                                                    "sha-f24-c", "/tmp/stuck_pr.txt", "en")
documents_queries.documents_update_status(doc_processing, "processing")
jobs_queries.jobs_insert("ingest", doc_processing, None, "extract", 5)
doc_outline = documents_queries.documents_insert("stuck_outline.txt", ".txt", 3,
                                                 "sha-f24-d", "/tmp/stuck_ou.txt", "en")
documents_queries.documents_update_status(doc_outline, "outline_ready")
jobs_queries.jobs_insert("ingest", doc_outline, None, "outline", 5)

# the untouched controls: a DONE run and a READY document whose jobs are terminal
doc_done = documents_queries.documents_insert("done.txt", ".txt", 3, "sha-f24-e",
                                              "/tmp/done.txt", "en")
run_done = runs_queries.runs_insert(doc_done, "lfm3:1.7b", ["sec_1"], ["mcq"], 1, "en", 5)
runs_queries.runs_update_status(run_done, "done")
doc_ready = documents_queries.documents_insert("ready.txt", ".txt", 3, "sha-f24-f",
                                               "/tmp/ready.txt", "en")
documents_queries.documents_update_status(doc_ready, "ready")

recovered = jobs_service.recover_stale()
assert isinstance(recovered, int) and recovered == 4, \
    f"the return stays the JOB count (int), got {recovered!r}"
assert jobs_queries.jobs_get_by_id(job_ghost)["status"] == "cancelled"
assert runs_queries.runs_get_by_id(run_ghost)["status"] == "cancelled", \
    "D13-a: the linked run must read cancelled, not stay a ghost"
for doc_id in (doc_upload, doc_processing, doc_outline):
    row = documents_queries.documents_get_by_id(doc_id)
    assert row["status"] == "failed", f"{doc_id}: stuck {row['status']!r} - D13-a failed it"
    assert readable(row["error"]), f"the stale message is not readable: {row['error']!r}"
    assert "interrupted by a restart" in row["error"], row["error"]
    assert "upload it again" in row["error"], row["error"]
assert runs_queries.runs_get_by_id(run_done)["status"] == "done", \
    "a DONE run is never touched"
assert documents_queries.documents_get_by_id(doc_ready)["status"] == "ready", \
    "a READY document is never touched"
live = stats_service.live_stats()
assert live["active"] is False, \
    f"live_stats still reports an active ghost run: {live['run_id']}"
delete_run(run_ghost)   # the C31 D6 guard passes now - the deadlock is gone
print("PASS stale_recovery_repairs_runs_and_documents")

# ==================== 2) a cancel INSIDE the outline stops the LLM calls ============
# F31: ingest first (no LLM), then the GENERATION job builds the outline and is cancelled.
doc_cancel = documents_queries.documents_insert("cancel_mid.txt", ".txt", 3,
                                                "sha-f24-g", "/tmp/cancel_mid.txt", "en")
big = long_fixture(8)
job_ingest = jobs_queries.jobs_insert("ingest", doc_cancel, None, "extract", 3)
llm_ingest = ScriptedIngestLLM()
run_ingest_with(llm_ingest, job_ingest, doc_cancel, big, ".txt")
assert llm_ingest.calls == 0, f"F31: the upload must never call the LLM, got {llm_ingest.calls}"
assert documents_queries.documents_get_by_id(doc_cancel)["status"] == "ready"
assert not outline_stored(doc_cancel), "F31: no outline exists before the first generation"
run_cancel = runs_queries.runs_insert(doc_cancel, "lfm3:1.7b", [], ["mcq"], 1, "en", 1)
job_cancel = jobs_queries.jobs_insert("generate", doc_cancel, run_cancel, "generate", 1)


def cancel_during_first_call(_call_index: int) -> None:
    jobs_queries.jobs_cancel(job_cancel)   # the user clicks cancel mid-call


llm = ScriptedIngestLLM(on_call=cancel_during_first_call)
pipeline_module.make_llm_client = lambda: llm
jobs_service.spawn(job_cancel, lambda: pipeline_module.run_generate_job(
    job_cancel, run_cancel, doc_cancel, [], ["mcq"], 1, "en", 0.2, 1, 300, section_count=1))
deadline = time.monotonic() + 90
while time.monotonic() < deadline:
    if jobs_queries.jobs_get_by_id(job_cancel)["status"] in ("done", "failed", "cancelled"):
        break
    time.sleep(0.05)
else:
    raise AssertionError("the generation job never reached a terminal state")
deadline = time.monotonic() + 30
while jobs_service.active_count() and time.monotonic() < deadline:
    time.sleep(0.05)   # the thread closes AFTER the row flips
assert llm.calls <= 2, \
    f"D13-b: at most ONE in-flight call may finish after a cancel, got {llm.calls}"
assert runs_queries.runs_get_by_id(run_cancel)["status"] == "cancelled", \
    "F31: a cancel inside the outline must leave the run cancelled"
assert not outline_stored(doc_cancel), "no outline may be stored on a cancelled run"
assert documents_queries.documents_get_by_id(doc_cancel)["status"] == "ready", \
    "F31: the document stays ready - a cancelled generation is not an ingest failure"
assert jobs_queries.jobs_get_by_id(job_cancel)["status"] == "cancelled", \
    "the user's cancel survives the runner's terminal write (never regress)"
print("PASS cancel_inside_outline_stops_llm_calls")

# ==================== 3) a cancel BEFORE the outline marks the document =============
doc_early = documents_queries.documents_insert("cancel_early.txt", ".txt", 3,
                                               "sha-f24-h", "/tmp/cancel_early.txt", "en")
job_early = jobs_queries.jobs_insert("ingest", doc_early, None, "extract", 5)
jobs_queries.jobs_cancel(job_early)   # cancelled before the thread even starts
llm2 = ScriptedIngestLLM()
run_ingest_with(llm2, job_early, doc_early, long_fixture(2), ".txt")
assert llm2.calls == 0, f"no LLM call may run on a cancelled job, got {llm2.calls}"
row = documents_queries.documents_get_by_id(doc_early)
assert row["status"] == "failed", \
    f"D13-c: a pre-outline cancel must fail the document, got {row['status']!r}"
assert row["error"] and "ingest cancelled" in row["error"], row["error"]
print("PASS cancel_before_outline_marks_document")

# ============== 4) all four formats through the REAL scripted pipeline =============
from docx import Document as DocxDocument  # noqa: E402

fixtures: dict[str, Path] = {}
plain = "# Photosynthesis\n\nLight energy becomes chemical energy inside the leaf.\n\n" \
    "# Genetics\n\nDNA encodes hereditary information for the cell.\n"
fixtures[".txt"] = TMP / "four.txt"; fixtures[".txt"].write_text(plain, encoding="utf-8")
fixtures[".md"] = TMP / "four.md"; fixtures[".md"].write_text(plain, encoding="utf-8")
docx_path = TMP / "four.docx"
docx_doc = DocxDocument()
docx_doc.add_paragraph("Photosynthesis")
docx_doc.add_paragraph("Plants convert light energy into chemical energy inside the leaf.")
docx_doc.add_paragraph("Genetics")
docx_doc.add_paragraph("DNA encodes hereditary information for the cell.")
docx_doc.save(str(docx_path))
fixtures[".docx"] = docx_path
pdf_path = TMP / "four.pdf"
pdf_path.write_bytes(minimal_pdf(
    "Photosynthesis: plants convert light energy into chemical energy inside the leaf. "
    "Genetics: DNA encodes hereditary information for the cell."))
fixtures[".pdf"] = pdf_path

for ext, path in fixtures.items():
    doc_id = documents_queries.documents_insert(
        f"four{ext}", ext, path.stat().st_size, f"sha-four-{ext}", str(path), "en")
    job_id = jobs_queries.jobs_insert("ingest", doc_id, None, "extract", 5)
    llm_format = ScriptedIngestLLM(delay=0.0)
    run_ingest_with(llm_format, job_id, doc_id, path, ext)
    row = documents_queries.documents_get_by_id(doc_id)
    assert row["status"] == "ready", f"{ext}: the pipeline never reached ready: {row['status']!r} {row['error']!r}"
    assert row["chunk_count"] > 0, f"{ext}: zero chunks stored"
    assert not outline_stored(doc_id), f"{ext}: F31 - the upload must not build an outline"
    assert llm_format.calls == 0, f"{ext}: F31 - the upload must not call the LLM"
    print(f"  format {ext}: extract -> chunk -> ready OK (no LLM)")
print("PASS ingest_all_four_formats_with_scripted_client")

# ============ 5) malformed uploads fail the document with a readable line ===========
malformed = (("broken.pdf", b"%PDF-1.4 this is not really a pdf", ".pdf"),
             ("broken.docx", b"PK\x03\x04garbage", ".docx"),
             ("zero.txt", b"", ".txt"))
for name, content, ext in malformed:
    path = TMP / name
    path.write_bytes(content)
    doc_id = documents_queries.documents_insert(
        name, ext, len(content), f"sha-bad-{name}", str(path), "en")
    job_id = jobs_queries.jobs_insert("ingest", doc_id, None, "extract", 5)
    llm_bad = ScriptedIngestLLM(delay=0.0)
    try:
        run_ingest_with(llm_bad, job_id, doc_id, path, ext)
    except Exception:
        # the pipeline re-raises after failing the document - the REAL runner catches
        # it in _run_wrapped (job failed, F06 contract); here the DOC-side contract
        # below is the assertion target.
        pass
    row = documents_queries.documents_get_by_id(doc_id)
    assert row["status"] == "failed", f"{name}: must fail, got {row['status']!r}"
    assert readable(row["error"] or ""), \
        f"{name}: the message is not a clean line: {row['error']!r}"
    assert llm_bad.calls == 0, f"{name}: extract failed before any LLM call"
    assert len(chunks_queries.chunks_list_for_document(doc_id)) == 0, \
        f"{name}: no chunks may be stored for a failed extract"
    print(f"  {name}: failed with {row['error']!r:.80}")
print("PASS malformed_upload_leaves_failed_document_no_chunks")

print("PASS test_F24_stale_and_cancel (5/5)")
