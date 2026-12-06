# ============== [DOCUMENTS QUERIES] ==============

import uuid

from database.connection import db, tx, utc_now
from shared.constants import DOC_STRUCTURE_PREFIX

READY_STATUSES = ("ready", "outline_ready")


def documents_next_id() -> str:
    return f"doc_{uuid.uuid4().hex[:12]}"


def documents_insert(filename: str, ext: str, size_bytes: int, sha256: str,
                     stored_path: str, language: str, doc_id: str | None = None) -> str:
    """Insert one document. The id is generated HERE and returned - callers that already
    generated one (the upload route, which names the stored file with it) pass it via
    doc_id so the row, the stored file and the jobs rows all agree on one id."""
    if doc_id is None:
        doc_id = documents_next_id()
    with tx() as conn:
        conn.execute(
            "INSERT INTO documents(id, filename, ext, size_bytes, sha256, stored_path,"
            " pages, chunk_count, language, status, error, created_at)"
            " VALUES(?, ?, ?, ?, ?, ?, 0, 0, ?, 'uploaded', NULL, ?)",
            (doc_id, filename, ext, size_bytes, sha256, stored_path, language, utc_now()),
        )
    return doc_id


def documents_get_by_id(doc_id: str):
    with db() as conn:
        return conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()


def documents_get_by_sha256(sha256: str):
    """Any twin with the same content: ready twins mean duplicate; a failed twin is
    re-ingested (retry) by the caller."""
    with db() as conn:
        return conn.execute(
            "SELECT * FROM documents WHERE sha256 = ? ORDER BY created_at DESC LIMIT 1",
            (sha256,),
        ).fetchone()


def documents_list() -> list:
    with db() as conn:
        rows = conn.execute("SELECT * FROM documents ORDER BY created_at DESC").fetchall()
        total = len(rows)
        return {"items": rows, "total": total}


def documents_update_status(doc_id: str, status: str, error: str | None = None) -> None:
    with tx() as conn:
        conn.execute(
            "UPDATE documents SET status = ?, error = ? WHERE id = ?", (status, error, doc_id)
        )


def documents_update_counts(doc_id: str, pages: int, chunk_count: int) -> None:
    with tx() as conn:
        conn.execute(
            "UPDATE documents SET pages = ?, chunk_count = ? WHERE id = ?",
            (pages, chunk_count, doc_id),
        )


def documents_delete(doc_id: str) -> bool:
    """Delete the document row (chunks cascade via the FK) AND the doc_structure key
    in ONE transaction (C24, 2a): the outline used to survive as an orphaned
    app_state row and accumulated for every deleted document. The shared connection
    is committed by the tx() context - both deletes land together or neither does."""
    with tx() as conn:
        conn.execute("DELETE FROM app_state WHERE key = ?",
                     (f"{DOC_STRUCTURE_PREFIX}{doc_id}",))
        cursor = conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        return cursor.rowcount > 0
