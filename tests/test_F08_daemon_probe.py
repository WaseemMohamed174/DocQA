# tests/test_F08_daemon_probe.py
# CORE_FEATURE: F08
# CORE_RUNTIME: system
# CORE_TIMEOUT: 120
# CORE_TITLE: the daemon probe never raises (A2) + the banner status line is asserted on its text
"""C27 SST proof of the daemon-probe contract against the real Launcher: a fake daemon
served by http.server on 127.0.0.1:0 answers 200 and docqa_preflight prints
"Ollama daemon reachable at"; a CLOSED port answers (0, "") and the auto preflight
prints "not reachable" while staying alive; every hostile OLLAMA_HOST shape -
"host:abc", "http://", ":11434", "http://:11434", "http:///x", "::1", "   ",
"[::1]:11434", "https://127.0.0.1:1" and a NON-HTTP garbage answerer - returns (0, "")
and NEVER raises; C28 hardens the battery with a connection RECORDER: the malformed
shapes must never even ATTEMPT a connection (the owner's run caught the old
127.0.0.1 fallback for an empty hostname reaching a live daemon). Every
docqa_preflight call runs on a SCRATCH root (BASE_DIR + .env monkeypatched, restored
in finally): the probe never touches the project's selection.json or .env.
PROBE-proven on the old code: host:abc / ::1 raised ValueError and a garbage server
raised BadStatusLine (the old probe caught OSError only and always spoke HTTP);
"http://" connected to loopback instead of answering (0, "")."""
import http.server
import importlib.util
import io
import json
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

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/daemon_probe.db"

spec = importlib.util.spec_from_file_location("docqa_launcher_daemon_probe", ROOT / "Launcher.py")
launcher = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = launcher
# C29: the owner's saved bind answers / model are USER state, never test input.
# Popped BEFORE exec_module because _REAL_ENV = set(os.environ) is computed at
# import time - a leaked DOCQA_* would count as explicit and skip the questions.
for _leaked in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL"):
    os.environ.pop(_leaked, None)
spec.loader.exec_module(launcher)
launcher.init_paths()

saved_host = os.environ.get("OLLAMA_HOST")
saved_env = {key: os.environ.get(key) for key in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL")}
SANDBOX = Path(tempfile.mkdtemp())
saved_base = launcher.BASE_DIR


def use_host(value: str) -> None:
    os.environ["OLLAMA_HOST"] = value


def sandbox_root() -> None:
    """Own-data rule: preflight writes selection.json + .env - into the scratch root only."""
    launcher.BASE_DIR = SANDBOX
    launcher.init_paths()


def restore_root() -> None:
    launcher.BASE_DIR = saved_base
    launcher.init_paths()


def restore_all() -> None:
    restore_root()
    if saved_host is None:
        os.environ.pop("OLLAMA_HOST", None)
    else:
        os.environ["OLLAMA_HOST"] = saved_host
    for key, value in saved_env.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


# 1) daemon_probe_never_raises - a REAL fake daemon (http.server, ephemeral port)
class FakeTags(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server's name
        body = json.dumps({"models": [{"name": "lfm3:1.7b"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence the stderr noise
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeTags)
threading.Thread(target=server.serve_forever, daemon=True).start()
fake_port = server.server_address[1]
try:
    use_host(f"127.0.0.1:{fake_port}")
    sandbox_root()
    status, body = launcher.docqa_daemon_get("/api/tags")
    assert isinstance(status, int), "the probe must always return an int status"
    assert status == 200 and "lfm3:1.7b" in body, \
        f"the fake daemon was not read correctly: {status} {body[:80]!r}"
    # the same fake daemon through docqa_preflight(auto=True): the status line prints
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        launcher.docqa_preflight(True)
    out = launcher.strip(buffer.getvalue())
    assert "Ollama daemon reachable at" in out, \
        f"the reachable line never printed: {out[:200]!r}"
    written = json.loads((SANDBOX / "selection.json").read_text(encoding="utf-8"))
    assert written == {"model": "lfm3:1.7b"}, \
        f"the scratch preflight must write the default tag, got {written}"
    print("PASS daemon_probe_reaches_fake_daemon")
finally:
    server.shutdown()
    server.server_close()
    restore_all()

# 2) a closed port -> (0, "") and the auto preflight says "not reachable" without dying
use_host("127.0.0.1:1")   # port 1: nothing listens (refused for us)
try:
    sandbox_root()
    status, body = launcher.docqa_daemon_get("/")
    assert (status, body) == (0, ""), f"a closed port must answer (0, ''), got {(status, body)}"
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        launcher.docqa_preflight(True)
    out = launcher.strip(buffer.getvalue())
    assert "not reachable" in out, f"the unreachable line never printed: {out[:200]!r}"
    print("PASS daemon_probe_closed_port_honest")
finally:
    restore_all()

# 3) the hostile OLLAMA_HOST battery (C28, owner-run failure hardening): every shape
#    still answers (0, "") and NEVER raises - and NO malformed host may even ATTEMPT a
#    connection. The recorder replaces http.client's connection classes: it records the
#    (host, port) it was constructed with and refuses the request with OSError, so the
#    battery is fully offline (no real daemon can ever be reached, not even loopback).
HOSTILE_HOSTS = ("host:abc", "http://", ":11434", "http://:11434", "http:///x", "::1",
                 "   ", "[::1]:11434", "https://127.0.0.1:1")
#    Grouping (documented): the PARSE-MALFORMED shapes must never construct a connection
#    (empty recorder); "   " is normalized to UNSET by docqa_ollama_host's strip fallback
#    (the C28 owner fix), so exactly ONE probe of the DEFAULT address is correct for it;
#    "[::1]:11434" / "https://127.0.0.1:1" are VALID targets (dead) - the recorder sees
#    exactly that one honest attempt, then (0, "").
MALFORMED = ("host:abc", "http://", ":11434", "http://:11434", "http:///x", "::1")
saved_http_conn = http.client.HTTPConnection
saved_https_conn = http.client.HTTPSConnection
attempts: list[tuple[str, int | None]] = []


class RecordingConn:   # records the target, then refuses - the probe must degrade to (0, "")
    def __init__(self, host, port=None, timeout=None):
        attempts.append((host, port))

    def request(self, *args, **kwargs):
        raise OSError("recorded refusal - no connection may succeed in the battery")

    def getresponse(self):   # pragma: no cover - request() raises first
        raise AssertionError("getresponse reached without a request")

    def close(self):
        pass


http.client.HTTPConnection = RecordingConn
http.client.HTTPSConnection = RecordingConn
try:
    for hostile in HOSTILE_HOSTS:
        try:
            use_host(hostile)
            attempts.clear()
            status, body = launcher.docqa_daemon_get("/")
            assert isinstance(status, int) and isinstance(body, str), \
                f"{hostile!r}: the probe must return the (int, str) contract, got {(status, body)!r}"
            assert (status, body) == (0, ""), \
                f"{hostile!r}: an unusable host must be honest (0, ''), got {(status, body)!r}"
            if hostile in MALFORMED:
                assert attempts == [], \
                    (f"{hostile!r}: a malformed host must NEVER attempt a connection "
                     f"(the old code fell back to 127.0.0.1), got {attempts!r}")
            elif hostile == "   ":
                assert attempts == [("127.0.0.1", 11434)], \
                    (f"'   ': whitespace-only = UNSET = exactly one probe of the DEFAULT "
                     f"address (the C28 strip fallback), got {attempts!r}")
            else:   # valid-but-dead targets: exactly the honest attempt, then the honest (0, "")
                expected = {"[::1]:11434": [("::1", 11434)],
                            "https://127.0.0.1:1": [("127.0.0.1", 1)]}[hostile]
                assert attempts == expected, \
                    f"{hostile!r}: the probe must attempt exactly {expected}, got {attempts!r}"
        except Exception as error:   # noqa: BLE001 - the contract is that this NEVER happens
            raise AssertionError(f"docqa_daemon_get raised on OLLAMA_HOST={hostile!r}: "
                                 f"{type(error).__name__}: {error}") from error
finally:
    http.client.HTTPConnection = saved_http_conn
    http.client.HTTPSConnection = saved_https_conn
print("PASS daemon_probe_hostile_hosts_never_raise")

# 4) a NON-HTTP answerer (accepts the socket, writes garbage) -> BadStatusLine path
garbage = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
garbage.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
garbage.bind(("127.0.0.1", 0))
garbage.listen(1)
garbage_port = garbage.getsockname()[1]
accept_done = threading.Event()


def serve_garbage() -> None:
    try:
        conn, _ = garbage.accept()
        conn.sendall(b"this is not http at all\r\n\r\n")
        accept_done.wait(2)
        conn.close()
    except OSError:
        pass


worker = threading.Thread(target=serve_garbage, daemon=True)
worker.start()
try:
    use_host(f"127.0.0.1:{garbage_port}")
    status, body = launcher.docqa_daemon_get("/")
    assert (status, body) == (0, ""), \
        f"a non-HTTP answer must degrade to (0, ''), got {(status, body)!r}"
    print("PASS daemon_probe_non_http_answer")
finally:
    accept_done.set()
    worker.join(timeout=2)
    garbage.close()
    restore_all()

# 5) banner_shows_ollama_status (A6, strengthened): the status text names the probed
#    host next to its verdict, and the probe contract stays an int.
use_host("127.0.0.1:1")
try:
    sandbox_root()
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        launcher.docqa_preflight(True)
    out = launcher.strip(buffer.getvalue())
    assert "not reachable" in out and "127.0.0.1:1" in out, \
        f"the status line must name the host it probed: {out[:200]!r}"
    assert isinstance(launcher.docqa_daemon_get("/")[0], int)
finally:
    restore_all()
print("PASS banner_shows_ollama_status_text")

print("PASS daemon probe (never raises / honest statuses / hostile host battery)")
