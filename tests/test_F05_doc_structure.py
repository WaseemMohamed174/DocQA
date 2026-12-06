# tests/test_F05_doc_structure.py
# CORE_FEATURE: F05
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: the outline is stored in app_state under doc_structure:<doc_id>
"""doc_structure_stored_in_app_state: store_outline + load_outline roundtrip on a
scratch database; a missing outline returns None (never raises)."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/doc_structure.db"

from database.init_db import initialize  # noqa: E402

initialize()

from services.ai import outline_service  # noqa: E402

OUTLINE = {
    "sections": [
        {"id": "sec_1", "title": "Introduction", "summary": "What DocQA does", "chunk_range": [0, 1]},
        {"id": "sec_2", "title": "Pipeline", "summary": "extract -> outline -> generate", "chunk_range": [2, 3]},
    ]
}

outline_service.store_outline("doc_struct1", OUTLINE)
loaded = outline_service.load_outline("doc_struct1")
assert loaded is not None, "stored outline could not be loaded"
assert loaded["sections"][1]["id"] == "sec_2", f"outline content drifted: {loaded}"

assert outline_service.load_outline("doc_never_ingested") is None, \
    "a missing outline must return None, not raise"
print("PASS doc_structure_stored_in_app_state")
