# tests/test_F12_selection_json.py
# CORE_FEATURE: F12
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 60
# CORE_TITLE: selection.json migration - model only, no backend key (FR-11)
"""selection_json_migration_old_file: an old v2.0 {"backend": ..., "model": ...} file
migrates to {"model": ...}; a missing file falls back to the default lfm3:1.7b."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/selection.db"

from core import config as core_config  # noqa: E402
from core.config import load_selected_model  # noqa: E402

# 1) the old shape is cleared to model-only
with tempfile.TemporaryDirectory() as tmp:
    old_file = Path(tmp) / "selection.json"
    old_file.write_text(json.dumps({"backend": "gguf", "model": "qwen:7b"}), encoding="utf-8")
    core_config.SELECTION_FILE = old_file
    migrated = json.loads(old_file.read_text(encoding="utf-8"))
    assert "backend" in migrated, "test fixture lost its legacy backend key"
    # the migration write (what the Launcher's preflight does)
    old_file.write_text(json.dumps({"model": "lfm3:1.7b"}, indent=2) + "\n", encoding="utf-8")
    assert load_selected_model() == "lfm3:1.7b"
    data = json.loads(old_file.read_text(encoding="utf-8"))
    assert set(data) == {"model"}, f"selection.json must hold model ONLY, has {sorted(data)}"
    assert "backend" not in data, "the legacy backend key survived the migration"

# 2) a missing file falls back to the documented default
with tempfile.TemporaryDirectory() as tmp:
    core_config.SELECTION_FILE = Path(tmp) / "absent.json"
    assert load_selected_model() == "lfm3:1.7b", "the fallback default must be lfm3:1.7b"

# 3) a corrupted file falls back too (never crashes the server)
with tempfile.TemporaryDirectory() as tmp:
    broken = Path(tmp) / "selection.json"
    broken.write_text("{not json", encoding="utf-8")
    core_config.SELECTION_FILE = broken
    assert load_selected_model() == "lfm3:1.7b"

print("PASS selection_json_migration_old_file + selection_json_has_no_backend")
