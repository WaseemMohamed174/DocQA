# tests/test_F06_job_runner.py
# CORE_FEATURE: F06
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 180
# CORE_TITLE: job runner: spawn, progress, cooperative cancel, heartbeat, stale recovery
"""Direct-code proof of the threading model (FR-33) on a scratch DB - no server:
spawn returns immediately, progress is visible in DB, cancel stops the thread, the
heartbeat updates app_state, recover_stale cleans dead leftovers."""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/jobs.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries import documents as documents_queries  # noqa: E402
from database.queries import jobs as jobs_queries  # noqa: E402
from database.queries.app_state import app_state_get  # noqa: E402
from services import jobs_service  # noqa: E402

# the jobs table carries a real FK to documents - the fixture document exists first
DOC = documents_queries.documents_insert(
    "fixture.txt", ".txt", 3, "sha_jobrunner1", "/tmp/fixture.txt", "en")

# 1) spawn returns immediately; the thread finishes and updates the status
job_id = jobs_queries.jobs_insert("ingest", DOC, None, "extract", 2)
spawned = time.monotonic()
jobs_service.spawn(job_id, lambda: (
    jobs_queries.jobs_update_progress(job_id, "extract", 50, 1, 2),
    time.sleep(0.2),
))
first_status = jobs_queries.jobs_get_by_id(job_id)["status"]
assert first_status in ("queued", "running"), f"spawn must return fast, saw {first_status}"
deadline = time.monotonic() + 5
while jobs_queries.jobs_get_by_id(job_id)["status"] in ("queued", "running"):
    assert time.monotonic() < deadline, "job never finished"
    time.sleep(0.05)
assert jobs_queries.jobs_get_by_id(job_id)["status"] == "done"
assert jobs_queries.jobs_get_by_id(job_id)["progress"] == 50, "progress row never updated"

# 2) one job at a time (R7.Q16)
job_a = jobs_queries.jobs_insert("generate", DOC, None, "generate", 1)
gate_reached = threading_flag = None
import threading  # noqa: E402
release = threading.Event()
gate_reached = threading.Event()


def blocker():
    gate_reached.set()
    release.wait(timeout=5)


jobs_service.spawn(job_a, blocker)
assert gate_reached.wait(timeout=2), "blocking job never started"
job_b = jobs_queries.jobs_insert("generate", DOC, None, "generate", 1)
try:
    jobs_service.spawn(job_b, lambda: None)
    raise AssertionError("a second job was accepted while one was running")
except Exception as exc:
    from core.errors import ConflictError
    assert isinstance(exc, ConflictError), f"expected ConflictError, got {type(exc).__name__}"

# 3) cooperative cancel (R7.Q15): the flag flips and the thread can see it
cancelled = jobs_service.cancel(job_a)
assert cancelled, "cancel on a running job returned False"
assert jobs_queries.jobs_is_cancelled(job_a), "jobs_is_cancelled does not see the flag"
release.set()
deadline = time.monotonic() + 3
while jobs_queries.jobs_get_by_id(job_a)["status"] in ("queued", "running"):
    assert time.monotonic() < deadline, "cancelled thread never stopped"
    time.sleep(0.05)
assert jobs_queries.jobs_get_by_id(job_a)["status"] == "cancelled"

# 4) heartbeat (FR-33): the payload lands in app_state
jobs_service.heartbeat_worker()
raw = app_state_get("worker")
assert raw is not None and "heartbeat" in raw["value"], "heartbeat payload missing"
assert jobs_service.worker_alive(), "worker_alive must be true right after a heartbeat"

# 5) recover_stale cancels jobs left running by a dead process
stale = jobs_queries.jobs_insert("generate", DOC, None, "generate", 1)
jobs_queries.jobs_start(stale)
recovered = jobs_service.recover_stale()
assert recovered >= 1, "recover_stale missed the stale job"
assert jobs_queries.jobs_get_by_id(stale)["status"] == "cancelled"

print("PASS job runner (spawn/progress/cancel/heartbeat/recover_stale)")
