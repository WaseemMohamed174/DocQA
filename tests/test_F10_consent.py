# tests/test_F10_consent.py
# CORE_FEATURE: F10
# CORE_RUNTIME: system
# CORE_TIMEOUT: 180
# CORE_TITLE: the consent gate is strict "y"/"yes" only, names the tag + daemon, [y/N] once, --auto never pulls, hostile tags never pulled
"""C28 SST proof of the consent contract (FR-08 / R2.Q1) against the real Launcher on a
SCRATCH root (BASE_DIR + .env sandboxed, restored in finally - the project's selection.json
and .env are never touched) with a fake daemon (http.server on 127.0.0.1:0) that lists a
NON-lfm3 tag so the download question actually fires:
- strict yes: ONLY "y", "YES", " yes " pull; "", "n", "no", "yolo", "yikes", "ya", "y n",
  "yes please", "maybe" and EOF NEVER pull (C2: the old startswith("y") accepted them);
- exactly ONE pull per consent, as an argv LIST ["ollama", "pull", <model>] (no shell);
- the question names the model tag AND the OLLAMA_HOST address and shows [y/N] exactly
  once (C3: the old text doubled the hint);
- --auto never pulls even when stdin would answer "y" (the auto branch warns instead);
- a hostile selection.json tag ("lfm3 --insecure", "lfm3;x") is never pulled and falls
  back to the default (PROBE-proven on the old code: the loose gate pulled "yolo"/"yes
  please"/"ya" and the text carried [y/N] twice).
PROBE-labeled runs only: the official result is the owner's Test.py run."""
import builtins
import http.server
import importlib.util
import io
import json
import os
import sys
import tempfile
import threading
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/consent_gate.db"

spec = importlib.util.spec_from_file_location("docqa_launcher_consent", ROOT / "Launcher.py")
launcher = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = launcher
# C29: the owner's saved bind answers / model are USER state, never test input.
# Popped BEFORE exec_module because _REAL_ENV = set(os.environ) is computed at
# import time - a leaked DOCQA_* would count as explicit and skip the questions.
for _leaked in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL"):
    os.environ.pop(_leaked, None)
spec.loader.exec_module(launcher)
launcher.init_paths()

SAVED_BASE = launcher.BASE_DIR
SAVED_HOST = os.environ.get("OLLAMA_HOST")
SAVED_ENV_KEYS = {key: os.environ.get(key) for key in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL")}
MODEL = launcher.DOCQA_DEFAULT_MODEL


class NoLfm3Tags(http.server.BaseHTTPRequestHandler):
    """A daemon that is UP but does NOT have the model - the question must fire."""

    def do_GET(self):  # noqa: N802 - http.server's name
        body = json.dumps({"models": [{"name": "other-engine:9b"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence the stderr noise
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), NoLfm3Tags)
threading.Thread(target=server.serve_forever, daemon=True).start()
DAEMON_ADDR = f"127.0.0.1:{server.server_address[1]}"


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
        return False


class Recorder:
    """Replaces run_step (records every command, pulls nothing) and builtins.input
    (feeds canned answers, records every PROMPT so the question text is judged)."""

    def __init__(self, answers, eof=False):
        self.commands: list[list[str]] = []
        self.prompts: list[str] = []
        self._answers = list(answers)
        self._eof = eof
        self._saved_input = builtins.input
        self._saved_run_step = launcher.run_step

    def _fake_input(self, prompt=""):
        self.prompts.append(str(prompt))
        if self._eof:
            raise EOFError
        if not self._answers:
            raise AssertionError("the Launcher asked more prompts than the test prepared")
        return self._answers.pop(0)

    def _fake_run_step(self, cmd, log_path, env=None, cwd=None):
        self.commands.append([str(c) for c in cmd])
        return 0, []

    def __enter__(self):
        builtins.input = self._fake_input
        launcher.run_step = self._fake_run_step
        return self

    def __exit__(self, *exc):
        builtins.input = self._saved_input
        launcher.run_step = self._saved_run_step
        return False


def restore_env() -> None:
    if SAVED_HOST is None:
        os.environ.pop("OLLAMA_HOST", None)
    else:
        os.environ["OLLAMA_HOST"] = SAVED_HOST
    for key, value in SAVED_ENV_KEYS.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


# keep a pristine reference of _auto so every patch below restores it exactly
_original_auto = launcher._auto


def run_interactive(answers, eof=False):
    """preflight(False) on the scratch root with the fake daemon; returns (output, recorder)."""
    os.environ["OLLAMA_HOST"] = DAEMON_ADDR
    launcher._auto = lambda: False   # drive the INTERACTIVE branch deterministically
    buffer = io.StringIO()
    try:
        with Recorder(answers, eof=eof) as rec, redirect_stdout(buffer):
            launcher.docqa_preflight(False)
        return launcher.strip(buffer.getvalue()), rec
    finally:
        launcher._auto = _original_auto
        restore_env()


def consent_prompts(rec: Recorder) -> list[str]:
    return [p for p in rec.prompts if "Download" in p]


try:
    # 1) strict_yes_only - only the exact affirmative answers pull, ONCE, as an argv list
    with Sandbox() as box:
        out, rec = run_interactive(["", "y", "", ""])
        assert rec.commands == [["ollama", "pull", MODEL]], \
            f"'y' must pull exactly once as an argv list, got {rec.commands}"
    print("PASS consent_pull_exact_affirmative_y")

    with Sandbox() as box:
        out, rec = run_interactive(["", "YES", "", ""])
        assert rec.commands == [["ollama", "pull", MODEL]], \
            f"'YES' must pull exactly once, got {rec.commands}"
    with Sandbox() as box:
        out, rec = run_interactive(["", " yes ", "", ""])
        assert rec.commands == [["ollama", "pull", MODEL]], \
            f"' yes ' must pull exactly once, got {rec.commands}"
    print("PASS consent_pull_accepts_yes_yes_spaced")

    # 2) everything else refuses - the C2 battery (old code pulled yolo/yikes/ya/y n/yes please)
    for answer in ("", "n", "no", "yolo", "yikes", "ya", "y n", "yes please", "maybe"):
        with Sandbox() as box:
            out, rec = run_interactive(["", answer, "", ""])
            assert not rec.commands, \
                f"{answer!r} must NEVER pull (strict gate), got {rec.commands}"
    with Sandbox() as box:
        out, rec = run_interactive([], eof=True)   # EOF at every prompt -> defaults -> no pull
        assert not rec.commands, f"EOF must never pull, got {rec.commands}"
    print("PASS consent_strict_rejects_everything_else")

    # 3) the question text names the tag AND the daemon address, [y/N] exactly once (C3)
    with Sandbox() as box:
        out, rec = run_interactive(["", "n", "", ""])
        prompts = consent_prompts(rec)
        assert prompts, f"the consent question never fired: {rec.prompts!r}"
        question = prompts[0]
        assert MODEL in question, f"the question must name the tag: {question!r}"
        assert DAEMON_ADDR in question, \
            f"the question must name the OLLAMA_HOST address (the pull inherits the env): {question!r}"
        assert question.count("[y/N]") == 1, \
            f"[y/N] must appear exactly once (C3 doubled it): {question!r}"
        assert "nothing was downloaded" not in question  # sanity: the refusal path is separate
        assert "Download skipped" in out, "a refusal must say nothing downloads without consent"
    print("PASS consent_question_names_tag_and_daemon_once")

    # 4) --auto NEVER pulls even with a willing stdin (the auto branch warns instead)
    with Sandbox() as box:
        os.environ["OLLAMA_HOST"] = DAEMON_ADDR
        launcher._auto = lambda: True
        saved_input = builtins.input
        builtins.input = lambda prompt="": "y"   # a willing stdin - auto must not even ask
        buffer = io.StringIO()
        try:
            with Recorder([], eof=False) as rec, redirect_stdout(buffer):
                launcher.docqa_preflight(True)
            out = launcher.strip(buffer.getvalue())
        finally:
            builtins.input = saved_input
            launcher._auto = _original_auto
            restore_env()
        assert not rec.commands, f"--auto pulled with a willing stdin: {rec.commands}"
        assert not consent_prompts(rec), "--auto must not ask the consent question at all"
        assert "Nothing was downloaded" in out or "Nothing was downloaded (consent rule" in out, \
            f"--auto must state that nothing was downloaded: {out[:200]!r}"
    print("PASS consent_auto_never_pulls")

    # 5) hostile saved tags are never pulled and fall back to the default
    for hostile in ("lfm3 --insecure", "lfm3;x"):
        with Sandbox() as box:
            (box.path / "selection.json").write_text(
                json.dumps({"model": hostile}) + "\n", encoding="utf-8")
            os.environ["OLLAMA_HOST"] = DAEMON_ADDR
            launcher._auto = lambda: True
            buffer = io.StringIO()
            try:
                with Recorder([], eof=False) as rec, redirect_stdout(buffer):
                    launcher.docqa_preflight(True)
                out = launcher.strip(buffer.getvalue())
            finally:
                launcher._auto = _original_auto
                restore_env()
            assert not rec.commands, f"the hostile tag {hostile!r} must never be pulled: {rec.commands}"
            written = json.loads((box.path / "selection.json").read_text(encoding="utf-8"))
            assert written == {"model": MODEL}, \
                f"the hostile tag {hostile!r} must fall back to the default, got {written}"
            assert hostile not in out, f"the hostile tag must not be echoed as a pull target: {out[:200]!r}"
    print("PASS consent_hostile_tags_never_pulled")
finally:
    server.shutdown()
    server.server_close()
    launcher.BASE_DIR = SAVED_BASE
    launcher.init_paths()
    restore_env()

print("PASS consent gate (strict y/yes / one argv pull / tag+daemon named once / auto never pulls / hostile tags)")
