# tests/test_F12_selection_migrate.py
# CORE_FEATURE: F12
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: migrate_selection_file - atomic, model-only, never damages, never creates, temp always cleaned
"""C29 (E3/D1) SST proof of the REAL backend migration on a SCRATCH file: the legacy
{"backend": ...,"model": <valid>} collapses to {"model": <valid>} ONLY, an invalid /
hostile model or corrupt JSON or non-dict root collapses to {"model": DEFAULT}, an
intact canonical file is NEVER rewritten (bytes + mtime stable), a missing file is
NEVER created, a failing os.replace leaves the previous bytes intact and NO .tmp
leftover, and every written file has the EXACT _write_selection shape
json.dumps({"model": m}, indent=2) + newline. PROBE-labeled runs only: the official
result is the owner's Test.py run."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/selection_migrate.db"

from core import config as core_config  # noqa: E402
from shared.constants import DEFAULT_MODEL  # noqa: E402

CANONICAL = 'json.dumps({"model": m}, indent=2) + "\\n"'


def canonical(model: str) -> bytes:
    """The EXACT _write_selection shape - migrate must produce byte-identical files."""
    return (json.dumps({"model": model}, indent=2) + "\n").encode("utf-8")


def box_file(box: Path, content: str | bytes | None) -> Path:
    core_config.SELECTION_FILE = box / "selection.json"
    if content is not None:
        mode = "wb" if isinstance(content, bytes) else "w"
        with open(core_config.SELECTION_FILE, mode, encoding=None if isinstance(content, bytes) else "utf-8") as handle:
            handle.write(content)
    return core_config.SELECTION_FILE


def assert_no_torn(box: Path) -> None:
    leftovers = list(box.glob("*.tmp"))
    assert not leftovers, f"a torn temp file survived: {leftovers}"


# 1) the legacy VALID shape migrates keeping the tag, and the result is canonical.
with tempfile.TemporaryDirectory() as tmp:
    box = Path(tmp)
    target = box_file(box, json.dumps({"backend": "gguf", "model": "lfm3:3b"}))
    assert core_config.migrate_selection_file() == "lfm3:3b"
    assert target.read_bytes() == canonical("lfm3:3b"), \
        f"migrated file is not canonical: {target.read_bytes()!r}"
    assert set(json.loads(target.read_text(encoding="utf-8"))) == {"model"}, \
        "the migrated file must hold model ONLY (no backend key)"
    assert_no_torn(box)
    print("PASS selection_migrate_legacy_valid_keeps_tag")

# 2) hostile/invalid shapes collapse to DEFAULT (qwen, list root, corrupt JSON).
with tempfile.TemporaryDirectory() as tmp:
    box = Path(tmp)
    target = box_file(box, json.dumps({"backend": "gguf", "model": "qwen:7b"}))
    assert core_config.migrate_selection_file() == DEFAULT_MODEL
    assert target.read_bytes() == canonical(DEFAULT_MODEL)
    target = box_file(box, json.dumps(["not", "a", "dict"]))
    assert core_config.migrate_selection_file() == DEFAULT_MODEL
    assert target.read_bytes() == canonical(DEFAULT_MODEL)
    target = box_file(box, '{"model": "lfm3:3b"')   # truncated
    assert core_config.migrate_selection_file() == DEFAULT_MODEL
    assert target.read_bytes() == canonical(DEFAULT_MODEL)
    assert_no_torn(box)
    print("PASS selection_migrate_hostile_shapes_collapse_to_default")

# 3) an INTACT canonical file is never rewritten (bytes + mtime stable).
with tempfile.TemporaryDirectory() as tmp:
    box = Path(tmp)
    target = box_file(box, canonical("lfm3:3b"))
    before = (target.read_bytes(), target.stat().st_mtime_ns)
    assert core_config.migrate_selection_file() == "lfm3:3b"
    after = (target.read_bytes(), target.stat().st_mtime_ns)
    assert before == after, f"an intact file must NEVER be rewritten: {before!r} -> {after!r}"
    assert_no_torn(box)
    print("PASS selection_migrate_intact_file_untouched")

# 4) a MISSING file is never created.
with tempfile.TemporaryDirectory() as tmp:
    box = Path(tmp)
    target = box_file(box, None)
    assert core_config.migrate_selection_file() == ""
    assert not target.exists(), "migrate must not create a missing file"
    assert_no_torn(box)
    print("PASS selection_migrate_missing_file_not_created")

# 5) a failing os.replace: the previous bytes survive and NO .tmp is left behind.
with tempfile.TemporaryDirectory() as tmp:
    box = Path(tmp)
    target = box_file(box, json.dumps({"backend": "gguf", "model": "lfm3:3b"}))
    damaged = target.read_bytes()
    saved_replace = os.replace

    def broken_replace(src, dst):   # noqa: ANN001 - the simulated failure
        if str(dst).endswith("selection.json"):
            raise OSError("simulated replace failure")
        return saved_replace(src, dst)

    os.replace = broken_replace
    try:
        core_config.migrate_selection_file()
        raised = False
    except OSError:
        raised = True
    finally:
        os.replace = saved_replace
    assert raised, "a simulated replace failure must surface as OSError (startup catches it)"
    assert target.read_bytes() == damaged, "a failed migrate must not damage the previous bytes"
    assert_no_torn(box)
    print("PASS selection_migrate_replace_failure_leaves_no_torn_state")

print(f"PASS selection migrate (atomic model-only, canonical={CANONICAL}, never creates, no torn state)")
