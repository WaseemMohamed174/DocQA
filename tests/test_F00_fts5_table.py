# tests/test_F00_fts5_table.py
# CORE_FEATURE: F00
# CORE_RUNTIME: database
# CORE_TIMEOUT: 120
# CORE_TITLE: fresh database initializes with the FTS5 index and every v3.0 table
"""fts5_table_exists: a from-scratch init creates every ERD table + the FTS5 virtual
table + triggers, and a chunk insert is searchable through the index."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "database"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/fresh.db"

from database.connection import connect  # noqa: E402
from database.init_db import initialize  # noqa: E402
from database import schema  # noqa: E402

initialize()
conn = connect()
assert schema.fts5_supported(conn), "FTS5 is not available in this SQLite build"

tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
EXPECTED = {"documents", "document_chunks", "document_chunks_fts", "jobs",
            "generation_runs", "questions", "run_stats", "app_state"}
missing = EXPECTED - tables
assert not missing, f"missing tables after init: {missing}"

triggers = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
assert {"document_chunks_ai", "document_chunks_ad"} <= triggers, f"FTS triggers missing: {triggers}"

with conn:
    conn.execute(
        "INSERT INTO documents(id, filename, ext, size_bytes, sha256, stored_path, created_at)"
        " VALUES('doc_fts1', 'a.txt', '.txt', 3, 'sha_fts1', '/tmp/a.txt', datetime('now'))"
    )
    conn.execute(
        "INSERT INTO document_chunks(document_id, seq, text, section_title, page, created_at)"
        " VALUES('doc_fts1', 0, 'Photosynthesis converts light into chemical energy',"
        " 'Biology', 1, datetime('now'))"
    )
row = conn.execute(
    "SELECT c.id FROM document_chunks_fts f JOIN document_chunks c ON c.id = f.rowid"
    " WHERE document_chunks_fts MATCH ? ", ('"photosynthesis"',)
).fetchone()
conn.close()
assert row is not None, "FTS5 did not find the inserted chunk"
print("PASS fts5_table_exists: tables", sorted(EXPECTED), "match row", row["id"])
