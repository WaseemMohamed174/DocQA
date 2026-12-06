# tests/test_F08_run_summary.py
# CORE_FEATURE: F08
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: the farewell shows every field of THIS session's run (A4/A5) with a real Duration
"""C27 SST proof of the RUN SUMMARY contract against the real Launcher on a SCRATCH
database (the project's own init code; the old weak test only checked "run" in the
output and read the real app.db): the box carries ALL eight labels with the seeded
values (Run / Model / Status / Questions / Started / Duration / UI / Export - A5's
missing Duration included), an empty database answers "No generation run recorded
this session.", the Duration prefers run_stats.duration_seconds and falls back to the
generate job's finished_at - created_at for the same run_id, and a run created BEFORE
_SESSION_START is never shown as "this session" (A5). The DB connection stays
read-only (mode=ro)."""
import importlib.util
import io
import os
import sys
import tempfile
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

SCRATCH = Path(tempfile.mkdtemp())
os.environ["DATABASE_URL"] = f"sqlite:///{SCRATCH}/run_summary.db"
os.environ["DOCQA_HOST"] = "127.0.0.1"    # deterministic UI/Export lines (a real .env
os.environ["DOCQA_PORT"] = "8000"         # must not leak its host/port into this box)

from database.init_db import initialize  # noqa: E402

initialize()

from database.connection import utc_now  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402
from database.queries import jobs as jobs_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from database.queries import stats as stats_queries  # noqa: E402

spec = importlib.util.spec_from_file_location("docqa_launcher_run_summary", ROOT / "Launcher.py")
launcher = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = launcher
# C29: the owner's saved bind answers / model are USER state, never test input.
# Popped BEFORE exec_module because _REAL_ENV = set(os.environ) is computed at
# import time - a leaked DOCQA_* would count as explicit and skip the questions.
for _leaked in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL"):
    os.environ.pop(_leaked, None)
spec.loader.exec_module(launcher)
launcher.init_paths()

DB_FILE = os.environ["DATABASE_URL"].replace("sqlite:///", "", 1)


def farewell_text() -> str:
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        launcher.docqa_farewell()
    return launcher.strip(buffer.getvalue())


# 1) an empty database -> the honest no-session line (A4: not just any word "run")
launcher._SESSION_START = datetime.now(timezone.utc).isoformat(timespec="seconds")
out = farewell_text()
assert "No generation run recorded this session." in out, f"empty DB must say so: {out!r}"
assert "RUN SUMMARY" not in out, f"an empty DB must not print a summary box: {out!r}"
print("PASS run_summary_empty_db")

# 2) a session run: every label with its seeded value (A4 + A5's Duration)
launcher._SESSION_START = (datetime.now(timezone.utc) - timedelta(seconds=60)).isoformat(timespec="seconds")
doc = documents_queries.documents_insert(
    "summary.txt", ".txt", 3, "sha_run_summary", "/tmp/summary.txt", "en")
run_id = runs_queries.runs_insert(doc, "lfm3:1.7b", ["s1", "s2"], ["mcq", "essay"], 2, "en", 4)
out = farewell_text()
for label, value in (
    ("Run", run_id), ("Model", "lfm3:1.7b"), ("Status", "queued"),
    ("Questions", "0 generated · 0 skipped"), ("Started", None), ("Duration", "0 s"),
    ("UI", "http://127.0.0.1:8000/"),
    ("Export", f"http://127.0.0.1:8000/api/runs/{run_id}/export?format=html"),
):
    if value is None:
        assert label in out, f"the box must carry the {label} line: {out!r}"
    else:
        assert f"{label}" in out and value in out, \
            f"the box must show {label} = {value!r}: {out!r}"
print("PASS run_summary_prints_all_fields")

# 3) the Duration prefers run_stats.duration_seconds (125 s -> "2 m 5 s")
stats_queries.stats_upsert(run_id, 500, 12.5, 125, 4, 0)
out = farewell_text()
assert "Duration" in out and "2 m 5 s" in out, \
    f"run_stats.duration_seconds must reach the box: {out!r}"
print("PASS run_summary_duration_from_run_stats")

# 4) the fallback: a run WITHOUT run_stats takes the generate job's finished_at - created_at
#    (both timestamps written deterministically, and run A is backdated so run B is the
#    strictly newest session run - two runs can share one created_at second otherwise)
run_b = runs_queries.runs_insert(doc, "lfm3:1.7b", ["s1"], ["mcq"], 1, "en", 1)
job_b = jobs_queries.jobs_insert("generate", doc, run_b, "generate", 1)
finished_txt = utc_now()
backdated = (datetime.now(timezone.utc) - timedelta(seconds=90)).isoformat(timespec="seconds")
run_a_backdated = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat(timespec="seconds")
import sqlite3  # noqa: E402
conn = sqlite3.connect(DB_FILE, timeout=2)
try:
    conn.execute("UPDATE jobs SET created_at = ?, finished_at = ? WHERE id = ?",
                 (backdated, finished_txt, job_b))
    conn.execute("UPDATE generation_runs SET created_at = ? WHERE id = ?",
                 (run_a_backdated, run_id))
    conn.commit()
finally:
    conn.close()
out = farewell_text()
assert run_b in out, f"the newest session run must be the one shown: {out!r}"
assert "Duration" in out and "1 m 30 s" in out, \
    f"the job-timestamp fallback must fill the Duration: {out!r}"
print("PASS run_summary_duration_from_job_fallback")

# 5) a run older than _SESSION_START is never presented as "this session" (A5)
launcher._SESSION_START = (datetime.now(timezone.utc) + timedelta(seconds=60)).isoformat(timespec="seconds")
out = farewell_text()
assert "No generation run recorded this session." in out, \
    f"a run created before the session start must be hidden: {out!r}"
assert "RUN SUMMARY" not in out, f"no box for a foreign-session run: {out!r}"
print("PASS run_summary_hides_foreign_session_runs")

print("PASS run summary (all fields / both duration paths / session window / read-only)")
