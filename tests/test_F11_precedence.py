# tests/test_F11_precedence.py
# CORE_FEATURE: F11
# CORE_RUNTIME: system
# CORE_TIMEOUT: 240
# CORE_TITLE: bind precedence (D2): explicit > saved-if-valid > literal, the question is skipped for explicit values, entered values reach the transformed command
"""C28 SST proof of the D2 precedence contract (FR-05 style, applied to DOCQA_HOST /
DOCQA_PORT) against the real Launcher on a SCRATCH root (BASE_DIR + .env sandboxed,
restored in finally), fake daemon with the model installed:
- EXPLICIT values (present in _REAL_ENV the way --host/--port/-e and a pre-set env put
  them there) win in --auto AND the interactive host/port questions are SKIPPED for them;
- WITHOUT explicit values, --auto keeps a SAVED value (from the env tier or from the
  scratch .env via envfile_load) when it is valid (D1's sibling for host/port - the old
  code wiped both, PROBE-proven);
- corrupt saved values (host "a/b", port "abc") fall back to the FR-10 literals;
- the entered values reach the TRANSFORMED service command (make_vars + expand on
  CFG["services"][0]["cmd"]) and the health/urls expansions, with {url_host} mapping
  wildcards to a connect-safe URL host while the raw {host} stays on the uvicorn --host.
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

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/bind_precedence.db"

spec = importlib.util.spec_from_file_location("docqa_launcher_precedence", ROOT / "Launcher.py")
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
HOST_KEY, PORT_KEY = launcher.E("HOST"), launcher.E("PORT")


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


def restore_all() -> None:
    if SAVED_HOST is None:
        os.environ.pop("OLLAMA_HOST", None)
    else:
        os.environ["OLLAMA_HOST"] = SAVED_HOST
    for key, value in SAVED_ENV_KEYS.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def preflight(auto: bool, answers):
    """Returns (output, prompts, env_snapshot) - the snapshot is taken right after
    preflight, BEFORE the hygiene restore wipes the DOCQA_* keys."""
    os.environ["OLLAMA_HOST"] = DAEMON_ADDR
    launcher._auto = lambda: auto
    buffer = io.StringIO()
    try:
        with Inputs(answers) as inputs, redirect_stdout(buffer):
            launcher.docqa_preflight(auto)
        snapshot = {key: os.environ.get(key) for key in (HOST_KEY, PORT_KEY)}
        return launcher.strip(buffer.getvalue()), inputs.prompts, snapshot
    finally:
        launcher._auto = _original_auto
        restore_all()


def set_explicit(host: str, port: str) -> None:
    """Simulate --host/--port / -e / a pre-set environment: the values are in os.environ
    AND registered in _REAL_ENV (main() does exactly this for the CLI flags)."""
    os.environ[HOST_KEY] = host
    os.environ[PORT_KEY] = port
    launcher._REAL_ENV.update({HOST_KEY, PORT_KEY})


def set_saved(host: str, port: str) -> None:
    """Simulate a SAVED value (the env tier): in os.environ but NOT in _REAL_ENV."""
    os.environ[HOST_KEY] = host
    os.environ[PORT_KEY] = port


try:
    # 1) --auto: explicit wins and is re-saved to the scratch .env verbatim
    with Sandbox() as box:
        set_explicit("192.168.1.5", "9001")
        out, prompts, env = preflight(True, [])
        assert env[HOST_KEY] == "192.168.1.5" and env[PORT_KEY] == "9001", \
            (f"--auto must keep the explicit bind values, got {env[HOST_KEY]!r}:"
             f"{env[PORT_KEY]!r}")
        env_text = (box.path / ".env").read_text(encoding="utf-8")
        assert "DOCQA_HOST=192.168.1.5" in env_text and "DOCQA_PORT=9001" in env_text, \
            f"the explicit values must be re-saved to the scratch .env: {env_text!r}"
    print("PASS bind_precedence_auto_explicit_wins")

    # 2) interactive: the questions are SKIPPED for explicit values (no Host/Port prompt);
    #    the D5 confirm still guards the non-loopback explicit host (answer y to keep it)
    with Sandbox() as box:
        set_explicit("10.2.3.4", "9100")
        out, prompts, env = preflight(False, ["", "y"])   # menu Enter + the D5 confirm
        asked = [p for p in prompts if "Host to bind" in p or "Port to bind" in p]
        assert not asked, f"D2: explicit values must skip the bind questions: {asked!r}"
        assert any("anyway?" in p for p in prompts), \
            f"D5: the non-loopback explicit host must still be confirmed: {prompts!r}"
        assert env[HOST_KEY] == "10.2.3.4" and env[PORT_KEY] == "9100", \
            (f"D2: the explicit values must survive the interactive flow, got "
             f"{env[HOST_KEY]!r}:{env[PORT_KEY]!r}")
    print("PASS bind_precedence_interactive_skips_for_explicit")

    # 3) --auto without explicit: a VALID saved value wins over the literal (env tier)
    with Sandbox() as box:
        set_saved("10.1.2.3", "8100")
        out, prompts, env = preflight(True, [])
        assert env[HOST_KEY] == "10.1.2.3" and env[PORT_KEY] == "8100", \
            (f"D1-sibling: --auto must keep the valid saved values, got "
             f"{env[HOST_KEY]!r}:{env[PORT_KEY]!r}")
    print("PASS bind_precedence_auto_saved_env_wins")

    # 3b) the same through the FILE tier: a scratch .env loaded via envfile_load
    with Sandbox() as box:
        (box.path / ".env").write_text("DOCQA_HOST=10.9.9.9\nDOCQA_PORT=8200\n", encoding="utf-8")
        launcher.envfile_load(box.path / ".env")
        try:
            out, prompts, env = preflight(True, [])
            assert env[HOST_KEY] == "10.9.9.9" and env[PORT_KEY] == "8200", \
                (f"--auto must keep the valid .env-saved values, got "
                 f"{env[HOST_KEY]!r}:{env[PORT_KEY]!r}")
        finally:
            launcher._FILE_VALUES.pop(HOST_KEY, None)
            launcher._FILE_VALUES.pop(PORT_KEY, None)
    print("PASS bind_precedence_auto_saved_dotenv_wins")

    # 4) corrupt saved values -> the FR-10 literals (never the corrupt value)
    with Sandbox() as box:
        set_saved("a/b", "abc")
        out, prompts, env = preflight(True, [])
        assert env[HOST_KEY] == "127.0.0.1" and env[PORT_KEY] == "8000", \
            (f"corrupt saved values must fall back to the literals, got "
             f"{env[HOST_KEY]!r}:{env[PORT_KEY]!r}")
    print("PASS bind_precedence_corrupt_saved_falls_to_literal")

    # 5) the entered values reach the TRANSFORMED command + health/urls ({url_host} on wildcards)
    with Sandbox() as box:
        os.environ.pop(HOST_KEY, None)   # nothing saved, nothing explicit: the question drives
        os.environ.pop(PORT_KEY, None)
        out, prompts, env = preflight(False, ["", "192.168.1.5", "y", "9001"])
        # the real cmd_run flow: preflight leaves the values in the environment and the
        # helper's hygiene restore wiped them - restore exactly what the flow produced
        os.environ[HOST_KEY] = env[HOST_KEY]
        os.environ[PORT_KEY] = env[PORT_KEY]
        vars_ = launcher.make_vars("dev", {"main": 9001}, {}, None)
        assert vars_["host"] == "192.168.1.5" and vars_["url_host"] == "192.168.1.5", \
            f"make_vars must carry host + url_host, got {vars_['host']!r}/{vars_['url_host']!r}"
        cmd = launcher.expand_cmd(launcher.CFG["services"][0]["cmd"], vars_, "test")
        assert cmd[cmd.index("--host") + 1] == "192.168.1.5", f"the raw host must stay on --host: {cmd}"
        assert cmd[cmd.index("--port") + 1] == "9001", f"the entered port must reach --port: {cmd}"
        health = launcher.expand_checked(launcher.CFG["services"][0]["health"], vars_, "test")
        assert health == "http://192.168.1.5:9001/api/health", f"health must expand: {health!r}"
    print("PASS bind_values_reach_transformed_command")

    # 5b) the wildcard mapping: host 0.0.0.0 binds via {host} but every URL uses {url_host}
    with Sandbox() as box:
        set_explicit("0.0.0.0", "9001")
        out, prompts, env = preflight(True, [])
        os.environ[HOST_KEY] = env[HOST_KEY]   # the helper's restore wiped it; cmd_run keeps it
        os.environ[PORT_KEY] = env[PORT_KEY]
        vars_ = launcher.make_vars("dev", {"main": 9001}, {}, None)
        assert vars_["host"] == "0.0.0.0" and vars_["url_host"] == "127.0.0.1", \
            (f"D4: the raw host stays 0.0.0.0 and url_host maps to 127.0.0.1, got "
             f"{vars_['host']!r}/{vars_['url_host']!r}")
        url = launcher.expand_checked(launcher.CFG["urls"][0]["url"], vars_, "test")
        assert url == "http://127.0.0.1:9001/", \
            f"D4: the shown URL must be connect-safe, got {url!r}"
        cmd = launcher.expand_cmd(launcher.CFG["services"][0]["cmd"], vars_, "test")
        assert cmd[cmd.index("--host") + 1] == "0.0.0.0", \
            f"D4: uvicorn keeps the raw bind host, got {cmd}"
        health = launcher.expand_checked(launcher.CFG["services"][0]["health"], vars_, "test")
        assert health == "http://127.0.0.1:9001/api/health", \
            f"D4: the health check must stay connectable, got {health!r}"
    print("PASS bind_precedence_url_host_mapping_wildcard")
finally:
    server.shutdown()
    server.server_close()
    launcher.BASE_DIR = SAVED_BASE
    launcher.init_paths()
    launcher._auto = _original_auto
    restore_all()

print("PASS bind precedence (explicit > saved-if-valid > literal, skip-for-explicit, transformed command, url_host)")
