# tests/test_F27_keep_selection.py
# CORE_FEATURE: F27
# CORE_RUNTIME: system
# CORE_TIMEOUT: 120
# CORE_TITLE: "Keep this selection and continue" starts at once - zero prompts, saved host/port/model reused
"""v2 (point 2): with keep=True the preflight asks NOTHING (no model menu, no download
question, no host/port/IP question, no retry question) and reuses the saved values;
with nothing saved it falls back to 127.0.0.1:8000. The default (keep=False) interactive
flow is unchanged (covered by the F10/F11 tests)."""
import builtins
import importlib.util
import io
import os
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/keep.db"
for _k in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL"):
    os.environ.pop(_k, None)

spec = importlib.util.spec_from_file_location("docqa_launcher_keep", ROOT / "Launcher.py")
launcher = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = launcher
spec.loader.exec_module(launcher)
launcher.init_paths()

SAVED_BASE = launcher.BASE_DIR
SAVED_ENVFILE = launcher.envfile_save_key
prompts: list[str] = []


def _no_input(prompt=""):
    prompts.append(str(prompt))
    raise AssertionError(f"the Launcher asked a question after Keep: {prompt!r}")


def run_keep(env: dict) -> str:
    scratch = Path(tempfile.mkdtemp())
    launcher.BASE_DIR = scratch
    launcher.envfile_save_key = lambda *a, **k: None      # never touch the owner's .env
    (scratch / "selection.json").write_text('{"model": "lfm3:1.7b"}', encoding="utf-8")
    for k in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL"):
        os.environ.pop(k, None)
    os.environ.update(env)
    saved_input, buffer = builtins.input, io.StringIO()
    builtins.input = _no_input
    try:
        with redirect_stdout(buffer):
            launcher.docqa_preflight(False, keep=True)
        snapshot = {k: os.environ.get(k) for k in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL")}
    finally:
        builtins.input = saved_input
        launcher.BASE_DIR = SAVED_BASE
        launcher.envfile_save_key = SAVED_ENVFILE
        for k in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL"):
            os.environ.pop(k, None)
    return snapshot, launcher.strip(buffer.getvalue())


def main() -> None:
    os.environ["OLLAMA_HOST"] = "127.0.0.1:1"      # unreachable on purpose: still no retry question
    snap, out = run_keep({})
    assert not prompts, prompts
    assert snap["DOCQA_HOST"] == "127.0.0.1" and snap["DOCQA_PORT"] == "8000", snap
    assert snap["DOCQA_MODEL"] == "lfm3:1.7b", snap
    print("PASS keep_defaults_zero_prompts")

    snap, out = run_keep({"DOCQA_HOST": "127.0.0.1", "DOCQA_PORT": "9123"})
    assert not prompts, prompts
    assert snap["DOCQA_PORT"] == "9123", snap
    for banned in ("Host to bind", "Port to bind", "Download", "Model ["):
        assert banned not in out, f"{banned!r} leaked into the keep flow: {out}"
    print("PASS keep_reuses_saved_port_no_questions")
    print("PASS keep selection (zero prompts / saved values reused / defaults as fallback)")


if __name__ == "__main__":
    main()
