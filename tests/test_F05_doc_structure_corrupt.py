# tests/test_F05_doc_structure_corrupt.py
# CORE_FEATURE: F05
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: a corrupt or non-object stored outline is tolerated, never a 500
"""doc_structure_corrupt_json_tolerated (C24 2f): store_outline writes the outline
with ensure_ascii=False (the Arabic stays readable in the app_state row) and
load_outline returns None - cleanly, without raising - for a missing key, a broken
JSON value and a JSON value that is not an OBJECT (generation reads sections from
the outline, so a list/string is corrupt too). The API layer answers the None with
its clean 404 (no stored outline) - never a 500."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/doc_corrupt.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries.app_state import app_state_get, app_state_set  # noqa: E402
from services.ai import outline_service  # noqa: E402

OUTLINE = {
    "title": "عرض التقوية",
    "sections": [
        {"id": "sec_1", "title": "المقدمة", "summary": "ما يفعله البرنامج", "chunk_range": [0, 1]},
        {"id": "sec_2", "title": "الخطوات", "summary": "استخراج ثم مخطط ثم توليد", "chunk_range": [2, 3]},
    ],
}

outline_service.store_outline("doc_corrupt1", OUTLINE)
loaded = outline_service.load_outline("doc_corrupt1")
assert loaded == OUTLINE, f"the outline roundtrip drifted: {loaded}"

# ensure_ascii=False is verified at the STORAGE level: the raw row carries the Arabic
raw = app_state_get("doc_structure:doc_corrupt1")["value"]
assert "المقدمة" in raw and "عرض التقوية" in raw, \
    "the stored JSON escaped the Arabic (ensure_ascii=True slipped back in)"

# corrupt values read as None - no exception, no 500 from any endpoint on top
for broken in (
    "{not json at all",
    '{"sections": [unclosed',
    "[1, 2, 3]",           # valid JSON, not an object
    '"just a string"',     # valid JSON, not an object
    "42",
    "null",
):
    app_state_set("doc_structure:doc_corrupt2", broken)
    assert outline_service.load_outline("doc_corrupt2") is None, \
        f"a corrupt stored outline must read as None, not raise: {broken!r}"

assert outline_service.load_outline("doc_never_ingested") is None, \
    "a missing outline must return None (the pre-C24 contract)"
print("PASS doc_structure_corrupt_json_tolerated")
