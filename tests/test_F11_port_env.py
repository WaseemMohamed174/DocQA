# tests/test_F11_port_env.py
# CORE_FEATURE: F11
# CORE_RUNTIME: system
# CORE_TIMEOUT: 180
# CORE_TITLE: port_busy never raises on hostile targets (D3), a busy port is skipped with "already in use", {url_host} maps connect-safely, .env writes are atomic (D6)
"""C28 SST proof of the port/env contract against the real Launcher (scratch only - the
project's .env is never touched; a REAL listener is bound on an ephemeral 127.0.0.1:0
port, never on 11434):
- port_busy("::1"/"[::1]"/"x.invalid"/"0.0.0.0"/"") returns a bool and NEVER raises
  (D3 PROBE-proven on the old code: the fixed AF_INET socket raised socket.gaierror
  for IPv6 literals and unresolvable names -> a traceback after the user answered);
- a REALLY busy port (a live listener) makes resolve_ports(auto) pick the next free
  port and print "already in use";
- the {url_host} mapping: "0.0.0.0"/"" -> "127.0.0.1", "::" -> "[::1]", "::1" and
  "[::1]" -> "[::1]", any bare IPv6 gets brackets, everything else passes through
  (D4: browsers cannot open 0.0.0.0 and bare IPv6 URLs break);
- envfile_save_key is ATOMIC (D6, the B4 pattern): a simulated mid-write failure and a
  failing os.replace leave the previous .env intact with NO torn .tmp file, and a
  successful save keeps the byte-exact roundtrip + the 600 permissions.
PROBE-labeled runs only: the official result is the owner's Test.py run."""
import importlib.util
import io
import os
import socket
import sys
import tempfile
import threading
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/port_env.db"

spec = importlib.util.spec_from_file_location("docqa_launcher_portenv", ROOT / "Launcher.py")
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
HOST_KEY, PORT_KEY = launcher.E("HOST"), launcher.E("PORT")


class Sandbox:
    def __init__(self):
        self.path = Path(tempfile.mkdtemp())
        (self.path / ".env").write_text("PRE_EXISTING=1\n", encoding="utf-8")

    def __enter__(self):
        launcher.BASE_DIR = self.path
        launcher.init_paths()
        return self

    def __exit__(self, *exc):
        launcher.BASE_DIR = SAVED_BASE
        launcher.init_paths()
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


try:
    # 1) port_busy never raises on hostile targets and answers a bool (D3)
    for target in ("::1", "[::1]", "x.invalid", "0.0.0.0", ""):
        result = launcher.port_busy(target, 5)   # port 5: nothing listens, refused fast
        assert isinstance(result, bool), \
            f"port_busy({target!r}) must return a bool, got {type(result).__name__}"
        assert result is False, \
            f"port_busy({target!r}) on a closed port must be False, got {result}"
    print("PASS port_busy_never_raises")

    # 2) a REAL listener -> True, and resolve_ports(auto) picks the next port with a warning
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    busy_port = listener.getsockname()[1]
    try:
        assert launcher.port_busy("127.0.0.1", busy_port) is True, \
            "a live listener must read as busy"
        with Sandbox() as box:
            os.environ[HOST_KEY] = "127.0.0.1"
            os.environ[PORT_KEY] = str(busy_port)
            os.environ[launcher._port_env("main")] = str(busy_port)
            buffer = io.StringIO()
            try:
                with redirect_stdout(buffer):
                    ports = launcher.resolve_ports("dev", True)
                out = launcher.strip(buffer.getvalue())
            finally:
                os.environ.pop(launcher._port_env("main"), None)
                restore_all()
            assert ports["main"] != busy_port, \
                f"resolve_ports must skip the busy port, got {ports['main']}"
            assert "already in use" in out, \
                f"the skip must be announced: {out[:300]!r}"
    finally:
        listener.close()
    print("PASS resolve_ports_skips_busy_port")

    # 3) the {url_host} mapping table (D4) + the raw host passthrough
    MAPPING = (
        ("0.0.0.0", "127.0.0.1"), ("", "127.0.0.1"), ("::", "[::1]"), ("::1", "[::1]"),
        ("[::1]", "[::1]"), ("2001:db8::5", "[2001:db8::5]"), ("127.0.0.1", "127.0.0.1"),
        ("localhost", "localhost"), ("my-host.local", "my-host.local"),
        ("192.168.1.5", "192.168.1.5"),
    )
    for raw, expected in MAPPING:
        got = launcher.docqa_url_host(raw)
        assert got == expected, f"docqa_url_host({raw!r}) must be {expected!r}, got {got!r}"
    vars_ = launcher.make_vars("dev", {"main": 8000}, {}, None)
    assert vars_["url_host"] == "127.0.0.1", \
        f"make_vars must expose url_host for the default host, got {vars_.get('url_host')!r}"
    print("PASS url_host_mapping")

    # 4) D6: envfile_save_key is atomic - a mid-write failure and a failed replace
    #    leave the previous .env intact and NO torn .tmp file behind
    with Sandbox() as box:
        env_file = box.path / ".env"
        launcher.envfile_save_key("DOCQA_HOST", "127.0.0.1")   # a known good state
        good_text = env_file.read_text(encoding="utf-8")
        saved_replace, saved_write = os.replace, Path.write_text

        def half_then_die(path, data, *args, **kwargs):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(data[: max(len(data) // 2, 1)])   # the torn bytes on the TEMP only
            raise OSError("simulated mid-write failure")

        os.replace = lambda *a, **k: (_ for _ in ()).throw(OSError("simulated replace failure"))
        Path.write_text = half_then_die
        try:
            launcher.envfile_save_key("DOCQA_HOST", "10.9.8.7")
            raise AssertionError("the simulated write failure was swallowed")
        except OSError:
            pass
        finally:
            os.replace, Path.write_text = saved_replace, saved_write
        assert env_file.read_text(encoding="utf-8") == good_text, \
            "D6: a failed write must leave the previous .env byte-intact"
        assert not list(box.path.glob("*.tmp")), \
            f"D6: a torn temp file survived: {[p.name for p in box.path.glob('*.tmp')]}"
        # and the success path still works exactly as before (the C26 roundtrip contract)
        launcher.envfile_save_key("DOCQA_HOST", "192.168.1.5")
        body = launcher.envfile_read(env_file)
        assert body["DOCQA_HOST"] == "192.168.1.5", f"the save must land: {body!r}"
        assert body.get("PRE_EXISTING") == "1", "sibling keys must survive the atomic rewrite"
        if os.name != "nt":
            assert env_file.stat().st_mode & 0o777 == 0o600, "the .env must stay chmod 600"
    print("PASS env_write_atomic")
finally:
    launcher.BASE_DIR = SAVED_BASE
    launcher.init_paths()
    restore_all()

print("PASS port/env (port_busy never raises / busy skip / url_host mapping / atomic .env writes)")
