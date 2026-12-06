# ============== [QUESTIONS QUERIES] ==============
# No evidence_state / grounded columns (R7.T2: the evidence check does not exist in v3.0).

import json

from core.errors import ValidationError
from database.connection import db, tx, utc_now
from shared.constants import FTS_QUERY_MAX_CHARS

QUESTION_TYPES = ("mcq", "true_false", "short_answer", "essay", "fill_blank")

# C31 (D5-ب): the bank page never renders an unbounded table - the default limit is
# 500 and every caller clamps into [1, 1000]; total is always the REAL count.
DEFAULT_BANK_LIMIT = 500
MAX_LIST_LIMIT = 1000


def clamp_limit_offset(limit, offset, default: int) -> tuple[int, int]:
    """C31 (D5-ب): shared clamp for the bank and history listings - a missing limit
    takes the caller's default, garbage falls back to it, and the pair lands in
    offset >= 0, 1 <= limit <= MAX_LIST_LIMIT (1000)."""
    try:
        limit = int(limit) if limit is not None else default
    except (TypeError, ValueError):
        limit = default
    try:
        offset = max(0, int(offset))
    except (TypeError, ValueError):
        offset = 0
    return max(1, min(MAX_LIST_LIMIT, limit)), offset


def questions_insert(run_id: str, section_id: str | None, topic: str | None,
                     qtype: str, question: str, options: list | None, answer: str,
                     source_chunk_id: int | None, source_page: int | None,
                     thinking: str | None = None) -> int:
    with tx() as conn:
        cursor = conn.execute(
            "INSERT INTO questions(run_id, section_id, topic, qtype, question, options,"
            " answer, source_chunk_id, source_page, created_at, thinking)"
            " VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, section_id, topic, qtype, question,
             json.dumps(options) if options is not None else None,
             answer, source_chunk_id, source_page, utc_now(),
             (thinking or None)),
        )
        return cursor.lastrowid


def questions_list_for_run(run_id: str, after: int = 0) -> dict:
    """Incremental read for the bank (after=0 returns the full run)."""
    with db() as conn:
        # document_name = the file this run was generated from (shown on every question card)
        rows = conn.execute(
            "SELECT q.*, r.document_id, d.filename AS document_name FROM questions q"
            " JOIN generation_runs r ON r.id = q.run_id"
            " JOIN documents d ON d.id = r.document_id"
            " WHERE q.run_id = ? AND q.id > ? ORDER BY q.id",
            (run_id, after),
        ).fetchall()
        # questions already delivered (id <= after): the next card continues their numbering
        before = conn.execute(
            "SELECT COUNT(*) AS n FROM questions WHERE run_id = ? AND id <= ?", (run_id, after)
        ).fetchone()["n"]
        total = conn.execute(
            "SELECT COUNT(*) AS n FROM questions WHERE run_id = ?", (run_id,)
        ).fetchone()["n"]
        items = []
        for index, row in enumerate(rows):
            item = dict(row)
            item["seq"] = before + index + 1   # 1-based number of the question inside its run
            items.append(item)
        return {"items": items, "total": total}


def _literal_like(search: str) -> str:
    """C31 (D5-أ): %, _ and \\ in the user's search are LITERAL characters. The old
    code built f"%{search}%" without an ESCAPE clause, so '%' matched every question
    and '100%' matched '100x' (PROBE-proven meaning bug - the parameterization, i.e.
    the SQL-injection safety, was never the problem and stays untouched)."""
    return search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def questions_list_filtered(qtype: str | None = None, search: str = "",
                            document_id: str | None = None,
                            limit=None, offset: int = 0) -> dict:
    """Bank filters (FR-17): question type + free text + document, combinable.
    C31 (D5): the free-text search is parameterized AND escaped (literal %/_/\\),
    qtype is validated against QUESTION_TYPES (a nonsense type is a 400 envelope
    naming the valid types, never a silent []), the search truncates at
    FTS_QUERY_MAX_CHARS (the F05 contract: truncate, never error), and the listing is
    bounded (default 500, clamp 1..1000) with a REAL COUNT total."""
    if qtype and qtype not in QUESTION_TYPES:
        raise ValidationError(
            f"qtype must be one of: {', '.join(QUESTION_TYPES)}")
    search = (search or "")[:FTS_QUERY_MAX_CHARS]
    limit, offset = clamp_limit_offset(limit, offset, DEFAULT_BANK_LIMIT)
    clauses = []
    params: list = []
    if qtype:
        clauses.append("q.qtype = ?")
        params.append(qtype)
    if search:
        needle = f"%{_literal_like(search)}%"
        clauses.append("(q.question LIKE ? ESCAPE '\\' OR q.answer LIKE ? ESCAPE '\\')")
        params.extend([needle, needle])
    if document_id:
        clauses.append("r.document_id = ?")
        params.append(document_id)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with db() as conn:
        total = conn.execute(
            "SELECT COUNT(*) AS n FROM questions q"
            " JOIN generation_runs r ON r.id = q.run_id"
            f" {where}",
            params,
        ).fetchone()["n"]
        rows = conn.execute(
            "SELECT q.*, r.document_id, r.model, d.filename AS document_name FROM questions q"
            " JOIN generation_runs r ON r.id = q.run_id"
            " JOIN documents d ON d.id = r.document_id"
            f" {where} ORDER BY q.id DESC LIMIT ? OFFSET ?",
            params + [limit, offset],
        ).fetchall()
        return {"items": rows, "total": total}


def questions_count_for_run(run_id: str) -> int:
    with db() as conn:
        return conn.execute(
            "SELECT COUNT(*) AS n FROM questions WHERE run_id = ?", (run_id,)
        ).fetchone()["n"]
