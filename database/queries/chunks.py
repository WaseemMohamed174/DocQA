# ============== [CHUNKS QUERIES + FTS5 SEARCH] ==============
# document_chunks rows are replaced atomically per document (ingest re-run safety);
# the FTS5 virtual table is kept in sync by the schema triggers. C24 (F05): the
# index runs over text_norm (the Arabic search form computed at insert time), the
# returned row shape is unchanged (callers still read the ORIGINAL text), every
# query term is normalized + quoted so FTS5 operators can never change the
# statement, and an unusable query degrades to an empty list - never an exception.

import sqlite3

from database.connection import db, tx
from shared.constants import FTS_LIMIT_DEFAULT, FTS_LIMIT_MAX, FTS_LIMIT_MIN, FTS_QUERY_MAX_CHARS
from shared.text import normalize_arabic


def chunks_replace_for_document(doc_id: str, chunks: list[dict]) -> None:
    """Replace every chunk of one document atomically (delete + insert in one transaction).
    Each chunk's text_norm (the search form) is computed HERE from its raw text;
    document_chunks.text keeps the original characters for display and evidence."""
    with tx() as conn:
        conn.execute("DELETE FROM document_chunks WHERE document_id = ?", (doc_id,))
        conn.executemany(
            "INSERT INTO document_chunks(document_id, seq, text, text_norm, section_title,"
            " page, created_at) VALUES(?, ?, ?, ?, ?, ?, datetime('now'))",
            [
                (doc_id, c["seq"], c["text"], normalize_arabic(c["text"]),
                 c.get("section_title"), c.get("page"))
                for c in chunks
            ],
        )


def chunks_list_for_document(doc_id: str) -> list:
    with db() as conn:
        return conn.execute(
            "SELECT * FROM document_chunks WHERE document_id = ? ORDER BY seq", (doc_id,)
        ).fetchall()


def chunks_fts_search(query: str, limit: int = FTS_LIMIT_DEFAULT, match: str = "all",
                      document_id: str | None = None) -> list:
    """Full-text search over the FTS5 index. Every term is normalized and quoted as a
    phrase-safe string, so operators cannot change the statement (parameterized MATCH
    input). match="all" (default) ANDs the terms - the strict behavior; match="any"
    ORs them, so a natural-language question that shares ANY word with a chunk still
    finds it. document_id (optional) narrows the search to ONE document; the limit is
    clamped into [FTS_LIMIT_MIN, FTS_LIMIT_MAX]; rank stays bm25 with the section
    title weighted above the body text. A query that still confuses FTS5 (or an
    empty one) returns [] - an endpoint must never answer 500 for a search."""
    safe_query = _quote_fts(query, match=match)
    if not safe_query:
        return []
    sql = (
        "SELECT c.id, c.document_id, c.seq, c.text, c.section_title, c.page,"
        " bm25(document_chunks_fts, 1.0, 2.0) AS rank"
        " FROM document_chunks_fts f"
        " JOIN document_chunks c ON c.id = f.rowid"
        " WHERE document_chunks_fts MATCH ?"
    )
    params: list = [safe_query]
    if document_id is not None:
        sql += " AND c.document_id = ?"
        params.append(str(document_id))
    sql += " ORDER BY rank LIMIT ?"
    params.append(_clamp_limit(limit))
    with db() as conn:
        try:
            return conn.execute(sql, params).fetchall()
        except sqlite3.OperationalError as error:
            from core.logging import get_logger   # lazy: keeps the database layer import-light
            get_logger("chunks").warning("fts search degraded to an empty result: %s", error)
            return []


def _clamp_limit(limit: int) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError):
        return FTS_LIMIT_DEFAULT
    return max(FTS_LIMIT_MIN, min(value, FTS_LIMIT_MAX))


def _quote_fts(query: str, match: str = "all") -> str:
    """Normalize + quote every whitespace-separated term so FTS5 syntax chars are
    treated as text. A trailing user-supplied '*' becomes a prefix search: it moves
    OUTSIDE the quotes (a star inside quotes is a literal), so '"stem"*' is emitted.
    C24 hardening: control characters (NUL included) never reach SQLite, queries
    longer than FTS_QUERY_MAX_CHARS are truncated, terms with no alphanumeric
    character are dropped (an all-symbols query yields an EMPTY match string, and
    the caller answers [] instead of an FTS5 syntax error), and every term passes
    through normalize_arabic so the query speaks the same language as the index."""
    if not query:
        return ""
    text = "".join(ch for ch in str(query) if ch.isprintable())[:FTS_QUERY_MAX_CHARS]
    joiner = " OR " if str(match).lower() == "any" else " "
    parts: list[str] = []
    for term in text.split():
        is_prefix = term.endswith("*") and len(term) > 1
        stem = normalize_arabic(term[:-1] if is_prefix else term).replace('"', '""')
        if not any(ch.isalnum() for ch in stem):
            continue   # symbols only - no token characters, nothing to match
        if is_prefix:
            parts.append(f'"{stem}"*')
        else:
            parts.append(f'"{stem}"')
    return joiner.join(parts)
