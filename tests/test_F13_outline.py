# tests/test_F13_outline.py
# CORE_FEATURE: F13
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 180
# CORE_TITLE: outline builder runs on a KNOWN input with the MockClient
"""outline_built_from_pdf/docx engine path + outline_stored_in_app_state: chunks go in,
a valid outline JSON comes out, ids are sanitized, and it is stored under
doc_structure:<doc_id> (R7.Q10) - the LLM is the contract-satisfying MockClient."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/outline.db"

from database.init_db import initialize  # noqa: E402

initialize()

from services.ai import outline_service  # noqa: E402
from services.ai.clients import MockClient  # noqa: E402
from services.chunking_service import chunk_text  # noqa: E402

OUTLINE_JSON = json.dumps({
    "sections": [
        {"id": "sec_1", "title": "Photosynthesis", "summary": "Light to energy", "chunk_range": [0, 1]},
        {"id": "sec 2!", "title": "Genetics", "summary": "DNA carries instructions", "chunk_range": [2, 2]},
    ]
})
llm = MockClient(scripted=OUTLINE_JSON)

TEXT = ("# Photosynthesis\n\nPlants convert light into chemical energy.\n\n"
        "# Genetics\n\nDNA encodes hereditary information.")
chunks = chunk_text(TEXT)
assert chunks, "fixture produced no chunks"

outline = outline_service.build_outline("doc_outline1", chunks, llm)
assert outline is not None and "sections" in outline, f"engine returned garbage: {outline}"
assert len(outline["sections"]) == 2, "the known outline has exactly two sections"
ids = [s["id"] for s in outline["sections"]]
assert ids[0] == "sec_1", f"known id must pass through: {ids}"
assert ids[1] == "sec_2", f"unsafe id 'sec 2!' must be sanitized, got {ids}"
assert all(s.get("title") and s.get("summary") is not None for s in outline["sections"]), \
    "every section needs a title and a summary"

stored = outline_service.load_outline("doc_outline1")
assert stored is not None and stored == outline, "the outline must be stored in app_state"

# a broken LLM answer must raise a clear validation error, never store garbage
bad_llm = MockClient(scripted="not json at all")
try:
    outline_service.build_outline("doc_outline2", chunks, bad_llm)
    raise AssertionError("a non-JSON outline was accepted")
except Exception as exc:
    from core.errors import ValidationError
    assert isinstance(exc, ValidationError), f"expected ValidationError, got {type(exc).__name__}"
assert outline_service.load_outline("doc_outline2") is None, "garbage must never be stored"

print("PASS outline_built_from_pdf/docx + outline_stored_in_app_state")
