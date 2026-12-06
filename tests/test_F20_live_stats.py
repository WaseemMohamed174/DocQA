# tests/test_F20_live_stats.py
# CORE_FEATURE: F20
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 180
# CORE_TITLE: live stats freeze on terminal runs (duration_seconds), naive stamps read as UTC, unknown run_id -> 404, stats listing bounded with a real COUNT
"""C32 (D8) SST proof on a scratch database - no server. PROBE-proven gaps on the
OLD code (probe_c32_f20*.py): (T1-a) a TERMINAL run's elapsed = now - created_at and
grew forever (a run done 1h ago with duration_seconds=90 reported elapsed=3600);
(T1-b) a naive created_at was interpreted in the MACHINE-LOCAL zone - under TZ=UTC+3
a zero-seconds-old run reported elapsed=10800 (three hours of skew); every real
writer uses utc_now() (+00:00), so naive = UTC is the honest fallback; (T2)
GET /api/stats?run_id=unknown returned a zeros 200 while ?historical=1 returned 404 -
inconsistent envelopes for the same mistake; (T5-part1) stats_list had NO limit -
1200 rows all came back with total = len(rows). The fixes freeze a terminal run's
elapsed at its recorded duration_seconds (falling back to finished_at - created_at,
never growing past the real span), read naive stamps as UTC, raise NotFoundError for
an unknown run_id (the 404 envelope, same as historical) while the no-run_id
dashboard keeps its zeros payload, and bound the listing (default 200, clamp
1..1000, offset, REAL COUNT total - the {items, total} shape is unchanged).
PROBE-labeled runs only: the official result is the owner's Test.py run."""
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

# T1-b needs a NON-UTC local zone to prove the naive=UTC fallback (every core run is
# its own process, so the tzset is hermetic).
os.environ["TZ"] = "Asia/Riyadh"   # UTC+3, the Cairo-machine class
time.tzset()

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f20_live_stats.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.connection import tx  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from database.queries import stats as stats_queries  # noqa: E402
from core.errors import NotFoundError  # noqa: E402
from services import stats_service  # noqa: E402

DOC = documents_queries.documents_insert("f20.txt", ".txt", 3, "sha-f20",
                                         "/tmp/f20.txt", "en")


def _backdate(run_id: str, delta: timedelta, naive: bool = False) -> None:
    stamp = datetime.now(timezone.utc) + delta
    value = stamp.replace(tzinfo=None).isoformat(timespec="seconds") if naive \
        else stamp.isoformat(timespec="seconds")
    with tx() as conn:
        conn.execute("UPDATE generation_runs SET created_at = ? WHERE id = ?",
                     (value, run_id))


# 1) D8-أ: a terminal run's elapsed FREEZES at its recorded duration_seconds
RUN_DONE = runs_queries.runs_insert(DOC, "lfm3:mock", ["sec_1"], ["mcq"], 1, "en", 10)
runs_queries.runs_update_counters(RUN_DONE, 10, 0)
runs_queries.runs_update_status(RUN_DONE, "done")
stats_queries.stats_upsert(RUN_DONE, 1200, 25.0, 90, 10, 0)   # real duration = 90s
_backdate(RUN_DONE, timedelta(hours=-1))
live = stats_service.live_stats(RUN_DONE)
assert live["status"] == "done" and live["active"] is False, \
    f"the terminal run must report active=false, got {live}"
assert live["elapsed"] == 90, \
    f"D8-أ: a done run's elapsed must freeze at duration_seconds=90, got {live['elapsed']}"

# 2) a terminal run WITHOUT a stats row (failed/cancelled) falls back to
#    finished_at - created_at and never grows past the real span
RUN_FAIL = runs_queries.runs_insert(DOC, "lfm3:mock", ["sec_1"], ["mcq"], 1, "en", 5)
runs_queries.runs_update_status(RUN_FAIL, "failed")
_backdate(RUN_FAIL, timedelta(hours=-2))
from database.queries import jobs as jobs_queries  # noqa: E402
jobs_queries.jobs_insert("generate", DOC, RUN_FAIL, "generate", 5)
from database.connection import db  # noqa: E402
with db() as conn:
    conn.execute("UPDATE jobs SET finished_at = ? WHERE run_id = ?",
                 ((datetime.now(timezone.utc) - timedelta(hours=1))
                  .isoformat(timespec="seconds"), RUN_FAIL))
live_fail = stats_service.live_stats(RUN_FAIL)
assert 3500 <= live_fail["elapsed"] <= 3700, \
    f"D8-أ: a stats-less terminal run must fall back to finished_at-created_at (~3600s), " \
    f"got {live_fail['elapsed']} (growing forever was the bug)"

# 3) an ACTIVE run keeps the live now-created_at read
RUN_ACTIVE = runs_queries.runs_insert(DOC, "lfm3:mock", ["sec_1"], ["mcq"], 1, "en", 5)
runs_queries.runs_update_status(RUN_ACTIVE, "running")
_backdate(RUN_ACTIVE, timedelta(seconds=-30))
live_active = stats_service.live_stats(RUN_ACTIVE)
assert live_active["active"] is True, "the running run must report active=true"
assert 25 <= live_active["elapsed"] <= 60, \
    f"D8-أ: an active run's elapsed stays live (~30s), got {live_active['elapsed']}"
runs_queries.runs_update_status(RUN_ACTIVE, "cancelled")   # keep the dashboard case clean

# 4) D8-أ: a naive created_at is read as UTC, not the machine-local zone
RUN_NAIVE = runs_queries.runs_insert(DOC, "lfm3:mock", ["sec_1"], ["mcq"], 1, "en", 5)
runs_queries.runs_update_status(RUN_NAIVE, "running")
_backdate(RUN_NAIVE, timedelta(seconds=-5), naive=True)   # naive UTC wall-clock
live_naive = stats_service.live_stats(RUN_NAIVE)
assert 0 <= live_naive["elapsed"] <= 15, \
    f"D8-أ: naive created_at must read as UTC (~5s here; TZ=UTC+3 made it ~10800 on " \
    f"the old code), got {live_naive['elapsed']}"
runs_queries.runs_update_status(RUN_NAIVE, "cancelled")   # keep the dashboard case clean

# 5) D8-ب: an unknown run_id is a NotFoundError (the same 404 envelope as historical)
try:
    stats_service.live_stats("run_unknown_42")
    raise AssertionError("D8-ب: an unknown run_id must raise NotFoundError, "
                         "not a zeros 200 payload")
except NotFoundError:
    pass
# ... while the no-run_id dashboard keeps the zeros payload (the shape is unchanged)
empty = stats_service.live_stats(None)
assert empty["active"] is False and empty["run_id"] is None and empty["total"] == 0, \
    "the no-run_id dashboard payload must stay the zeros shape"

# 6) D8-d: the stats listing is BOUNDED (default 200, clamp 1..1000) with a REAL COUNT
baseline_rows = stats_service.historical(None)["total"]   # rows seeded by cases 1-2
RUN_BULK = runs_queries.runs_insert(DOC, "lfm3:mock", ["sec_1"], ["mcq"], 1, "en", 1)
runs_queries.runs_update_status(RUN_BULK, "done")
stats_queries.stats_upsert(RUN_BULK, 10, 20.0, 1, 1, 0)
for i in range(1200):
    rid = runs_queries.runs_insert(DOC, "lfm3:mock", ["sec_1"], ["mcq"], 1, "en", 1)
    runs_queries.runs_update_status(rid, "done")
    stats_queries.stats_upsert(rid, 10 + i, 20.0, i, 1, 0)
listing = stats_service.historical(None)
assert len(listing["items"]) == 200, \
    f"D8-d: the default limit is 200 rows, got {len(listing['items'])}"
assert listing["total"] == baseline_rows + 1201, \
    f"D8-d: total must be the REAL COUNT ({baseline_rows + 1201}), got {listing['total']}"
page2 = stats_service.historical(None, limit=200, offset=200)
assert len(page2["items"]) == 200 and page2["total"] == baseline_rows + 1201, \
    "D8-d: offset pages keep the real total"
clamped = stats_service.historical(None, limit=5000)
assert len(clamped["items"]) == 1000, \
    f"D8-d: limit clamps at 1000, got {len(clamped['items'])}"
garbage = stats_service.historical(None, limit="junk")
assert len(garbage["items"]) == 200, "D8-d: garbage limit falls back to the default"
one_run = stats_service.historical(RUN_DONE)
assert one_run["total"] == 1 and one_run["items"][0]["run_id"] == RUN_DONE, \
    "the per-run historical listing stays exact"
try:
    stats_service.historical("run_unknown_42")
    raise AssertionError("historical() keeps its 404 for an unknown run")
except NotFoundError:
    pass

print("OK: test_F20_live_stats - terminal freeze + naive=UTC + unknown-run 404 + "
      "bounded listing all proven on scratch DB")
