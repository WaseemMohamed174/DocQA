# tests/test_F06_job_finalize.py
# CORE_FEATURE: F06
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: finalize respects cancel, progress clamp + terminal guards, deleted row reads cancelled
"""C26 SST proof of the finalize/progress contract (J3/J7/J9) on a scratch DB - no
server: a cancel landing after the LAST should_stop must still win (job AND run stay
cancelled), progress is clamped into [0, 100] and never written onto a finished job,
terminal states never regress, and a deleted row reads as cancelled (the cascade
stop-by-design contract)."""
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/finalize.db"
DB_FILE = os.environ["DATABASE_URL"].replace("sqlite:///", "", 1)

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries import documents as documents_queries  # noqa: E402
from database.queries import jobs as jobs_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from services import jobs_service  # noqa: E402
from services.pipeline import _finalize  # noqa: E402  - the unit under test is private on purpose

DOC = documents_queries.documents_insert(
    "fixture.txt", ".txt", 3, "sha_jobfinalize1", "/tmp/fixture.txt", "en")

# 1) job_finalize_respects_cancel (J3): the user cancelled AFTER the pipeline's last
#    should_stop - the finalize must re-read the flag and store 'cancelled' twice
run_id = runs_queries.runs_insert(DOC, "lfm3:1.7b", ["s1"], ["mcq"], 1, "en", 1)
job_id = jobs_queries.jobs_insert("generate", DOC, run_id, "generate", 1)
jobs_queries.jobs_start(job_id)
assert jobs_service.cancel(job_id), "cancel on a running job returned False"
_finalize(job_id, run_id, started=time.monotonic(), done=0, skipped=0,
          tokens_total=0, tokens_weighted=0.0, cancelled=False)
job_status = jobs_queries.jobs_get_by_id(job_id)["status"]
run_status = runs_queries.runs_get_by_id(run_id)["status"]
assert job_status == "cancelled", \
    f"the cancel that landed after the last should_stop was overwritten: job={job_status}"
assert run_status == "cancelled", \
    f"the run of a cancelled job was finalized as done: run={run_status}"
print("PASS job_finalize_respects_cancel")

# 2) the honest-completion path keeps working: no cancel -> done in job AND run
run_ok = runs_queries.runs_insert(DOC, "lfm3:1.7b", ["s1"], ["mcq"], 1, "en", 1)
job_ok = jobs_queries.jobs_insert("generate", DOC, run_ok, "generate", 1)
jobs_queries.jobs_start(job_ok)
_finalize(job_ok, run_ok, started=time.monotonic(), done=1, skipped=0,
          tokens_total=10, tokens_weighted=2.5, cancelled=False)
assert jobs_queries.jobs_get_by_id(job_ok)["status"] == "done", \
    "a clean run must still finalize as done"
assert runs_queries.runs_get_by_id(run_ok)["status"] == "done", \
    "a clean run's run row must still finalize as done"
print("PASS job_finalize_writes_done_when_not_cancelled")

# 3) job_progress_clamped_and_terminal_guard (J7): progress=250 must store 100,
#    negatives must store 0, and a finished job accepts no further progress writes
job_p = jobs_queries.jobs_insert("ingest", DOC, None, "extract", 5)
jobs_queries.jobs_update_progress(job_p, "extract", 250, 9, 5)
row = dict(jobs_queries.jobs_get_by_id(job_p))
assert row["progress"] == 100, f"progress must clamp into [0, 100], stored {row['progress']}"
jobs_queries.jobs_update_progress(job_p, "extract", -5, 0, 5)
assert jobs_queries.jobs_get_by_id(job_p)["progress"] == 0, \
    f"negative progress must clamp to 0, stored {jobs_queries.jobs_get_by_id(job_p)['progress']}"
jobs_queries.jobs_update_progress(job_p, "extract", 80, 4, 5)   # C27: known value before the terminal write
jobs_queries.jobs_update_status(job_p, "done")
frozen = dict(jobs_queries.jobs_get_by_id(job_p))
assert (frozen["progress"], frozen["stage"], frozen["done_units"]) == (80, "extract", 4), \
    f"setup: the job lost its last progress before finishing: {frozen}"
jobs_queries.jobs_update_progress(job_p, "generate", 50, 2, 5)
row = dict(jobs_queries.jobs_get_by_id(job_p))
for col in ("stage", "progress", "done_units", "total_units"):
    assert row[col] == frozen[col], \
        f"a finished job accepted a progress write: {col} {frozen[col]!r} -> {row[col]!r}"
jobs_queries.jobs_update_status(job_p, "failed", "late write")
row = dict(jobs_queries.jobs_get_by_id(job_p))
assert row["status"] == "done", f"a done job regressed to {row['status']} - terminal states are final"
print("PASS job_progress_clamped_and_terminal_guard")

# 4) job_deleted_row_reads_cancelled (J9 - design pin): a DELETED job row reads as
#    cancelled so a cascade delete (document/run removed under the job) stops the
#    worker's next step. By design - this test PINS it, the code must not change.
job_d = jobs_queries.jobs_insert("generate", DOC, None, "generate", 1)
conn = sqlite3.connect(DB_FILE, timeout=2)
try:
    conn.execute("DELETE FROM jobs WHERE id = ?", (job_d,))
    conn.commit()
finally:
    conn.close()
assert jobs_queries.jobs_is_cancelled(job_d), \
    "a deleted job row must read as cancelled (cascade stop-by-design)"
print("PASS job_deleted_row_reads_cancelled")

print("PASS job finalize (cancel-aware/clamped/terminal-guard/deleted-row)")
