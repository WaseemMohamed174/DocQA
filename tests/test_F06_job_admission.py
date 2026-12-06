# tests/test_F06_job_admission.py
# CORE_FEATURE: F06
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 180
# CORE_TITLE: job admission: atomic spawn, no orphan rows, start failure, cancelled-thread blocking
"""C26 SST proof of the admission contract (J1/J2/J8) on a scratch DB - no server:
the spawn admission is atomic (exactly ONE winner among concurrent spawns), a
conflict leaves NO orphan 'queued' row behind (the old check-then-act locked the
worker until restart), a failed thread.start() marks the job failed, and a cancelled
job whose thread is still closing blocks a new one (owner decision Q1)."""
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

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/admission.db"

from database.init_db import initialize  # noqa: E402

initialize()

from core.errors import ConflictError  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402
from database.queries import jobs as jobs_queries  # noqa: E402
from services import jobs_service  # noqa: E402

DOC = documents_queries.documents_insert(
    "fixture.txt", ".txt", 3, "sha_jobadmission1", "/tmp/fixture.txt", "en")


def wait_terminal(job_id: str, deadline_s: float = 8.0) -> str:
    deadline = time.monotonic() + deadline_s
    while time.monotonic() < deadline:
        status = jobs_queries.jobs_get_by_id(job_id)["status"]
        if status not in ("queued", "running"):
            return status
        time.sleep(0.05)
    return jobs_queries.jobs_get_by_id(job_id)["status"]


# 1) job_admission_is_atomic: N concurrent route-flows (insert row, then spawn) ->
#    exactly ONE wins while the winner is STILL RUNNING, every loser gets
#    ConflictError. The winner's target blocks until the burst is over: a job that
#    finishes instantly would free the worker legitimately and the next spawn is
#    then ALLOWED (one job at a time, sequentially) - the burst proves the
#    admission, not the drain.
N = 8
barrier = threading.Barrier(N)
outcomes: dict[str, Exception | None] = {}
outcome_lock = threading.Lock()
winner_running = threading.Event()
release_burst = threading.Event()


def blocking_target() -> None:
    winner_running.set()
    release_burst.wait(timeout=15)


def competitor(index: int) -> None:
    job_id = jobs_queries.jobs_insert("generate", DOC, None, "generate", 1)
    try:
        barrier.wait(timeout=10)
        jobs_service.spawn(job_id, blocking_target)
        with outcome_lock:
            outcomes[job_id] = None
    except Exception as exc:  # noqa: BLE001 - the loser's exception IS the expected result
        with outcome_lock:
            outcomes[job_id] = exc


threads = [threading.Thread(target=competitor, args=(i,), daemon=True) for i in range(N)]
for t in threads:
    t.start()
for t in threads:
    t.join(timeout=15)
assert winner_running.wait(timeout=5), "the winning job never started running"

assert len(outcomes) == N, f"every competitor must report an outcome, saw {len(outcomes)}"
winners = [job_id for job_id, exc in outcomes.items() if exc is None]
losers = [job_id for job_id, exc in outcomes.items() if exc is not None]
assert len(winners) == 1, f"exactly ONE spawn must win, saw {len(winners)}: {outcomes}"
assert len(losers) == N - 1, f"the rest must lose, saw {len(losers)}"
for job_id, exc in outcomes.items():
    if exc is not None:
        assert isinstance(exc, ConflictError), \
            f"a loser must raise ConflictError, got {type(exc).__name__}"
winner = winners[0]
assert jobs_queries.jobs_get_by_id(winner)["status"] == "running", \
    "the winner must still be running while the losers were rejected"
release_burst.set()
assert wait_terminal(winner) == "done", "the winning job never finished after the release"
print("PASS job_admission_is_atomic")

# 2) job_conflict_leaves_no_orphans: after the conflict burst nothing stays queued
#    and the worker is free again (the old code left 'queued' rows -> locked forever)
assert jobs_queries.jobs_active_count() == 0, \
    f"orphan rows keep the worker locked: active={jobs_queries.jobs_active_count()}"
queued_left = [dict(r) for r in jobs_queries.jobs_recent(limit=50) if r["status"] == "queued"]
assert not queued_left, f"orphan queued rows survived the conflicts: {queued_left}"
print("PASS job_conflict_leaves_no_orphans")

# 3) job_spawn_start_failure_marks_failed (J8): a failing thread.start() must not
#    leave a 'running' row or a ghost thread id behind
class _BoomThread(threading.Thread):
    def start(self) -> None:
        raise RuntimeError("simulated thread.start failure")


real_thread = threading.Thread
job_id = jobs_queries.jobs_insert("ingest", DOC, None, "extract", 1)
threading.Thread = _BoomThread
try:
    jobs_service.spawn(job_id, lambda: None)
    raise AssertionError("a failing thread.start() must propagate out of spawn")
except RuntimeError:
    pass
finally:
    threading.Thread = real_thread
row = dict(jobs_queries.jobs_get_by_id(job_id))
assert row["status"] == "failed", f"a failed start must mark the job failed, saw {row['status']}"
message = row.get("error") or ""
assert message, "the failed row must carry a readable error line"
assert "\n" not in message and len(message) <= 200, f"dirty error line: {message!r}"
assert "/" not in message and "\\" not in message, f"path leaked into the error: {message!r}"
assert job_id not in jobs_service._threads, "the failed job id stayed in the live-thread set"
assert jobs_queries.jobs_active_count() == 0, "a failed start must leave the worker free"
print("PASS job_spawn_start_failure_marks_failed")

# 4) cancelled_thread_blocks_new_spawn (J2 / owner decision Q1): the old job's thread
#    is STILL CLOSING after the cancel - a new job must be rejected with 409
release = threading.Event()
gate_reached = threading.Event()


def blocker() -> None:
    gate_reached.set()
    release.wait(timeout=10)


job_a = jobs_queries.jobs_insert("generate", DOC, None, "generate", 1)
jobs_service.spawn(job_a, blocker)
assert gate_reached.wait(timeout=5), "the blocking job never started"
assert jobs_service.cancel(job_a), "cancel on a running job returned False"
job_b = jobs_queries.jobs_insert("generate", DOC, None, "generate", 1)
try:
    jobs_service.spawn(job_b, lambda: None)
    raise AssertionError("a job was accepted while the cancelled thread is still closing")
except ConflictError as exc:
    assert "still stopping" in exc.user_message, \
        f"the Q1 rejection must name the still-stopping state: {exc.user_message}"
assert jobs_queries.jobs_get_by_id(job_b) is None, \
    "the rejected job row must be deleted, not left queued"
# the thread finally exits and the worker becomes free again
release.set()
deadline = time.monotonic() + 5
while job_a in jobs_service._threads and time.monotonic() < deadline:
    time.sleep(0.05)
job_c = jobs_queries.jobs_insert("generate", DOC, None, "generate", 1)
jobs_service.spawn(job_c, lambda: None)
assert wait_terminal(job_c) == "done", "a fresh job must be accepted once the thread exited"
print("PASS cancelled_thread_blocks_new_spawn")

print("PASS job admission (atomic/no-orphans/start-failure/cancelled-thread)")
