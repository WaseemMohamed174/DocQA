# tests/test_F17_bank_filters.py
# CORE_FEATURE: F17
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 180
# CORE_TITLE: bank search is LITERAL (escaped LIKE), bounded (limit/offset + real COUNT), qtype validated, combined filters and id-DESC order intact
"""C31 (D5) SST proof on a scratch database - no server. PROBE-proven gaps on the
OLD code: search "%" / "_" matched EVERY row and "100%" matched "100x" (the LIKE
pattern was built with f"%{search}%" and no ESCAPE clause - parameterized, so SQL
injection was never the issue, MEANING was); 1200 rows all came back with
total = len(rows) (no LIMIT, the UI painted them all); a nonsense qtype returned []
silently and a 900-char search was accepted without a cap. The C31 fix escapes
\\, %, _ (ESCAPE '\\'), bounds the listing (default 500, clamp 1..1000) with a REAL
COUNT total, validates qtype against QUESTION_TYPES (the 400 envelope names the
valid types) and truncates the search at FTS_QUERY_MAX_CHARS like F05.
PROBE-labeled runs only: the official result is the owner's Test.py run."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f17_bank.db"

from database.init_db import initialize  # noqa: E402

initialize()

from core.errors import ValidationError  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402
from database.queries import questions as questions_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from shared.constants import FTS_QUERY_MAX_CHARS  # noqa: E402

DOC = documents_queries.documents_insert("f17.txt", ".txt", 3, "sha-f17",
                                         "/tmp/f17.txt", "en")
RUN = runs_queries.runs_insert(DOC, "lfm3:mock", ["sec_1"], ["mcq"], 1, "en", 1)

# exact, wildcard-looking and backslash texts (one row each)
texts = ["what is 100% of 5?", "percent sign % alone", "underscore _ alone",
         "backslash \\ alone", "plain question about biology", "100x is not a percent"]
for text in texts:
    questions_queries.questions_insert(RUN, "sec_1", "T", "mcq", text, None, "ans", None, None)
# 1200 more rows on a second document/run (the bounded-listing fixture)
DOC2 = documents_queries.documents_insert("f17b.txt", ".txt", 3, "sha-f17b",
                                          "/tmp/f17b.txt", "en")
RUN2 = runs_queries.runs_insert(DOC2, "lfm3:mock", ["sec_1"], ["mcq"], 1, "en", 1200)
for i in range(1200):
    questions_queries.questions_insert(RUN2, "sec_1", "T", "mcq", f"bulk q {i}",
                                       None, "a", None, None)
TOTAL = 1206   # 6 literal + 1200 bulk

# 1) D5-أ: the search is LITERAL - "%" and "_" never behave as wildcards again
hits = questions_queries.questions_list_filtered(search="%")
assert sorted(q["question"] for q in hits["items"]) == \
    ["percent sign % alone", "what is 100% of 5?"], \
    f"D5-أ: '%' must match only rows containing a literal %, got {len(hits['items'])} rows"
hits = questions_queries.questions_list_filtered(search="_")
assert [q["question"] for q in hits["items"]] == ["underscore _ alone"], \
    f"D5-أ: '_' must match only the literal underscore row, got {[q['question'] for q in hits['items']]}"
hits = questions_queries.questions_list_filtered(search="100%")
assert [q["question"] for q in hits["items"]] == ["what is 100% of 5?"], \
    "D5-أ: '100%' must match '100%' only - never '100x'"
hits = questions_queries.questions_list_filtered(search="\\")
assert [q["question"] for q in hits["items"]] == ["backslash \\ alone"], \
    "D5-أ: a lone backslash stays a literal search character"
print("PASS bank_search_is_literal")

# 2) D5-ب: the listing is bounded - default 500, real COUNT total, offset, clamps
listing = questions_queries.questions_list_filtered()
assert len(listing["items"]) == 500, \
    f"D5-ب: the default limit is 500 items, got {len(listing['items'])}"
assert listing["total"] == TOTAL, \
    f"D5-ب: total must be the REAL count ({TOTAL}), got {listing['total']}"
listing = questions_queries.questions_list_filtered(limit=700, offset=500)
assert len(listing["items"]) == 700 and listing["total"] == TOTAL, \
    f"D5-ب: offset pages through the table (rows 501..1200), got {len(listing['items'])}"
listing = questions_queries.questions_list_filtered(limit=500, offset=1000)
assert len(listing["items"]) == TOTAL - 1000, \
    f"D5-ب: the last page carries the remaining rows only, got {len(listing['items'])}"
first_ids = [q["id"] for q in questions_queries.questions_list_filtered(limit=10)["items"]]
second_ids = [q["id"] for q in
              questions_queries.questions_list_filtered(limit=10, offset=10)["items"]]
assert not set(first_ids) & set(second_ids), "D5-ب: offset must not overlap page one"
listing = questions_queries.questions_list_filtered(limit=5000)
assert len(listing["items"]) <= 1000, \
    f"D5-ب: the limit clamps at 1000, got {len(listing['items'])}"
listing = questions_queries.questions_list_filtered(limit=0)
assert len(listing["items"]) == 1, \
    f"D5-ب: a zero/negative limit clamps at 1, got {len(listing['items'])}"
assert [q["id"] for q in listing["items"]] == first_ids[:1], \
    "D5-ب: the newest id first (ORDER BY q.id DESC) is preserved"
assert first_ids == sorted(first_ids, reverse=True), "D5-ب: id-DESC order preserved"
print("PASS bank_listing_bounded")

# 3) D5-ج: an unknown qtype is a clean ValidationError naming the valid types
try:
    questions_queries.questions_list_filtered(qtype="poem")
    raise AssertionError("D5-ج: a nonsense qtype must be rejected, not silently empty")
except ValidationError as error:
    for qtype in questions_queries.QUESTION_TYPES:
        assert qtype in str(error), \
            f"D5-ج: the error must name the valid types, got {error!r}"
print("PASS bank_qtype_validated")

# 4) D5-ج: the search truncates at FTS_QUERY_MAX_CHARS (F05 contract) - never an error
hit = questions_queries.questions_insert(RUN, "sec_1", "T", "mcq", "x" * 600, None,
                                         "a", None, None)
listing = questions_queries.questions_list_filtered(search="x" * (FTS_QUERY_MAX_CHARS + 100))
assert hit in [q["id"] for q in listing["items"]], \
    "D5-ج: a longer search is truncated to the cap and still matches its prefix"
print("PASS bank_search_truncated_at_fts_cap")

# 5) the combined filters (type + search + document) keep working, and a qtype the
#    backend KNOWS still filters normally
listing = questions_queries.questions_list_filtered(qtype="mcq", search="biology",
                                                    document_id=DOC)
assert [q["question"] for q in listing["items"]] == ["plain question about biology"], \
    f"D5: combined filters still work, got {[q['question'] for q in listing['items']]}"
listing = questions_queries.questions_list_filtered(qtype="mcq", document_id=DOC2)
assert len(listing["items"]) == 500 and listing["total"] == 1200, \
    f"D5: the document filter still scopes the count, got {listing['total']}"
print("PASS bank_filters_combined_still_work")

print("PASS F17 bank filters (literal/bounded/validated/combined)")
