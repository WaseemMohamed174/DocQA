# tests/test_F05_fts5_match_modes.py
# CORE_FEATURE: F05
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: match=all/any modes, the one-document filter and the limit clamp
"""fts5_match_any_and_doc_filter (C24 2d): the default match="all" keeps the strict
AND semantics (a natural-language question that does not share EVERY word stays
empty), match="any" ORs the quoted terms so the same question finds its chunk,
document_id narrows the search to one document, and limit is clamped into
[1, 50] no matter what the caller passes. The returned rows keep their shape."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/fts_modes.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries import chunks as chunks_queries  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402

doc_a = documents_queries.documents_insert(
    "modes_a.txt", ".txt", 10, "sha_modes_a", "/tmp/a.txt", "en")
chunks_queries.chunks_replace_for_document(doc_a, [
    {"seq": 0, "text": "Photosynthesis needs light and water.", "section_title": "Plants"},
    {"seq": 1, "text": "Respiration releases energy for the cell.", "section_title": "Cells"},
])
doc_b = documents_queries.documents_insert(
    "modes_b.txt", ".txt", 10, "sha_modes_b", "/tmp/b.txt", "en")
chunks_queries.chunks_replace_for_document(doc_b, [
    {"seq": 0, "text": "The volcano erupted and the energy shook the valley.",
     "section_title": "Geology"},
])

# a natural question shares SOME words with one chunk and never shares all of them
question = "what does photosynthesis need to work"
assert chunks_queries.chunks_fts_search(question, limit=10) == [], \
    "match=all must stay strict for a natural-language question"
hits_any = chunks_queries.chunks_fts_search(question, limit=10, match="any")
assert {h["document_id"] for h in hits_any} == {doc_a}, \
    f"match=any must find the photosynthesis chunk: {[dict(h) for h in hits_any]}"

# match=all still finds a chunk that carries BOTH terms
hits_all = chunks_queries.chunks_fts_search("photosynthesis light", limit=10)
assert {h["document_id"] for h in hits_all} == {doc_a} and len(hits_all) == 1, \
    "the strict AND semantics changed"

# the OR mode does not leak into the strict mode and vice versa
assert chunks_queries.chunks_fts_search("photosynthesis volcano", limit=10) == [], \
    "match=all with terms spread over two documents must stay empty"
both = chunks_queries.chunks_fts_search("photosynthesis volcano", limit=10, match="any")
assert {h["document_id"] for h in both} == {doc_a, doc_b}, \
    f"match=any must reach both documents: {[dict(h) for h in both]}"

# document_id narrows a shared term to one document
hits_b = chunks_queries.chunks_fts_search("energy", limit=10, match="any", document_id=doc_b)
assert {h["document_id"] for h in hits_b} == {doc_b} and len(hits_b) == 1, \
    "the document filter must return only that document's chunks"
hits_a = chunks_queries.chunks_fts_search("energy", limit=10, match="any", document_id=doc_a)
assert {h["document_id"] for h in hits_a} == {doc_a} and len(hits_a) == 1, \
    "the document filter must also work for the other document"
assert all("rank" in dict(h) and "text" in dict(h) and "section_title" in dict(h)
           for h in hits_a + hits_b), "the row shape must not change (C24: same columns)"

# the limit clamp: huge values cap at 50, zero/invalid floors at 1 (default stays 10)
doc_c = documents_queries.documents_insert(
    "modes_c.txt", ".txt", 10, "sha_modes_c", "/tmp/c.txt", "en")
chunks_queries.chunks_replace_for_document(doc_c, [
    {"seq": i, "text": f"target item number {i}", "section_title": None}
    for i in range(51)
])
assert len(chunks_queries.chunks_fts_search("target", limit=1000)) == 50, \
    "the limit must cap at FTS_LIMIT_MAX (50)"
assert len(chunks_queries.chunks_fts_search("target", limit=0)) == 1, \
    "the limit must floor at FTS_LIMIT_MIN (1)"
assert len(chunks_queries.chunks_fts_search("target", limit=2)) == 2, \
    "a sane in-range limit passes through unchanged"
assert len(chunks_queries.chunks_fts_search("target")) == 10, \
    "the default limit must stay 10 (no behavior change for existing callers)"
print("PASS fts5_match_any_and_doc_filter")
