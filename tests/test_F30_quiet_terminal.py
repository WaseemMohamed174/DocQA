# tests/test_F30_quiet_terminal.py
# CORE_FEATURE: F30
# CORE_RUNTIME: system
# CORE_TIMEOUT: 60
# CORE_TITLE: the terminal stays clean - access/INFO/httpx lines go to the log file only
"""v2 (clean terminal): (1) the uvicorn service command carries --no-access-log and
--log-level critical, (2) configure() raises the console to WARNING and silences uvicorn /
httpx / httpcore / ollama (even after they were configured and after a re-silence),
(3) the real Proc relay writes EVERY line to the log file but prints only errors."""
import importlib.util
import io
import logging
import os
import sys
import tempfile
import time
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

spec = importlib.util.spec_from_file_location("docqa_launcher_quiet", ROOT / "Launcher.py")
launcher = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = launcher
for _leaked in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL"):
    os.environ.pop(_leaked, None)
spec.loader.exec_module(launcher)

# (1) the service command
cmd = launcher.CONFIG["services"][0]["cmd"]
assert "--no-access-log" in cmd, f"uvicorn must run with --no-access-log: {cmd}"
assert cmd[cmd.index("--log-level") + 1] == "critical", f"uvicorn log level must be critical: {cmd}"

# (2) the logging contract
from core import logging as dlog  # noqa: E402

for name in dlog._NOISY:                                    # simulate libraries that configured themselves
    lg = logging.getLogger(name)
    lg.setLevel(logging.INFO)
    lg.addHandler(logging.StreamHandler())
    lg.propagate = True
os.environ["DOCQA_LOGS_DIR"] = tempfile.mkdtemp()   # the backend INFO file goes to a scratch folder
dlog.configure()
assert logging.getLogger().level >= logging.WARNING, "the console level must be WARNING or higher"
for h in logging.getLogger().handlers:   # the INFO detail lives in its OWN file, never on the console
    if not isinstance(h, logging.FileHandler):
        assert h.level >= logging.WARNING, "the console handler must stop at WARNING"
for name in dlog._NOISY:
    lg = logging.getLogger(name)
    assert lg.level >= logging.CRITICAL and not lg.handlers and lg.propagate is False, f"{name} not silenced"
logging.getLogger("httpx").setLevel(logging.INFO)            # a client rebuild may undo it ...
dlog.silence_noisy_loggers()                                  # ... the re-silence puts it back
assert logging.getLogger("httpx").level >= logging.CRITICAL

# (3) the relay: everything to the file, only errors on screen
noisy = ['INFO:     127.0.0.1:44812 - "GET /api/jobs/job_1 HTTP/1.1" 200 OK',
         '2026-12-06 08:22:15,662 INFO httpx: HTTP Request: GET http://127.0.0.1:11434/api/tags "HTTP/1.1 200 OK"',
         '2026-12-06 08:22:16,000 WARNING docqa.x: something minor']
shown = ["2026-12-06 08:22:17,000 ERROR docqa.main: boom", "Traceback (most recent call last):"]
for line in noisy:
    assert not launcher.should_show_line(line), f"must be hidden: {line}"
for line in shown:
    assert launcher.should_show_line(line), f"must be shown: {line}"

tmp = Path(tempfile.mkdtemp())
code = "import sys\n" + "".join(f"print({ln!r})\n" for ln in noisy + shown)
proc = launcher.Proc("api", [sys.executable, "-c", code], str(tmp), dict(os.environ), tmp / "service-api.log")
proc.stream = True
buf = io.StringIO()
with redirect_stdout(buf):
    proc.start()
    proc.p.wait(timeout=20)
    time.sleep(0.5)
out, logtext = buf.getvalue(), (tmp / "service-api.log").read_text(encoding="utf-8")
assert "GET /api/jobs" not in out and "httpx" not in out and "INFO" not in out, f"noise leaked to the terminal: {out!r}"
assert "boom" in out, "an ERROR line must still reach the terminal"
assert "GET /api/jobs" in logtext and "httpx" in logtext, "the log FILE must keep every line"
print("ok: F30 quiet terminal")
