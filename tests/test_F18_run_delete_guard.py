# tests/test_F18_run_delete_guard.py
# CORE_FEATURE: F18
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: deleting a QUEUED/RUNNING run is a 409 ConflictError (row + questions + stats intact), terminal runs cascade exactly as before
"""C31 (D6-أ) SST proof on a scratch database - no server, the API route function is
called directly. PROBE-proven gap on the OLD code: runs_delete() under a LIVE
generation thread cascade-deleted the run row AND its job row (FOREIGN KEY cascade),
so the thread died on a raw IntegrityError ('FOREIGN KEY constraint failed') with no
readable failure anywhere - the user saw the run vanish mid-generation, then nothing.
The fix refuses queued/running runs with ConflictError (the standard 409 envelope, a
NEW error case only - no successful response shape changes); done/failed/cancelled
runs keep deleting exactly as before, questions + run_stats cascade included.
PROBE-labeled runs only: the official result is the owner's Test.py run."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f18_delete.db"

from database.init_db import initialize  # noqa: E402

initialize()

from core.errors import ConflictError, NotFoundError  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402
from database.queries import questions as questions_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from database.queries import stats as stats_queries  # noqa: E402
from backend.api.runs import delete_run  # noqa: E402

DOC = documents_queries.documents_insert("f18.txt", ".txt", 3, "sha-f18",
                                         "/tmp/f18.txt", "en")


def make_run(status: str) -> str:
    run_id = runs_queries.runs_insert(DOC, "lfm3:mock", ["sec_1"], ["mcq"], 1, "en", 2)
    if status != "queued":
        runs_queries.runs_update_status(run_id, status)
    questions_queries.questions_insert(run_id, "sec_1", "T", "mcq", "q1", None, "a", None, None)
    stats_queries.stats_upsert(run_id, tokens_generated=120, tokens_per_sec_avg=25.0,
                               duration_seconds=5, questions_generated=1, questions_skipped=1)
    return run_id


# 1) D6-أ: a RUNNING run refuses to die - 409, everything stays intact
run_id = make_run("running")
try:
    delete_run(run_id)
    raise AssertionError("D6-أ: deleting a running run must be refused with ConflictError")
except ConflictError as error:
    assert "cancel it first" in str(error), \
        f"D6-أ: the message must tell the user to cancel first, got {error!r}"
assert runs_queries.runs_get_by_id(run_id) is not None, \
    "D6-أ: the run row must survive the refused delete"
assert runs_queries.runs_get_by_id(run_id)["status"] == "running", \
    "D6-أ: the run keeps its status"
assert questions_queries.questions_count_for_run(run_id) == 1, \
    "D6-أ: the questions survive too"
assert stats_queries.stats_get_by_run(run_id) is not None, \
    "D6-أ: the run_stats row survives too"

# a QUEUED run is equally alive (the guard covers both pre-terminal states)
run_queued = make_run("queued")
try:
    delete_run(run_queued)
    raise AssertionError("D6-أ: deleting a queued run must be refused as well")
except ConflictError:
    pass
assert runs_queries.runs_get_by_id(run_queued) is not None, \
    "D6-أ: the queued run row survives the refused delete"
print("PASS run_delete_refused_while_active")

# 2) terminal runs delete exactly as before - full cascade, no behavior change
run_done = make_run("done")
result = delete_run(run_done)
assert result == {"ok": True, "data": {"deleted": True}, "error": None}, \
    f"D6-أ: the success shape is unchanged, got {result}"
assert runs_queries.runs_get_by_id(run_done) is None, "the done run row is gone"
assert questions_queries.questions_count_for_run(run_done) == 0, \
    "the questions cascade-deleted with the run (FR-16, unchanged)"
assert stats_queries.stats_get_by_run(run_done) is None, \
    "run_stats cascade-deleted with the run (unchanged)"
run_failed = make_run("failed")
assert delete_run(run_failed)["data"]["deleted"] is True, "a failed run still deletes"
run_cancelled = make_run("cancelled")
assert delete_run(run_cancelled)["data"]["deleted"] is True, "a cancelled run still deletes"
print("PASS run_delete_terminal_cascade_unchanged")

# 3) an unknown id stays a NotFoundError (404) - never a 409
try:
    delete_run("run_missing_123")
    raise AssertionError("D6: an unknown run must stay a NotFoundError")
except NotFoundError:
    pass

# 4) a hostile id lands on the SAME non-500 error path the security probe asserts
#    (sec_run_delete_id_validation: an error envelope, no crash, no 500)
try:
    delete_run("run_x'; DROP TABLE generation_runs; --")
    raise AssertionError("D6: a hostile id must be rejected as not-found, never executed")
except NotFoundError:
    pass
assert runs_queries.runs_get_by_id(make_run("done")) is not None, "the table still exists"
print("PASS run_delete_unknown_and_hostile_ids_stay_not_found")

print("PASS F18 run delete guard (409 active / cascade terminal / 404 unknown)")
