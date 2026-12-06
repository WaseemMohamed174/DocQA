# ============== [GENERATION RUNS QUERIES] ==============

import json
import uuid

from database.connection import db, tx, utc_now


def runs_insert(document_id: str, model: str, sections: list[str], types: list[str],
                per_section: int, language: str, total_planned: int) -> str:
    run_id = f"run_{uuid.uuid4().hex[:12]}"
    with tx() as conn:
        conn.execute(
            "INSERT INTO generation_runs(id, document_id, model, sections, types,"
            " per_section, language, total_planned, done, skipped, status, created_at)"
            " VALUES(?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 'queued', ?)",
            (run_id, document_id, model, json.dumps(sections), json.dumps(types),
             per_section, language, total_planned, utc_now()),
        )
    return run_id


def runs_get_by_id(run_id: str):
    with db() as conn:
        return conn.execute("SELECT * FROM generation_runs WHERE id = ?", (run_id,)).fetchone()


# C31 (D5-ب): the History listing is bounded like the bank (default 200, clamp
# 1..1000) with a REAL COUNT total - the UI shows a "Showing N of M" line when the
# cap hides rows. Reuses the shared clamp from the questions queries module.
RUNS_LIST_DEFAULT_LIMIT = 200


def runs_list(document_id: str | None = None, limit=None, offset: int = 0) -> dict:
    """Run cards for the History tab (document, model, date, status, counts, tokens/sec).
    C31 (D5-ب): bounded listing - default 200, clamp 1..1000, real COUNT total,
    id-stable ORDER BY created_at DESC. The response shape ({items, total}) is
    unchanged; limit/offset are optional query parameters."""
    from database.queries.questions import clamp_limit_offset

    limit, offset = clamp_limit_offset(limit, offset, RUNS_LIST_DEFAULT_LIMIT)
    where = "WHERE r.document_id = ?" if document_id else ""
    params: list = [document_id] if document_id else []
    with db() as conn:
        total = conn.execute(
            "SELECT COUNT(*) AS n FROM generation_runs r " + where,
            params,
        ).fetchone()["n"]
        if document_id:
            rows = conn.execute(
                "SELECT r.*, s.tokens_per_sec_avg, s.duration_seconds, d.filename"
                " FROM generation_runs r"
                " LEFT JOIN run_stats s ON s.run_id = r.id"
                " LEFT JOIN documents d ON d.id = r.document_id"
                " WHERE r.document_id = ? ORDER BY r.created_at DESC LIMIT ? OFFSET ?",
                params + [limit, offset],
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT r.*, s.tokens_per_sec_avg, s.duration_seconds, d.filename"
                " FROM generation_runs r"
                " LEFT JOIN run_stats s ON s.run_id = r.id"
                " LEFT JOIN documents d ON d.id = r.document_id"
                " ORDER BY r.created_at DESC LIMIT ? OFFSET ?",
                params + [limit, offset],
            ).fetchall()
        return {"items": rows, "total": total}


def runs_update_counters(run_id: str, done: int, skipped: int) -> None:
    with tx() as conn:
        conn.execute(
            "UPDATE generation_runs SET done = ?, skipped = ? WHERE id = ?",
            (done, skipped, run_id),
        )


def runs_update_plan(run_id: str, sections: list[str], total_planned: int) -> None:
    """F31: the outline is built inside the generation job, so a run that started with
    no section ids learns them (and the real planned total) once the outline exists."""
    with tx() as conn:
        conn.execute(
            "UPDATE generation_runs SET sections = ?, total_planned = ? WHERE id = ?",
            (json.dumps(sections), total_planned, run_id),
        )


def runs_update_status(run_id: str, status: str) -> None:
    with tx() as conn:
        conn.execute("UPDATE generation_runs SET status = ? WHERE id = ?", (status, run_id))


def runs_last_completed():
    with db() as conn:
        return conn.execute(
            "SELECT * FROM generation_runs WHERE status = 'done' ORDER BY created_at DESC LIMIT 1"
        ).fetchone()


def runs_delete(run_id: str) -> bool:
    """Per-run delete with cascade to questions + run_stats (FK ON DELETE CASCADE, FR-16)."""
    with tx() as conn:
        cursor = conn.execute("DELETE FROM generation_runs WHERE id = ?", (run_id,))
        return cursor.rowcount > 0
