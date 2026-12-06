# tests/test_F05_fts5_edge_cases.py
# CORE_FEATURE: F05
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: hostile and degenerate search queries never raise and never change meaning
"""fts5_query_edge_cases (C24 2e): NUL bytes, control characters, over-long queries
(> FTS_QUERY_MAX_CHARS), symbol-only queries and dangerous FTS5 phrases (NEAR /
AND / OR / * / embedded quotes) all return a plain list - no exception, no SQL
error - and an operator-looking term stays a LITERAL (a quoted OR/NEAR can never
escalate the query into something broader than the user's words)."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/fts_edge.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries import chunks as chunks_queries  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402

doc_id = documents_queries.documents_insert(
    "edge.txt", ".txt", 10, "sha_edge1", "/tmp/edge.txt", "en")
chunks_queries.chunks_replace_for_document(doc_id, [
    {"seq": 0, "text": "Photosynthesis needs light.", "section_title": "Plants"},
    {"seq": 1, "text": "NEAR the volcano scientists measured OR gas.", "section_title": "Volcano"},
    {"seq": 2, "text": "Unicorns do not exist in this corpus.", "section_title": "Myths"},
])

HOSTILE = [
    "\x00",                          # bare NUL
    "photosyn\x00thesis",            # NUL inside a real term
    "ab\tc",                         # control character inside the query
    "x" * 600,                       # over FTS_QUERY_MAX_CHARS
    "photosynthesis " + "filler " * 200,   # over the cap, first term still meaningful
    "!!!", "***", "-", "*", "|",     # symbol-only queries
    'NEAR("photosynthesis" "light")',   # FTS5 operator syntax
    "photosynthesis NEAR/5 light",
    '" OR 1=1 --',                   # classic SQL injection shape
    "photosynthesis OR nonexistentwordzz",
    'photosynthesis" OR document_chunks_fts MATCH "x',
    "AND OR NOT",
    "",
    "   ",
]
for probe in HOSTILE:
    result = chunks_queries.chunks_fts_search(probe, limit=10)
    assert isinstance(result, list), f"query {probe[:30]!r} did not return a list: {result!r}"
    result_any = chunks_queries.chunks_fts_search(probe, limit=10, match="any")
    assert isinstance(result_any, list), f"match=any query {probe[:30]!r} raised: {result_any!r}"

# degenerate queries degrade to empty - they never match EVERYTHING
assert chunks_queries.chunks_fts_search("!!!") == [], "a symbol-only query matched rows"
assert chunks_queries.chunks_fts_search('" OR 1=1 --') == [], "the injection shape matched rows"

# the same query shape through match="any" must NOT open the operators: the payload
# cannot turn into 'everything matches' or a syntax error
for probe in ('photosynthesis" OR 1=1 OR "', "volcano OR nonexistentwordzz",
              '"photosynthesis" OR "nonexistentwordzz"'):
    hits = chunks_queries.chunks_fts_search(probe, limit=50, match="any")
    assert {h["seq"] for h in hits} <= {0, 1}, \
        f"match=any widened the query beyond its real words: {probe!r} -> {len(hits)} hits"

# operator-looking words stay literal: the chunk containing the WORD NEAR is found
# by the word itself, and an operator-shaped query keeps the strict AND semantics
hits = chunks_queries.chunks_fts_search("NEAR", limit=10)
assert {h["seq"] for h in hits} == {1}, f"the literal NEAR word must be searchable: {len(hits)}"
assert {h["seq"] for h in chunks_queries.chunks_fts_search("volcano OR gas", limit=10)} == {1}, \
    "an operator-shaped query must stay a literal AND (the chunk containing all three words)"
assert chunks_queries.chunks_fts_search("photosynthesis OR nonexistentwordzz", limit=10) == [], \
    "OR in match=all must stay a literal term, not a boolean operator"

# the over-long query still finds its meaningful first term in the OR mode
# (truncation keeps the query usable - it never becomes a failure)
long_probe = "photosynthesis " + "filler " * 200
hits = chunks_queries.chunks_fts_search(long_probe, limit=10, match="any")
assert {h["seq"] for h in hits} == {0}, \
    f"the truncated long query must still match its real term: {[h['seq'] for h in hits]}"
print("PASS fts5_query_edge_cases")
