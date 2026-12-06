# ============== [STATS SERVICE] ==============
# Live + historical stats (FR-30/FR-31/FR-32): the live view merges the job progress
# and the run_stats row; ui_fps is measured IN THE BROWSER and never travels over
# the socket (WORKFLOW section S5).
# C32 (D8): a terminal run's elapsed FREEZES at its recorded duration_seconds (it used
# to grow forever); a naive created_at reads as UTC (every writer uses utc_now());
# an unknown run_id is the same 404 envelope historical() already answered; the
# historical listing is bounded like the bank/history listings (D5 class).

import time
from datetime import datetime, timezone

from database.connection import db
from database.queries import jobs as jobs_queries
from database.queries import runs as runs_queries
from database.queries import stats as stats_queries
from core.errors import NotFoundError
from services import live_metrics


def live_stats(run_id: str | None = None) -> dict:
    """The payload pushed over /ws/stats and served by GET /api/stats?live=1.
    C32 (D8-ب): an unknown run_id raises NotFoundError (the 404 envelope - the same
    answer historical() always gave); without run_id the dashboard keeps the zeros
    payload shape."""
    run = _latest_active_run() if run_id is None else runs_queries.runs_get_by_id(run_id)
    if run is None:
        if run_id is not None:
            raise NotFoundError(f"run not found: {run_id}")
        return {
            "active": False,
            "run_id": None,
            "tokens_per_sec": 0.0,
            "total": 0,
            "done": 0,
            "remaining": 0,
            "elapsed": 0,
            "stage": None,
            "status": None,
            "model": None,
        }
    job = _job_for_run(run["id"])
    started = _parse_time(run["created_at"])
    stats = stats_queries.stats_get_by_run(run["id"])
    total = run["total_planned"]
    done = run["done"]
    if run["status"] in ("queued", "running"):
        # an active run keeps the live now-created_at read
        elapsed = int(time.time() - started.timestamp()) if started else 0
    else:
        # C32 (D8-أ): a terminal run must not age forever - freeze the span
        elapsed = _terminal_elapsed(run, job, stats)
    live = live_metrics.snapshot(job["id"]) if (job is not None and run["status"] in ("queued", "running")) else None
    tokens_per_sec = float(stats["tokens_per_sec_avg"]) if stats else 0.0
    if live is not None and live["tokens_per_sec"] > 0:
        tokens_per_sec = float(live["tokens_per_sec"])   # the streamed, tick-by-tick rate
    return {
        "active": run["status"] in ("queued", "running"),
        "run_id": run["id"],
        "tokens_per_sec": tokens_per_sec,
        "total": total,
        "done": done,
        "remaining": max(total - done, 0),
        "elapsed": elapsed,
        "stage": job["stage"] if job else None,
        "status": run["status"],
        "model": run["model"],
    }


def historical(run_id: str | None = None, limit=None, offset: int = 0) -> dict:
    """C32 (D8-d): optional limit/offset (bounded + clamped in the query layer);
    the {items, total} shape is unchanged and total is the REAL count."""
    if run_id is not None and runs_queries.runs_get_by_id(run_id) is None:
        raise NotFoundError("run not found")
    return stats_queries.stats_list(run_id, limit, offset)


def _terminal_elapsed(run, job, stats) -> int:
    """C32 (D8-أ): the elapsed span of a terminal run freezes at its recorded
    duration_seconds; without a run_stats row (failed/cancelled runs never get one)
    it falls back to the job's finished_at - created_at, and never grows past the
    real span."""
    if stats is not None and stats["duration_seconds"] is not None:
        return int(stats["duration_seconds"])
    started = _parse_time(run["created_at"])
    finished = _parse_time(job["finished_at"]) if (job is not None and job["finished_at"]) else None
    if started and finished:
        return max(0, int((finished - started).total_seconds()))
    return 0


def _job_for_run(run_id: str):
    from database.connection import db
    with db() as conn:
        return conn.execute(
            "SELECT * FROM jobs WHERE run_id = ? ORDER BY created_at DESC LIMIT 1",
            (run_id,),
        ).fetchone()


def _latest_active_run():
    from database.connection import db
    with db() as conn:
        return conn.execute(
            "SELECT * FROM generation_runs WHERE status IN ('queued', 'running')"
            " ORDER BY created_at DESC LIMIT 1"
        ).fetchone()


def _parse_time(value: str | None) -> datetime | None:
    """C32 (D8-أ): a naive timestamp reads as UTC. Every real writer stores
    utc_now() (+00:00); a naive value (legacy/test rows) must not silently become
    machine-local time - PROBE: under TZ=UTC+3 a naive UTC stamp read as +3h."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed
