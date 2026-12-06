# tests/test_F09_selection_write.py
# CORE_FEATURE: F09
# CORE_RUNTIME: system
# CORE_TIMEOUT: 120
# CORE_TITLE: selection.json is written atomically, model-only (B4), --auto keeps the saved model (D1), the port prompt survives digit edges
"""C27 SST proof of the selection-write contract against the real Launcher on a SCRATCH
root (BASE_DIR + .env sandboxed, restored in finally - the project's selection.json and
.env are never touched): preflight writes ATOMICALLY (temp in the same folder +
os.replace, the models_service.apply_model pattern; PROBE-proven plain write_text on
the old code), the file shape stays {"model": ...} ONLY, a failing os.replace leaves
the previous content intact and no .tmp torn file, --auto KEEPS a saved valid lfm3 tag
instead of resetting it (D1, PROBE-proven reset on the old code) and falls back to the
default when the file is missing or the tag is not lfm3-shaped, and the interactive
port prompt answers the same digit battery as the menus (B1: superscript rejected with
the message, Arabic-Indic digits accepted) without ever raising."""
import importlib.util
import io
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/selection_write.db"

spec = importlib.util.spec_from_file_location("docqa_launcher_selection_write", ROOT / "Launcher.py")
launcher = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = launcher
# C29: the owner's saved bind answers / model are USER state, never test input.
# Popped BEFORE exec_module because _REAL_ENV = set(os.environ) is computed at
# import time - a leaked DOCQA_* would count as explicit and skip the questions.
for _leaked in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL"):
    os.environ.pop(_leaked, None)
spec.loader.exec_module(launcher)

SAVED_BASE = launcher.BASE_DIR
SAVED_HOST = os.environ.get("OLLAMA_HOST")
SAVED_ENV_KEYS = {key: os.environ.get(key) for key in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL")}


class Sandbox:
    """A scratch project root: selection.json + .env land here and NOWHERE else."""

    def __init__(self):
        self.path = Path(tempfile.mkdtemp())

    def __enter__(self):
        launcher.BASE_DIR = self.path
        launcher.init_paths()
        return self

    def __exit__(self, *exc):
        launcher.BASE_DIR = SAVED_BASE
        launcher.init_paths()
        if SAVED_HOST is None:
            os.environ.pop("OLLAMA_HOST", None)
        else:
            os.environ["OLLAMA_HOST"] = SAVED_HOST
        for key, value in SAVED_ENV_KEYS.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        return False

    @property
    def selection(self) -> Path:
        return self.path / "selection.json"

    def read_selection(self):
        return json.loads(self.selection.read_text(encoding="utf-8"))

    def preflight_auto(self) -> str:
        os.environ["OLLAMA_HOST"] = "127.0.0.1:1"   # closed port: no daemon in tests
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            launcher.docqa_preflight(True)
        return launcher.strip(buffer.getvalue())


def no_torn_files(sandbox: Sandbox) -> list:
    return list(sandbox.path.glob("*.tmp"))


try:
    # 1) selection_write_atomic_model_only (B4): the atomic write, the {"model": ...}-only
    #    shape, no .tmp leftovers - and D1 keeps the saved tag.
    with Sandbox() as box:
        box.selection.write_text(json.dumps({"model": "lfm3:3b"}) + "\n", encoding="utf-8")
        out = box.preflight_auto()
        assert box.read_selection() == {"model": "lfm3:3b"}, \
            f"preflight(auto) must keep the saved tag (D1), got {box.read_selection()}"
        assert not no_torn_files(box), f"a .tmp file survived the atomic write: {no_torn_files(box)}"
        assert f"DOCQA_MODEL=lfm3:3b" in (box.path / ".env").read_text(encoding="utf-8"), \
            "the saved tag must reach the .env the same way (B4's second half)"
    print("PASS selection_write_atomic_model_only")

    # 2) a failing os.replace leaves the PREVIOUS content intact and no torn temp file
    with Sandbox() as box:
        box.selection.write_text(json.dumps({"model": "lfm3:3b"}) + "\n", encoding="utf-8")
        saved_replace = os.replace

        def broken_replace(src, dst):   # noqa: ANN001 - the simulated failure
            # C28: the .env writes are atomic too now - the simulation must target the
            # selection.json replace ONLY, or the flow would die on the .env step first
            if str(dst).endswith("selection.json"):
                raise OSError("simulated replace failure")
            return saved_replace(src, dst)

        os.environ["OLLAMA_HOST"] = "127.0.0.1:1"
        os.replace = broken_replace
        try:
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                launcher.docqa_preflight(True)
            out = launcher.strip(buffer.getvalue())
        finally:
            os.replace = saved_replace
        assert box.read_selection() == {"model": "lfm3:3b"}, \
            f"a failed replace must not damage the previous file, got {box.read_selection()}"
        assert not no_torn_files(box), f"a torn temp file survived the failure: {no_torn_files(box)}"
        assert "Could not write selection.json" in out, "the failure was silently swallowed"
    print("PASS selection_write_survives_replace_failure")

    # 3) auto_keeps_saved_model (D1): valid saved -> kept; missing/invalid -> the default.
    with Sandbox() as box:
        box.selection.unlink(missing_ok=True)
        box.preflight_auto()
        assert box.read_selection() == {"model": launcher.DOCQA_DEFAULT_MODEL}, \
            f"no saved file -> the default must be written, got {box.read_selection()}"
    with Sandbox() as box:
        box.selection.write_text(json.dumps({"model": "qwen:7b"}) + "\n", encoding="utf-8")
        box.preflight_auto()
        assert box.read_selection() == {"model": launcher.DOCQA_DEFAULT_MODEL}, \
            f"a non-lfm3 saved tag must fall back to the default, got {box.read_selection()}"
    with Sandbox() as box:
        box.selection.write_text(json.dumps({"model": "lfm3"}) + "\n", encoding="utf-8")
        box.preflight_auto()
        assert box.read_selection() == {"model": "lfm3"}, \
            f"a valid bare 'lfm3' tag must be kept, got {box.read_selection()}"
    with Sandbox() as box:
        box.selection.write_text("not json at all", encoding="utf-8")
        box.preflight_auto()
        assert box.read_selection() == {"model": launcher.DOCQA_DEFAULT_MODEL}, \
            f"a corrupt selection.json must fall back to the default, got {box.read_selection()}"
    print("PASS auto_keeps_saved_model")

    # 4) port_prompt_digit_edge (B1): the interactive flow rejects the superscript digit
    #    with the SAME message and accepts the Arabic-Indic "3" as port 3 - no exception.
    #    C28: with an unreachable daemon the download question is GONE (C4), so the
    #    answer sequence is retry-n / menu / host / bad-port / good-port, and the host
    #    literal is asserted too (the C1 fix answers the retry honestly).
    with Sandbox() as box:
        os.environ["OLLAMA_HOST"] = "127.0.0.1:1"
        launcher._auto = lambda: False   # drive the INTERACTIVE branch deterministically
        answers = iter(["n", "", "", "\u00b2", "\u0663"])
        import builtins
        saved_input = builtins.input
        builtins.input = lambda prompt="": next(answers)
        try:
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                launcher.docqa_preflight(False)
            out = launcher.strip(buffer.getvalue())
        finally:
            builtins.input = saved_input
            launcher.init_paths()
        assert os.environ.get("DOCQA_PORT") == "3", \
            f"the Arabic-Indic 3 must become port 3, got {os.environ.get('DOCQA_PORT')!r}"
        assert os.environ.get("DOCQA_HOST") == "127.0.0.1", \
            f"the host literal must survive the unreachable-daemon flow, got {os.environ.get('DOCQA_HOST')!r}"
        assert "The port must be a number between 1 and 65535." in out, \
            f"the superscript digit must be rejected with the message: {out!r}"
    print("PASS port_prompt_digit_edge")
finally:
    launcher.BASE_DIR = SAVED_BASE
    launcher.init_paths()

print("PASS selection write (atomic / model-only / D1 kept / port digit edges)")
