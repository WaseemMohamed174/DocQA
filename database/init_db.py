# ============== [INIT] ==============
# Creates the whole schema from scratch on a fresh database file; safe to re-run at
# every launch (the Launcher before_launch hook runs exactly this).

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
if str(_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(_ROOT / "backend"))   # C24: the upgrade path normalizes via shared.text

from database import schema  # noqa: E402
from database.connection import connect, database_path, utc_now  # noqa: E402


def init_database(conn) -> list[str]:
    """Create every table, index, FTS5 virtual table and trigger, then bring an
    EXISTING database up to the current shape (C24). Returns what was created/changed."""
    created: list[str] = []
    for statement in schema.ALL_STATEMENTS:
        conn.execute(statement)
        first_word = statement.split()[1].lower()
        name = statement.split()[2]
        created.append(f"{first_word}:{name}")
    created.extend(ensure_chunks_fts_norm(conn))
    created.extend(ensure_questions_thinking(conn))
    conn.execute(
        "INSERT INTO app_state(key, value, updated_at) VALUES('schema.version', '3.0', ?)"
        " ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (utc_now(),),
    )
    conn.commit()
    return created


def ensure_questions_thinking(conn) -> list[str]:
    """v2.0.0 (point 7): the nullable questions.thinking column. A fresh database gets it
    from the DDL; an existing one gets it here (idempotent, old rows keep NULL)."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(questions)")}
    if not columns or "thinking" in columns:
        return []
    with conn:
        conn.execute("ALTER TABLE questions ADD COLUMN thinking TEXT")
    return ["added questions.thinking"]


def ensure_chunks_fts_norm(conn) -> list[str]:
    """C24 (F05): bring ANY database to the normalized-chunks shape, idempotently -
    a fresh database (just created by ALL_STATEMENTS) needs nothing, an existing
    v3.0 file gets: the text_norm column, a backfill of every stored chunk
    (normalize_arabic of the raw text), the FTS5 table rebuilt OVER text_norm and
    the three sync triggers (insert / delete / the NEW update trigger) recreated.
    One atomic step: the rebuild only runs after the backfill, so the index and
    the content table never disagree."""
    actions: list[str] = []
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(document_chunks)")}
    if not columns:
        return actions   # document_chunks itself does not exist yet (fresh legacy path)
    fts_row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='document_chunks_fts'"
    ).fetchone()
    fts_has_norm = bool(fts_row) and "text_norm" in (fts_row["sql"] or "")
    if "text_norm" in columns and fts_has_norm:
        return actions   # already current: ALL_STATEMENTS created everything (incl. the au trigger)
    from shared.text import normalize_arabic   # lazy: only the upgrade needs it
    with conn:
        if "text_norm" not in columns:
            conn.execute("ALTER TABLE document_chunks ADD COLUMN text_norm TEXT")
            actions.append("added document_chunks.text_norm")
        # the old trigger bodies reference the OLD fts columns - drop them before the
        # rebuild (the update trigger would also fire on every backfill UPDATE)
        for trigger in ("document_chunks_ai", "document_chunks_ad", "document_chunks_au"):
            conn.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        conn.execute("DROP TABLE IF EXISTS document_chunks_fts")
        conn.execute(schema.CREATE_DOCUMENT_CHUNKS_FTS)
        stale = conn.execute(
            "SELECT id, text FROM document_chunks WHERE text_norm IS NULL").fetchall()
        for row in stale:
            conn.execute("UPDATE document_chunks SET text_norm = ? WHERE id = ?",
                         (normalize_arabic(row["text"]), row["id"]))
        if stale:
            actions.append(f"normalized {len(stale)} stored chunks")
        for statement in schema.FTS_SYNC_TRIGGERS:
            conn.execute(statement)
        conn.execute("INSERT INTO document_chunks_fts(document_chunks_fts) VALUES('rebuild')")
    actions.append("rebuilt document_chunks_fts over text_norm (ai/ad/au triggers)")
    return actions


def initialize(url: str | None = None) -> Path:
    conn = connect(url)
    try:
        init_database(conn)
    finally:
        conn.close()
    return database_path(url)


if __name__ == "__main__":
    path = initialize()
    conn = connect()
    supported = schema.fts5_supported(conn)
    conn.close()
    print(f"database ready: {path} (FTS5 available: {supported})")
