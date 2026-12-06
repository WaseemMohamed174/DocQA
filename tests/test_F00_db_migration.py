# tests/test_F00_db_migration.py
# CORE_FEATURE: F00
# CORE_RUNTIME: database
# CORE_TIMEOUT: 120
# CORE_TITLE: v3.0 migration roundtrip on a scratch database
"""db_migration_roundtrip: init a scratch DB, simulate legacy v2.0 columns, run the
migration, assert the removed columns are gone and run_stats/FTS5 exist."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "database"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/migration.db"

from database.connection import connect  # noqa: E402
from database.migrate_v3 import migrate  # noqa: E402

# a LEGACY v2.0 database: only the old tables, with the columns v3.0 removed
conn = connect()
with conn:
    conn.execute("CREATE TABLE documents (id TEXT PRIMARY KEY, filename TEXT, ext TEXT,"
                 " size_bytes INTEGER, sha256 TEXT, stored_path TEXT, pages INTEGER,"
                 " chunk_count INTEGER, language TEXT, status TEXT, error TEXT, created_at TEXT)")
    conn.execute("CREATE TABLE generation_runs (id TEXT PRIMARY KEY, document_id TEXT,"
                 " backend TEXT DEFAULT 'ollama', model TEXT, sections TEXT, types TEXT,"
                 " per_section INTEGER, language TEXT, total_planned INTEGER, done INTEGER,"
                 " skipped INTEGER, status TEXT, created_at TEXT)")
    conn.execute("CREATE TABLE questions (id INTEGER PRIMARY KEY, run_id TEXT,"
                 " section_id TEXT, topic TEXT, qtype TEXT, question TEXT, options TEXT,"
                 " answer TEXT, evidence_state TEXT DEFAULT 'unchecked', grounded INTEGER DEFAULT 0,"
                 " source_chunk_id INTEGER, source_page INTEGER, created_at TEXT)")
    conn.execute(
        "INSERT INTO documents(id, filename, ext, size_bytes, sha256, stored_path, created_at)"
        " VALUES('doc_legacy1', 'old.txt', '.txt', 3, 'sha_legacy1', '/tmp/old.txt', datetime('now'))"
    )
    conn.execute(
        "INSERT INTO generation_runs(id, document_id, backend, model, sections, types,"
        " per_section, language, total_planned, done, skipped, status, created_at)"
        " VALUES('run_legacy1', 'doc_legacy1', 'gguf', 'qwen:7b', '[]', '[]', 1, 'auto',"
        " 0, 0, 0, 'done', datetime('now'))"
    )
    conn.execute(
        "INSERT INTO questions(run_id, qtype, question, answer, evidence_state, grounded, created_at)"
        " VALUES('run_legacy1', 'mcq', 'What?', 'A', 'unchecked', 0, datetime('now'))"
    )
conn.close()

actions = migrate(None, dry_run=False)
assert any("rebuilt generation_runs" in a for a in actions), f"generation_runs not rebuilt: {actions}"
assert any("rebuilt questions" in a for a in actions), f"questions not rebuilt: {actions}"
assert any("run_stats" in a for a in actions), f"run_stats not created: {actions}"

conn = connect()
columns_runs = [r["name"] for r in conn.execute("PRAGMA table_info(generation_runs)")]
columns_questions = [r["name"] for r in conn.execute("PRAGMA table_info(questions)")]
tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

assert "backend" not in columns_runs, f"legacy backend column survived: {columns_runs}"
assert "evidence_state" not in columns_questions, f"evidence_state survived: {columns_questions}"
assert "grounded" not in columns_questions, f"grounded survived: {columns_questions}"
assert "run_stats" in tables and "document_chunks_fts" in tables, f"missing v3 tables: {tables}"

# the legacy DATA survives the rebuild (only the columns are removed)
row = conn.execute("SELECT model, done FROM generation_runs WHERE id = 'run_legacy1'").fetchone()
assert row is not None and row["model"] == "qwen:7b", f"legacy data lost in the rebuild: {row}"
question = conn.execute("SELECT qtype, answer FROM questions WHERE run_id = 'run_legacy1'").fetchone()
assert question is not None and question["qtype"] == "mcq", f"legacy questions lost: {question}"
conn.close()

# idempotent: a second run changes nothing and does not raise
actions2 = migrate(None, dry_run=False)
assert not any("rebuilt" in a for a in actions2), f"second migration rebuilt again: {actions2}"
print("PASS db_migration_roundtrip:", actions)
