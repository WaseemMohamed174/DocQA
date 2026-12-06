# tests/test_F10_retry_loop.py
# CORE_FEATURE: F10
# CORE_RUNTIME: system
# CORE_TIMEOUT: 180
# CORE_TITLE: the Ollama retry loop always terminates (EOF / non-tty / y,y,n), a dead daemon never asks Download, and a missing Ollama CLI fails cleanly
"""C28 SST proof of the retry/consent safety contract (C1 + C4 + C5) against the real
Launcher on a SCRATCH root (BASE_DIR + .env sandboxed, restored in finally) with a
CLOSED daemon (127.0.0.1:1 - nothing listens) and a probe counter that raises
AssertionError after 10 attempts (the hang guard):
- (a) input raises EOFError every time -> the loop terminates in <= 3 "/" probes
  (C1a PROBE-proven on the old code: ask_yes_no returned default=True on EOF forever);
- (b) stdin is NOT a tty while preflight(auto=False) is requested -> terminates
  (C1b PROBE-proven on the old code: ask_yes_no short-circuited on _auto() and returned
  default=True forever -> an infinite probe loop);
- (c) answers "y","y","n" -> terminates in exactly 3 "/" probes;
- with a dead daemon and a user who keeps going, the DOWNLOAD question is never asked
  and the output says nothing was downloaded (C4: the old code asked "Download now?"
  for a model check that could not even reach the daemon);
- a missing Ollama CLI degrades to a clear failure, never a crash: the real run_step
  returns rc=127 with "could not start" for a nonexistent binary, and a run_step that
  raises OSError produces the explicit "Ollama CLI not found" fail() line (C5).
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

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/retry_loop.db"

spec = importlib.util.spec_from_file_location("docqa_launcher_retry", ROOT / "Launcher.py")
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
_original_auto = launcher._auto
_original_probe = launcher.docqa_daemon_get
_original_run_step = launcher.run_step

CLOSED_DAEMON = "127.0.0.1:1"   # port 1: nothing listens, the probe answers (0, "")


class Sandbox:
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


class ProbeCounter:
    """Counts docqa_daemon_get calls and raises AssertionError after 10 (hang guard)."""

    def __init__(self, limit: int = 10):
        self.calls: list[str] = []
        self._limit = limit

    def __enter__(self):
        counter = self

        def counted(path: str):
            counter.calls.append(path)
            assert len(counter.calls) <= counter._limit, \
                (f"the retry loop spun past {counter._limit} probes - the hang is back: "
                 f"{counter.calls}")
            return _original_probe(path)

        launcher.docqa_daemon_get = counted
        return self

    def __exit__(self, *exc):
        launcher.docqa_daemon_get = _original_probe
        return False

    def root_probes(self) -> int:
        return sum(1 for p in self.calls if p == "/")


class Inputs:
    """Canned builtins.input: a queue, an always-EOF mode, and prompt recording."""

    def __init__(self, answers=(), eof=False):
        self.prompts: list[str] = []
        self._answers = list(answers)
        self._eof = eof
        self._saved = builtins.input

    def __enter__(self):
        recorder = self

        def fake_input(prompt=""):
            recorder.prompts.append(str(prompt))
            if recorder._eof:
                raise EOFError
            if not recorder._answers:
                raise AssertionError("the Launcher asked more prompts than prepared")
            return recorder._answers.pop(0)

        builtins.input = fake_input
        return self

    def __exit__(self, *exc):
        builtins.input = self._saved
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


def run_preflight(auto: bool, answers=(), eof=False, fake_auto=None):
    """preflight on the scratch root with the probe counter active; returns (output, counter, inputs).
    fake_auto=None keeps the REAL _auto() (used by case (b): the subprocess stdin is a pipe,
    so _auto() evaluates True exactly like the owner's non-tty PROBE scenario)."""
    os.environ["OLLAMA_HOST"] = CLOSED_DAEMON
    if fake_auto is None:
        launcher._auto = _original_auto                     # (b): the REAL _auto decides
    else:
        chosen = bool(fake_auto)
        launcher._auto = lambda: chosen                     # (a)/(c)/(d): forced branch
    buffer = io.StringIO()
    try:
        with ProbeCounter() as counter, Inputs(answers, eof=eof) as inputs, redirect_stdout(buffer):
            launcher.docqa_preflight(auto)
        return launcher.strip(buffer.getvalue()), counter, inputs
    finally:
        launcher._auto = _original_auto
        restore_env()


try:
    # (a) EOF at every prompt -> terminates in <= 3 root probes (interactive branch forced)
    with Sandbox() as box:
        out, counter, inputs = run_preflight(False, eof=True, fake_auto=False)
        assert counter.root_probes() <= 3, \
            f"(a) EOF must terminate in <= 3 probes, got {counter.root_probes()}: {counter.calls}"
    print("PASS retry_loop_eof_terminates")

    # (b) stdin NOT a tty while auto=False was requested -> terminates via the _auto() branch
    with Sandbox() as box:
        # fake_auto is NOT forced: inside the Test.py subprocess stdin is a pipe,
        # so the REAL _auto() evaluates True exactly like the owner's PROBE scenario.
        out, counter, inputs = run_preflight(False, eof=True)
        assert counter.root_probes() <= 3, \
            f"(b) non-tty stdin must terminate in <= 3 probes, got {counter.root_probes()}"
        assert "Continuing without a verified daemon" in out, \
            f"(b) the give-up warning must print: {out[:300]!r}"
    print("PASS retry_loop_non_tty_terminates")

    # (c) "y","y","n" -> terminates in exactly 3 root probes, no hang
    with Sandbox() as box:
        out, counter, inputs = run_preflight(False, answers=["y", "y", "n", "", "", ""],
                                             fake_auto=False)
        assert counter.root_probes() <= 3, \
            f"(c) y,y,n must terminate in <= 3 probes, got {counter.root_probes()}: {counter.calls}"
        assert counter.root_probes() == 3, \
            f"(c) y,y,n probes exactly the loop condition three times, got {counter.root_probes()}"
    print("PASS retry_loop_yyn_terminates")

    # (d) C4: a dead daemon + a user who keeps going -> NO download question, honest message
    with Sandbox() as box:
        out, counter, inputs = run_preflight(False, answers=["n", "", "", ""], fake_auto=False)
        download_prompts = [p for p in inputs.prompts if "Download" in p]
        assert not download_prompts, \
            f"C4: a dead daemon must never ask the download question: {download_prompts!r}"
        assert "nothing was downloaded" in out, \
            f"C4: the output must say nothing was downloaded: {out[:300]!r}"
    print("PASS retry_loop_dead_daemon_never_asks_download")

    # (e) C5 part 1: a REAL run_step with a nonexistent CLI -> rc 127 + "could not start", no raise
    scratch_log = Path(tempfile.mkdtemp()) / "hooks.log"
    rc, tail = launcher.run_step(["docqa_definitely_missing_cli_xyz", "pull", "lfm3:1.7b"], scratch_log)
    assert rc == 127, f"a missing CLI must degrade to rc 127, got {rc}"
    assert any("could not start" in line for line in tail), f"a missing CLI must say why: {tail!r}"
    print("PASS retry_loop_missing_cli_degrades_to_127")

    # (e) C5 part 2: a run_step that RAISES OSError -> the explicit fail() line, no crash
    class Lfm3Tags(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server's name
            body = json.dumps({"models": [{"name": "other-engine:9b"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Lfm3Tags)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with Sandbox() as box:
            os.environ["OLLAMA_HOST"] = f"127.0.0.1:{server.server_address[1]}"
            launcher._auto = lambda: False

            def exploding_run_step(cmd, log_path, env=None, cwd=None):
                raise OSError("simulated missing CLI")

            launcher.run_step = exploding_run_step
            buffer = io.StringIO()
            try:
                with Inputs(["", "y", "", ""]) as inputs, redirect_stdout(buffer):
                    launcher.docqa_preflight(False)
                out = launcher.strip(buffer.getvalue())
            finally:
                launcher.run_step = _original_run_step
                launcher._auto = _original_auto
                restore_env()
            assert "Ollama CLI not found" in out, \
                f"C5: a raising run_step must produce the explicit fail() line: {out[:300]!r}"
    finally:
        server.shutdown()
        server.server_close()
    print("PASS retry_loop_raising_run_step_fails_cleanly")
finally:
    launcher.BASE_DIR = SAVED_BASE
    launcher.init_paths()
    launcher._auto = _original_auto
    launcher.docqa_daemon_get = _original_probe
    launcher.run_step = _original_run_step
    restore_env()

print("PASS retry loop (EOF / non-tty / y-y-n terminate, dead daemon never asks Download, missing CLI fails cleanly)")
