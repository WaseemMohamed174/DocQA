# tests/test_F11_bind_prompt.py
# CORE_FEATURE: F11
# CORE_RUNTIME: system
# CORE_TIMEOUT: 240
# CORE_TITLE: the bind-host prompt validates (accept/reject tables), the port survives the digit battery, 0.0.0.0 needs the default-N confirm (D5)
"""C28 SST proof of the FR-10 host/port question against the real Launcher on a SCRATCH
root (BASE_DIR + .env sandboxed, restored in finally) with a fake daemon (http.server on
127.0.0.1:0) that lists lfm3:1.7b as INSTALLED so the flow reaches the host question with
only the menu Enter before it:
- Enter/Enter answers 127.0.0.1 / 8000 exactly (the FR-10 literals are untouched);
- the host acceptance table: 127.0.0.1, localhost, 0.0.0.0, ::, ::1, [::1],
  my-host.local, 192.168.1.5 - every accepted value lands in os.environ[DOCQA_HOST];
- the host rejection table: "http://x", "a/b", "999.1.1.1" (DECISION: the bind prompt is
  stricter than the OLLAMA_HOST shape - a dotted-quad-looking string must be a REAL IPv4,
  documented in the C28 plan), "bad_host!", "$(id)", "host:9", "exa mple", a 300-char
  string - each prints the message, asks again, and the rejected text never reaches
  os.environ nor the scratch .env;
- the port battery: "0", "65536", "²", "80 80", "8000.0", "+80" are rejected with the
  same message and no exception, while the Arabic-Indic "٨٠٨٠" is accepted as 8080
  (the _menu_int contract, B1);
- binding a non-loopback host (0.0.0.0) prints a warning and requires an explicit
  confirm with default N (D5): N re-asks the host, y continues.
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

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/bind_prompt.db"

spec = importlib.util.spec_from_file_location("docqa_launcher_bind", ROOT / "Launcher.py")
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
MODEL = launcher.DOCQA_DEFAULT_MODEL

HOST_MSG = "The host must be an IP address or a hostname"
PORT_MSG = "The port must be a number between 1 and 65535."


class Lfm3Installed(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server's name
        body = json.dumps({"models": [{"name": MODEL}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Lfm3Installed)
threading.Thread(target=server.serve_forever, daemon=True).start()
DAEMON_ADDR = f"127.0.0.1:{server.server_address[1]}"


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


class Inputs:
    def __init__(self, answers):
        self.prompts: list[str] = []
        self._answers = list(answers)
        self._saved = builtins.input

    def __enter__(self):
        recorder = self

        def fake_input(prompt=""):
            recorder.prompts.append(str(prompt))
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


def run_flow(answers):
    """preflight(False) with the model installed; returns (output, prompts, env_snapshot).
    The snapshot is taken RIGHT AFTER preflight, before the hygiene restore wipes the
    DOCQA_* keys - the assertions judge the snapshot, never the restored env."""
    os.environ["OLLAMA_HOST"] = DAEMON_ADDR
    launcher._auto = lambda: False
    for key in ("DOCQA_HOST", "DOCQA_PORT"):
        os.environ.pop(key, None)
    buffer = io.StringIO()
    try:
        with Inputs(answers) as inputs, redirect_stdout(buffer):
            launcher.docqa_preflight(False)
        snapshot = {key: os.environ.get(key) for key in ("DOCQA_HOST", "DOCQA_PORT")}
        return launcher.strip(buffer.getvalue()), inputs.prompts, snapshot
    finally:
        launcher._auto = _original_auto
        restore_env()


try:
    # 1) Enter / Enter -> the FR-10 literals, in the env snapshot AND the scratch .env
    with Sandbox() as box:
        out, prompts, env = run_flow(["", "", ""])
        assert env["DOCQA_HOST"] == "127.0.0.1", \
            f"Enter must keep the 127.0.0.1 literal, got {env['DOCQA_HOST']!r}"
        assert env["DOCQA_PORT"] == "8000", \
            f"Enter must keep the 8000 literal, got {env['DOCQA_PORT']!r}"
        env_text = (box.path / ".env").read_text(encoding="utf-8")
        assert "DOCQA_HOST=127.0.0.1" in env_text and "DOCQA_PORT=8000" in env_text, \
            f"the scratch .env must carry the literals: {env_text!r}"
    print("PASS bind_prompt_enter_defaults")

    # 2) the host acceptance table (needs_confirm = the D5 gate fires for non-loopback)
    ACCEPT = (
        ("127.0.0.1", False), ("localhost", False), ("0.0.0.0", True), ("::", True),
        ("::1", False), ("[::1]", False), ("my-host.local", True), ("192.168.1.5", True),
    )
    for value, needs_confirm in ACCEPT:
        with Sandbox() as box:
            answers = ["", value] + (["y"] if needs_confirm else []) + [""]
            out, prompts, env = run_flow(answers)
            assert env["DOCQA_HOST"] == value, \
                f"{value!r} must be accepted verbatim, got {env['DOCQA_HOST']!r}"
            if needs_confirm:
                assert any("exposes" in p or "anyway?" in p for p in prompts), \
                    f"{value!r} must trigger the non-loopback warning: {prompts!r}"
            assert value in (box.path / ".env").read_text(encoding="utf-8"), \
                f"{value!r} must reach the scratch .env"
    print("PASS bind_prompt_acceptance_table")

    # 3) the host rejection table: message + re-ask + the value never lands anywhere
    REJECT = ("http://x", "a/b", "999.1.1.1", "bad_host!", "$(id)", "host:9", "exa mple", "x" * 300)
    for bad in REJECT:
        with Sandbox() as box:
            out, prompts, env = run_flow(["", bad, "", ""])
            assert HOST_MSG in out, f"{bad[:24]!r} must be rejected with the message: {out[-400:]!r}"
            assert env["DOCQA_HOST"] == "127.0.0.1", \
                f"{bad[:24]!r} rejected, the re-ask default must be the literal: {env['DOCQA_HOST']!r}"
            env_text = (box.path / ".env").read_text(encoding="utf-8")
            assert bad not in env_text, f"{bad[:24]!r} leaked into the scratch .env"
            host_lines = [line for line in env_text.splitlines() if line.startswith("DOCQA_HOST=")]
            assert host_lines == ["DOCQA_HOST=127.0.0.1"], \
                f"{bad[:24]!r} must never be saved: {host_lines!r}"
    print("PASS bind_prompt_rejection_table")

    # 4) the port battery: rejects without exceptions, Arabic-Indic digits accepted as 8080
    for bad in ("0", "65536", "\u00b2", "80 80", "8000.0", "+80"):
        with Sandbox() as box:
            out, prompts, env = run_flow(["", "", bad, ""])
            assert PORT_MSG in out, f"port {bad!r} must be rejected with the message: {out[-400:]!r}"
            assert env["DOCQA_PORT"] == "8000", \
                f"port {bad!r} rejected -> the literal, got {env['DOCQA_PORT']!r}"
    with Sandbox() as box:
        out, prompts, env = run_flow(["", "", "\u0668\u0660\u0668\u0660"])   # ٨٠٨٠
        assert env["DOCQA_PORT"] == "8080", \
            f"the Arabic-Indic 8080 must be accepted as 8080, got {env['DOCQA_PORT']!r}"
    print("PASS bind_prompt_port_battery")

    # 5) D5: 0.0.0.0 + N -> the host is asked AGAIN; the default-N contract holds
    with Sandbox() as box:
        out, prompts, env = run_flow(["", "0.0.0.0", "n", "", ""])
        assert any("exposes" in p or "anyway?" in p for p in prompts), \
            f"0.0.0.0 must trigger the confirm: {prompts!r}"
        assert env["DOCQA_HOST"] == "127.0.0.1", \
            f"N must re-ask the host (the answer falls back to the literal): {env['DOCQA_HOST']!r}"
        assert "DOCQA_HOST=0.0.0.0" not in (box.path / ".env").read_text(encoding="utf-8"), \
            "N must prevent the non-loopback host from being saved"
    print("PASS bind_prompt_d5_confirm_default_n")
finally:
    server.shutdown()
    server.server_close()
    launcher.BASE_DIR = SAVED_BASE
    launcher.init_paths()
    launcher._auto = _original_auto
    restore_env()

print("PASS bind prompt (Enter defaults / accept+reject tables / port battery / D5 confirm)")
