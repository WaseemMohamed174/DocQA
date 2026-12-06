# tests/test_F05_fts5_update_trigger.py
# CORE_FEATURE: F05
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: the AFTER UPDATE trigger keeps the FTS index in step with edited chunks
"""fts5_update_trigger_keeps_index (C24 2b): the external-content index is maintained
by triggers - until now an UPDATE of a chunk row left a STALE index entry (delete
missing). The new document_chunks_au trigger removes the old entry and indexes the
new one, so the old term stops matching, the new term matches, and the FTS
integrity-check still passes."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/fts_update.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries import chunks as chunks_queries  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402
from database.connection import db  # noqa: E402
from shared.text import normalize_arabic  # noqa: E402

doc_id = documents_queries.documents_insert(
    "update.txt", ".txt", 10, "sha_update1", "/tmp/update.txt", "en")
chunks_queries.chunks_replace_for_document(doc_id, [
    {"seq": 0, "text": "The mitochondrion is the powerhouse of the cell.",
     "section_title": "Biology"},
])

hits = chunks_queries.chunks_fts_search("mitochondrion", limit=5)
assert len(hits) == 1, f"the original term must be indexed: {len(hits)}"
chunk_id = hits[0]["id"]

# a hand UPDATE must carry BOTH columns (text + its normalized search form) - the
# trigger indexes exactly what the row says
with db() as conn:
    conn.execute(
        "UPDATE document_chunks SET text = ?, text_norm = ? WHERE id = ?",
        ("The nucleus stores the cell DNA.", normalize_arabic("The nucleus stores the cell DNA."),
         chunk_id))

assert chunks_queries.chunks_fts_search("mitochondrion") == [], \
    "the OLD term still matches after the UPDATE - the au trigger did not fire"
hits = chunks_queries.chunks_fts_search("nucleus", limit=5)
assert len(hits) == 1 and hits[0]["id"] == chunk_id, \
    f"the NEW term must be indexed after the UPDATE: {len(hits)}"

# the same contract on the Arabic path: normalize in Python, index matches
with db() as conn:
    conn.execute(
        "UPDATE document_chunks SET text = ?, text_norm = ? WHERE id = ?",
        ("الميتوكوندريون ينتج الطاقة.", normalize_arabic("الميتوكوندريون ينتج الطاقة."), chunk_id))
assert chunks_queries.chunks_fts_search("نواة") == []
hits = chunks_queries.chunks_fts_search("الميتوكوندريون", limit=5)
assert len(hits) == 1, f"the updated Arabic term must be indexed: {len(hits)}"

with db() as conn:
    conn.execute("INSERT INTO document_chunks_fts(document_chunks_fts) VALUES('integrity-check')")
print("PASS fts5_update_trigger_keeps_index")
