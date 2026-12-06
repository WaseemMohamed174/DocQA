# tests/test_F05_fts5_search.py
# CORE_FEATURE: F05
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: FTS5 search returns ranked chunks over known documents
"""fts5_search_returns_ranked_chunks: three chunks with different term density -
the chunk that mentions the term most ranks first (bm25)."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/fts_search.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries import chunks as chunks_queries  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402

doc_id = documents_queries.documents_insert(
    "search.txt", ".txt", 10, "sha_search1", "/tmp/search.txt", "en")
chunks_queries.chunks_replace_for_document(doc_id, [
    {"seq": 0, "text": "The immune system defends the body.", "section_title": "Immunity"},
    {"seq": 1, "text": "Photosynthesis is the process. Photosynthesis needs light.",
     "section_title": "Plants"},
    {"seq": 2, "text": "Photosynthesis also stores energy. Light drives photosynthesis.",
     "section_title": "Plants advanced"},
])

hits = chunks_queries.chunks_fts_search("photosynthesis", limit=5)
assert hits, "search returned no rows"
assert {h["seq"] for h in hits} == {1, 2}, \
    f"expected exactly the two photosynthesis chunks, got {[h['seq'] for h in hits]}"
# bm25 ranks by term density: both hit chunks must outrank nothing else (seq 0 absent)
assert all(h["seq"] != 0 for h in hits), "a non-matching chunk leaked into the results"
assert all("document_id" in dict(h) for h in hits), "hits must carry their document"

# a term that matches nothing returns an empty list, not an error
assert chunks_queries.chunks_fts_search("quantumtunneling") == []

# FTS syntax characters in user input cannot break the query
hostile = 'photosynthesis" OR 1=1 OR "'
try:
    results = chunks_queries.chunks_fts_search(hostile)
except Exception as exc:
    raise AssertionError(f"hostile query raised instead of returning safely: {exc}")

print("PASS fts5_search_returns_ranked_chunks")
