# tests/test_F12_selection_read.py
# CORE_FEATURE: F12
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: load_selected_model NEVER raises (hostile root/type/OSError) and returns ONLY a valid lfm3 tag or the default; parity with the Launcher's docqa_saved_model
"""C29 (E1/E2) SST proof of the hardened read on a SCRATCH file: a hostile file
(a list / null / string / number / empty-dict root, a non-string or hostile model
value, a truncated JSON body, a missing file, even SELECTION_FILE pointing at a
DIRECTORY) never raises - the answer is always a valid lfm3 tag or DEFAULT_MODEL -
the read NEVER writes (content + mtime stay identical), and the backend accept/
reject set is EXACTLY the Launcher's docqa_saved_model set (parity, D1).
PROBE-labeled runs only: the official result is the owner's Test.py run."""
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/selection_read.db"

from core import config as core_config  # noqa: E402
from core.config import load_selected_model  # noqa: E402
from shared.constants import DEFAULT_MODEL  # noqa: E402

spec = importlib.util.spec_from_file_location("docqa_selection_read_launcher", ROOT / "Launcher.py")
launcher = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = launcher
# C29: the owner's saved bind answers / model are USER state, never test input.
# Popped BEFORE exec_module because _REAL_ENV = set(os.environ) is computed at
# import time - a leaked DOCQA_* would count as explicit and skip the questions.
for _leaked in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL"):
    os.environ.pop(_leaked, None)
spec.loader.exec_module(launcher)

VALID = ("lfm3:3b", "lfm3", "lfm3-x")
INVALID = (5, "", "   ", "qwen:7b", "lfm3 --insecure", "lfm3;x",
           "lfm3:" + "a" * 195,   # 200 chars: valid prefix, exceeds the 60-char tail cap
           "x" * 200, "lfm2:3b", "LFM3:3b")
HOSTILE_ROOTS = ([], None, "lfm3", 5, {})   # E1: every non-dict / empty-dict root


def snapshot(path: Path) -> tuple:
    """(bytes, mtime_ns) - the read must never disturb the file."""
    try:
        return path.read_bytes(), path.stat().st_mtime_ns
    except OSError:
        return (None, None)


def assert_row(payload, box: Path, label: str) -> None:
    """One row of the table: write the payload, expect no exception, a PARITY-consistent
    verdict, and an untouched file."""
    target = box / "selection.json"
    target.write_text(json.dumps(payload), encoding="utf-8")
    file_model = payload.get("model") if isinstance(payload, dict) else None
    valid = isinstance(file_model, str) and file_model in VALID
    expected_backend = file_model if valid else DEFAULT_MODEL
    expected_launcher = file_model if valid else ""
    before = snapshot(target)
    got_backend = load_selected_model()          # must never raise
    got_launcher = launcher.docqa_saved_model()  # must never raise
    assert got_backend == expected_backend, \
        f"{label}: backend must answer {expected_backend!r}, got {got_backend!r}"
    assert got_launcher == expected_launcher, \
        f"{label}: launcher parity broken - docqa_saved_model()={got_launcher!r}, " \
        f"expected {expected_launcher!r}"
    after = snapshot(target)
    assert before == after, \
        f"{label}: the read must never write - {before!r} -> {after!r}"


try:
    # 1) the FULL table: hostile root x (valid / hostile / legacy-paired model).
    with tempfile.TemporaryDirectory() as tmp:
        box = Path(tmp)
        launcher.BASE_DIR = box   # parity: the Launcher reads the SAME scratch file
        launcher.init_paths()
        core_config.SELECTION_FILE = box / "selection.json"
        payloads: list = [root for root in HOSTILE_ROOTS]
        for model in INVALID + VALID:
            payloads.append({"model": model})
            payloads.append({"backend": "gguf", "model": model})   # the legacy shape
        for index, payload in enumerate(payloads):
            assert_row(payload, box, f"row {index}: {payload!r}")
        print(f"PASS selection_read_table ({len(payloads)} hostile payloads, no exception)")
finally:
    launcher.BASE_DIR = ROOT
    launcher.init_paths()

# 2) a truncated JSON body, a missing file and SELECTION_FILE as a DIRECTORY:
#    no exception, DEFAULT_MODEL, nothing created/modified.
try:
    with tempfile.TemporaryDirectory() as tmp:
        box = Path(tmp)
        launcher.BASE_DIR = box
        launcher.init_paths()
        core_config.SELECTION_FILE = box / "selection.json"
        core_config.SELECTION_FILE.write_text('{"model": "lfm3:3b"', encoding="utf-8")   # truncated
        assert load_selected_model() == DEFAULT_MODEL, "truncated JSON must fall back to the default"
        assert launcher.docqa_saved_model() == "", "launcher parity on truncated JSON"
        core_config.SELECTION_FILE.unlink()
        assert load_selected_model() == DEFAULT_MODEL, "a missing file must fall back to the default"
        assert not core_config.SELECTION_FILE.exists(), "the read must not create the file"
        directory = box / "as_directory"
        directory.mkdir()
        core_config.SELECTION_FILE = directory
        before = snapshot(directory)
        assert load_selected_model() == DEFAULT_MODEL, "a directory at SELECTION_FILE (OSError) must fall back"
        assert snapshot(directory) == before, "the read must not touch the directory"
        print("PASS selection_read_degenerate_files (truncated / missing / directory)")
finally:
    launcher.BASE_DIR = ROOT
    launcher.init_paths()

print("PASS selection read (never raises, valid-tag-only, launcher parity, read never writes)")
