# tests/test_F14_run_failure.py
# CORE_FEATURE: F14
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 180
# CORE_TITLE: a mid-run exception marks the RUN failed (no 'running' ghost), the job keeps its readable message, the thread table stays clean
"""C30 (P1) SST proof through the REAL admission path (jobs_service.spawn -> _run_wrapped
-> pipeline.run_generate_job): an LLMUnavailableError raised mid-run (after the run row
was marked 'running') must leave the RUN row 'failed' - PROBE-proven gap: the old code
marked the run 'running' and never caught anything, so the History tab showed a run that
never finished while only the JOB row went failed. The job keeps the readable message,
the counters stay where they were, and no thread is left behind in the worker table.
PROBE-labeled runs only: the official result is the owner's Test.py run."""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f14_failure.db"

from database.init_db import initialize  # noqa: E402

initialize()

from core.errors import LLMUnavailableError  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402
from database.queries import jobs as jobs_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from services import jobs_service, pipeline  # noqa: E402
from services.ai import outline_service  # noqa: E402
from services.ai.clients import MockClient  # noqa: E402


class DeadLLM(MockClient):
    """The daemon died right after the run started (non-retryable: fails fast)."""

    def ask_json(self, system_prompt, user_prompt, max_tokens, temperature, json_mode=True):
        raise LLMUnavailableError("the daemon is dead", retryable=False)


DOC = "f14-fail"
documents_queries.documents_insert("f14-fail.txt", ".txt", 10, "sha-f14-fail", "/tmp/f14-fail",
                                   "en", DOC)
outline_service.store_outline(DOC, {"sections": [{"id": "sec_1", "title": "T",
                                                  "summary": "body", "chunk_range": [0, 0]}]})
run_id = runs_queries.runs_insert(DOC, "lfm3:mock", ["sec_1"], ["mcq"], 1, "auto", 1)
job_id = jobs_queries.jobs_insert("generate", DOC, run_id, "generate", 1)

real_factory = pipeline.make_llm_client
pipeline.make_llm_client = lambda: DeadLLM()
try:
    jobs_service.spawn(job_id,
                       lambda: pipeline.run_generate_job(job_id, run_id, DOC, ["sec_1"],
                                                         ["mcq"], 1, "auto", 0.7, 1, 256))
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        job = jobs_queries.jobs_get_by_id(job_id)
        if job and job["status"] in ("done", "failed", "cancelled"):
            break
        time.sleep(0.05)
    else:
        raise AssertionError("the job never reached a terminal state")
finally:
    pipeline.make_llm_client = real_factory

job = jobs_queries.jobs_get_by_id(job_id)
run = runs_queries.runs_get_by_id(run_id)
assert job["status"] == "failed", f"P1: the job must be failed, got {job['status']}"
assert run["status"] == "failed", \
    f"P1: the RUN must be failed too (the old code left it 'running' forever), got {run['status']}"
assert "daemon" in (job["error"] or ""), \
    f"P1: the job error stays readable, got {job['error']!r}"
assert "\n" not in (job["error"] or "") and len(job["error"]) <= 200, \
    "P1: one sanitized line, <= 200 chars"
assert run["done"] == 0 and run["skipped"] == 0, \
    f"P1: no question counters were written by the dead run, got {run['done']}/{run['skipped']}"
assert jobs_service._threads == set(), \
    f"P1: no thread is left behind, got {jobs_service._threads}"
assert jobs_service.active_count() == 0, "P1: the worker load is honest again (0)"
print("PASS failed_job_marks_run_failed")
