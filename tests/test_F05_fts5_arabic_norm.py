# tests/test_F05_fts5_arabic_norm.py
# CORE_FEATURE: F05
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: Arabic normalization makes harakat, hamza, alef maqsura and tatweel searchable
"""fts5_arabic_normalization (C24 2c): a query in the SIMPLIFIED form finds chunks
stored WITH harakat (مُحَمَّد), with alef hamza variants (أحمد / إحمد), with alef
maqsura (على) and with tatweel (الـتـمـثـيـل) - because both the indexed text_norm
and the query terms go through normalize_arabic. The STORED text keeps the original
characters (display and evidence are never rewritten), and ة stays ة."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/fts_arabic_norm.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries import chunks as chunks_queries  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402
from shared.text import normalize_arabic  # noqa: E402

RAW_TEXTS = [
    "رأى مُحَمَّد في الحديقة.",                       # harakat everywhere
    "قابل أحمد وإحمد وعلم أخته.",                     # alef hamza variants
    "جلس على الأرض.",                                 # alef maqsura + alef with hamza
    "الـتـمـثـيـل الضوئي عملية مهمة.",                 # tatweel stretched word
]

doc_id = documents_queries.documents_insert(
    "norm.txt", ".txt", 10, "sha_norm1", "/tmp/norm.txt", "ar")
chunks_queries.chunks_replace_for_document(doc_id, [
    {"seq": seq, "text": text, "section_title": "عنوان"}
    for seq, text in enumerate(RAW_TEXTS)
])


def seqs_of(query: str, **kwargs) -> set:
    return {h["seq"] for h in chunks_queries.chunks_fts_search(query, limit=50, **kwargs)}


# the simplified query finds the decorated storage (the whole point of 2c)
assert 0 in seqs_of("محمد"), "a query without harakat must find مُحَمَّد"
assert 1 in seqs_of("احمد"), "the bare-alef query must find أحمد (C24 unification)"
assert 1 in seqs_of("احمد إحمد"), "both hamza variants must be reachable"
assert 2 in seqs_of("علي"), "the yeh query must find على (alef maqsura unified)"
assert 3 in seqs_of("التمثيل"), "the plain query must find الـتـمـثـيـل (tatweel stripped)"

# symmetric: the decorated query is normalized the same way
assert 0 in seqs_of("مُحَمَّد"), "the diacritic query must land on the same chunk"

# multi-term strictness still works on normalized text
assert seqs_of("محمد الحديقة") == {0}, "match=all must keep the AND semantics"
assert seqs_of("محمد الحديقة", match="any") == {0}, "any must not widen a matching pair"

# teh marbuta is a real letter: ة is NOT unified with ه (R7 scope)
assert seqs_of("مهمة") == {3} and 3 not in seqs_of("مهمه"), "ة must stay distinct from ه"

# the STORED text is untouched: every original character is still there
stored = {int(c["seq"]): str(c["text"]) for c in chunks_queries.chunks_list_for_document(doc_id)}
for seq, raw in enumerate(RAW_TEXTS):
    assert stored[seq] == raw, f"the stored text drifted for seq {seq}: {stored[seq]!r}"

# the normalizer itself: idempotent, empty-safe, tatweel/harakat gone, ة preserved
assert normalize_arabic("مُحَمَّد") == "محمد"
assert normalize_arabic("أحمد إحمد آدم") == "احمد احمد ادم"
assert normalize_arabic("على") == "علي"
assert normalize_arabic("الـتـمـثـيـل") == "التمثيل"
assert normalize_arabic("مهمة") == "مهمة"
assert normalize_arabic("") == "" and normalize_arabic(None) == ""
assert normalize_arabic(normalize_arabic("مُحَمَّد")) == normalize_arabic("مُحَمَّد")
print("PASS fts5_arabic_normalization")
