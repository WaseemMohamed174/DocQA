# tests/test_F05_fts5_delete_cascade.py
# CORE_FEATURE: F05
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: deleting a document cleans chunks, the FTS index and doc_structure together
"""fts5_delete_cascade_cleans_index (C24 2a + 2b): documents_delete removes the chunk
rows (FK cascade), the ad trigger leaves ZERO index rows for the deleted ids, the
doc_structure:<doc_id> app_state key goes with them in the SAME transaction (it used
to survive as an orphan), and the FTS integrity-check still passes afterwards."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/fts_cascade.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries import chunks as chunks_queries  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402
from database.queries.app_state import app_state_get, app_state_set  # noqa: E402
from database.connection import db  # noqa: E402

doc_id = documents_queries.documents_insert(
    "cascade.txt", ".txt", 10, "sha_cascade1", "/tmp/cascade.txt", "en")
chunks_queries.chunks_replace_for_document(doc_id, [
    {"seq": 0, "text": "Photosynthesis converts light into energy.", "section_title": "Biology"},
    {"seq": 1, "text": "التمثيل الضوئي يحول الضوء إلى طاقة.", "section_title": "النبات"},
])
app_state_set(f"doc_structure:{doc_id}", '{"sections": [{"id": "sec_1"}]}')

hits_before = chunks_queries.chunks_fts_search("photosynthesis", limit=5)
assert len(hits_before) == 1, f"the chunk must be searchable before the delete: {len(hits_before)}"
assert app_state_get(f"doc_structure:{doc_id}") is not None, "the outline key must exist before the delete"

with db() as conn:
    chunk_ids = [r["id"] for r in conn.execute(
        "SELECT id FROM document_chunks WHERE document_id = ?", (doc_id,)).fetchall()]
assert chunk_ids, "no chunk ids captured"

assert documents_queries.documents_delete(doc_id) is True, "documents_delete must report success"
assert documents_queries.documents_delete(doc_id) is False, "a second delete must report not-found"

with db() as conn:
    left_chunks = conn.execute(
        "SELECT COUNT(*) FROM document_chunks WHERE document_id = ?", (doc_id,)).fetchone()[0]
    placeholders = ",".join("?" * len(chunk_ids))
    left_fts = conn.execute(
        f"SELECT COUNT(*) FROM document_chunks_fts WHERE rowid IN ({placeholders})",
        chunk_ids).fetchone()[0]
    structure_row = conn.execute(
        "SELECT 1 FROM app_state WHERE key = ?", (f"doc_structure:{doc_id}",)).fetchone()
    conn.execute("INSERT INTO document_chunks_fts(document_chunks_fts) VALUES('integrity-check')")

assert left_chunks == 0, f"chunks survived the delete: {left_chunks}"
assert left_fts == 0, f"FTS index rows survived the delete: {left_fts}"
assert structure_row is None, "the doc_structure key survived the delete (C24 2a)"
assert chunks_queries.chunks_fts_search("photosynthesis") == [], "the index still answers the old term"
assert chunks_queries.chunks_fts_search("التمثيل") == [], "the index still answers the Arabic term"
print("PASS fts5_delete_cascade_cleans_index")
