# tests/test_F05_fts5_norm_migration.py
# CORE_FEATURE: F05
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: an old v3.0 database upgrades to text_norm + the update trigger without data loss
"""migration_adds_update_trigger_and_text_norm (C24 2c): a database built with the
PREVIOUS v3.0 shape (document_chunks without text_norm, the FTS table over the raw
text, only the insert/delete triggers) is upgraded IN PLACE by init_database (the
same code every launch runs): the text_norm column appears and is backfilled with
normalize_arabic, the FTS table is rebuilt over text_norm, all three triggers exist
(insert / delete / the NEW update trigger), every stored character survives, the
normalized queries find the decorated Arabic text, the FTS integrity-check passes,
and a second run changes nothing (idempotent)."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

DB_PATH = Path(tempfile.mkdtemp()) / "norm_migration.db"
os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"

from database.connection import connect  # noqa: E402
from database.init_db import init_database  # noqa: E402

# ---- the OLD v3.0 shape (pre-C24): no text_norm, FTS over text, no update trigger ----
conn = connect()
with conn:
    conn.execute("""
        CREATE TABLE documents (
            id TEXT PRIMARY KEY, filename TEXT NOT NULL, ext TEXT NOT NULL,
            size_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL UNIQUE, stored_path TEXT NOT NULL,
            pages INTEGER NOT NULL DEFAULT 0, chunk_count INTEGER NOT NULL DEFAULT 0,
            language TEXT NOT NULL DEFAULT 'en', status TEXT NOT NULL DEFAULT 'uploaded',
            error TEXT, created_at TEXT NOT NULL)""")
    conn.execute("""
        CREATE TABLE document_chunks (
            id INTEGER PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            seq INTEGER NOT NULL, text TEXT NOT NULL, section_title TEXT, page INTEGER,
            created_at TEXT NOT NULL)""")
    conn.execute("""
        CREATE VIRTUAL TABLE document_chunks_fts USING fts5(
            text, section_title, content='document_chunks', content_rowid='id',
            tokenize='unicode61 remove_diacritics 2')""")
    conn.execute("""
        CREATE TRIGGER document_chunks_ai AFTER INSERT ON document_chunks BEGIN
            INSERT INTO document_chunks_fts(rowid, text, section_title)
            VALUES (new.id, new.text, new.section_title); END""")
    conn.execute("""
        CREATE TRIGGER document_chunks_ad AFTER DELETE ON document_chunks BEGIN
            INSERT INTO document_chunks_fts(document_chunks_fts, rowid, text, section_title)
            VALUES ('delete', old.id, old.text, old.section_title); END""")
    conn.execute("CREATE TABLE app_state (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)")
    conn.execute(
        "INSERT INTO documents(id, filename, ext, size_bytes, sha256, stored_path, created_at)"
        " VALUES('doc_old1', 'old.txt', '.txt', 3, 'sha_old1', '/tmp/old.txt', datetime('now'))")
    OLD_TEXTS = [
        "رأى مُحَمَّد في الحديقة.",        # stored WITH harakat - unfindable as محمد before C24
        "Photosynthesis converts light into energy.",
    ]
    for seq, text in enumerate(OLD_TEXTS):
        conn.execute(
            "INSERT INTO document_chunks(document_id, seq, text, section_title, created_at)"
            " VALUES('doc_old1', ?, ?, 'title', datetime('now'))", (seq, text))
conn.close()

# ---- the upgrade (exactly what init_database runs at every launch) ----
conn = connect()
actions = init_database(conn)
with conn:
    columns = [r["name"] for r in conn.execute("PRAGMA table_info(document_chunks)")]
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    triggers = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
    fts_sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='document_chunks_fts'").fetchone()
    stored_texts = [r["text"] for r in
                    conn.execute("SELECT text FROM document_chunks ORDER BY seq").fetchall()]
    norms = [r["text_norm"] for r in
             conn.execute("SELECT text_norm FROM document_chunks ORDER BY seq").fetchall()]
    conn.execute("INSERT INTO document_chunks_fts(document_chunks_fts) VALUES('integrity-check')")
conn.close()

assert "text_norm" in columns, f"text_norm missing after the upgrade: {columns}"
assert "document_chunks_fts" in tables
assert {"document_chunks_ai", "document_chunks_ad", "document_chunks_au"} <= triggers, \
    f"the sync triggers (incl. the NEW update trigger) are missing: {triggers}"
assert fts_sql is not None and "text_norm" in (fts_sql["sql"] or ""), \
    "the FTS table still indexes the raw text"
assert stored_texts == OLD_TEXTS, f"stored characters were lost in the upgrade: {stored_texts}"
assert norms[0] == "راي محمد في الحديقة." and norms[1] == OLD_TEXTS[1], \
    f"the backfill did not normalize the Arabic (or touched the Latin text): {norms}"

# the data survived AND the normalized query finds the decorated Arabic text
from database.queries import chunks as chunks_queries  # noqa: E402
hits = chunks_queries.chunks_fts_search("محمد", limit=10)
assert {h["seq"] for h in hits} == {0}, \
    f"the normalized query must find the harakat-stored chunk after the upgrade: {len(hits)}"
assert {h["seq"] for h in chunks_queries.chunks_fts_search("photosynthesis")} == {1}

# idempotent: a second run performs no further upgrade work
conn = connect()
actions2 = init_database(conn)
conn.close()
upgrade_work = [a for a in actions if "text_norm" in a or "rebuilt" in a or "normalized" in a]
assert upgrade_work, f"the first run must report the upgrade actions: {actions}"
upgrade_work2 = [a for a in actions2 if "text_norm" in a or "rebuilt" in a or "normalized" in a]
assert not upgrade_work2, f"the second run must be a no-op: {actions2}"
print("PASS migration_adds_update_trigger_and_text_norm:", upgrade_work)
