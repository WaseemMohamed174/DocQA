# ============== [RUN_STATS QUERIES] ==============
# run_stats (FR-32): one row per completed generation run; tokens/tokens-per-second come
# from the Ollama response metadata; delete cascades with the run (FK).

from database.connection import db, tx, utc_now

# C32 (D8-d): the historical listing default (clamped 1..1000 by the shared helper).
STATS_LIST_DEFAULT_LIMIT = 200


def stats_upsert(run_id: str, tokens_generated: int, tokens_per_sec_avg: float,
                 duration_seconds: int, questions_generated: int,
                 questions_skipped: int) -> None:
    with tx() as conn:
        conn.execute(
            "INSERT INTO run_stats(run_id, tokens_generated, tokens_per_sec_avg,"
            " duration_seconds, questions_generated, questions_skipped, created_at)"
            " VALUES(?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(run_id) DO UPDATE SET"
            " tokens_generated = excluded.tokens_generated,"
            " tokens_per_sec_avg = excluded.tokens_per_sec_avg,"
            " duration_seconds = excluded.duration_seconds,"
            " questions_generated = excluded.questions_generated,"
            " questions_skipped = excluded.questions_skipped",
            (run_id, tokens_generated, tokens_per_sec_avg, duration_seconds,
             questions_generated, questions_skipped, utc_now()),
        )


def stats_get_by_run(run_id: str):
    with db() as conn:
        return conn.execute("SELECT * FROM run_stats WHERE run_id = ?", (run_id,)).fetchone()


def stats_list(run_id: str | None = None, limit=None, offset: int = 0) -> dict:
    """Historical stats for the Stats tab (all runs, or one run).
    C32 (D8-d): bounded exactly like the bank/history listings (C31 D5 class) -
    default 200, clamp 1..1000, offset, and a REAL COUNT total; the response shape
    {items, total} is unchanged."""
    from database.queries.questions import clamp_limit_offset

    limit, offset = clamp_limit_offset(limit, offset, STATS_LIST_DEFAULT_LIMIT)
    with db() as conn:
        if run_id:
            params: list = [run_id]
            total = conn.execute(
                "SELECT COUNT(*) AS n FROM run_stats s WHERE s.run_id = ?",
                params,
            ).fetchone()["n"]
            rows = conn.execute(
                "SELECT s.*, r.model, r.status, d.filename FROM run_stats s"
                " JOIN generation_runs r ON r.id = s.run_id"
                " LEFT JOIN documents d ON d.id = r.document_id"
                " WHERE s.run_id = ? ORDER BY s.created_at DESC LIMIT ? OFFSET ?",
                params + [limit, offset],
            ).fetchall()
        else:
            total = conn.execute(
                "SELECT COUNT(*) AS n FROM run_stats s"
            ).fetchone()["n"]
            rows = conn.execute(
                "SELECT s.*, r.model, r.status, d.filename FROM run_stats s"
                " JOIN generation_runs r ON r.id = s.run_id"
                " LEFT JOIN documents d ON d.id = r.document_id"
                " ORDER BY s.created_at DESC LIMIT ? OFFSET ?",
                [limit, offset],
            ).fetchall()
        return {"items": rows, "total": total}


def stats_delete_for_run(run_id: str) -> int:
    with tx() as conn:
        cursor = conn.execute("DELETE FROM run_stats WHERE run_id = ?", (run_id,))
        return cursor.rowcount
