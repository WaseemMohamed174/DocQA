# tests/test_F05_fts5_arabic.py
# CORE_FEATURE: F05
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: FTS5 indexes and finds Arabic text (token-level contract)
"""fts5_arabic_tokenizer_works: Arabic chunks are indexed and found by their exact
tokens, by prefix, and by multi-word queries; mixed Arabic+Latin queries never raise.
(The unicode61 tokenizer matches whole tokens - the article-prefixed form needs a
prefix query; diacritics matching is NOT promised and not asserted here.)"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/fts_arabic.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries import chunks as chunks_queries  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402

doc_id = documents_queries.documents_insert(
    "علم.txt", ".txt", 10, "sha_arabic1", "/tmp/arabic.txt", "ar")
chunks_queries.chunks_replace_for_document(doc_id, [
    {"seq": 0, "text": "التمثيل الضوئي هو عملية تحويل ضوء الشمس إلى طاقة.", "section_title": "النبات"},
    {"seq": 1, "text": "الخلية هي وحدة بناء الكائن الحي.", "section_title": "الأحياء"},
])

# exact-token match (the honest unicode61 contract)
hits = chunks_queries.chunks_fts_search("التمثيل الضوئي", limit=5)
assert hits and hits[0]["seq"] == 0, f"Arabic search failed: {len(hits)} hits"

# article-prefixed token found via its own token
hits = chunks_queries.chunks_fts_search("الضوئي")
assert hits and hits[0]["seq"] == 0, "the article-prefixed token was not found"

hits = chunks_queries.chunks_fts_search("الخلية")
assert hits and hits[0]["seq"] == 1, "second Arabic chunk not found"

# prefix search finds the stem
hits = chunks_queries.chunks_fts_search("التمثي*")
assert hits, "prefix search failed"

# a query with diacritics must never crash the search path
hits = chunks_queries.chunks_fts_search("التَّمثِيل")
assert isinstance(hits, list), "diacritics input must not raise"

# mixed Arabic + Latin query still works
hits = chunks_queries.chunks_fts_search("الخلية DNA")
assert isinstance(hits, list), "mixed-language query must not raise"
print("PASS fts5_arabic_tokenizer_works")
