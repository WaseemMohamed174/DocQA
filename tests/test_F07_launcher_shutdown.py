# tests/test_F07_launcher_shutdown.py
# CORE_FEATURE: F07
# CORE_RUNTIME: system
# CORE_TIMEOUT: 120
# CORE_TITLE: shutdown kills the whole process group (no orphans) in time, signal handlers wired
"""C26 SST proof of the shutdown contract (L2) with the real Proc class - no server,
no psutil, cross-platform by construction (the checks go through Launcher's own
pid_alive): a service process that spawns a child of its own is stopped COMPLETELY
by Proc.stop() (POSIX: the service runs in its own session, so killpg reaches the
child; Windows: CREATE_NEW_PROCESS_GROUP + taskkill /T), stop() returns well before
timeout + margin, and _install_term_handlers wires SIGINT/SIGTERM to the orderly
shutdown path."""
import os
import signal
import sys
import tempfile
import time
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location("docqa_launcher_shutdown", ROOT / "Launcher.py")
launcher = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = launcher
# C29: the owner's saved bind answers / model are USER state, never test input.
# Popped BEFORE exec_module because _REAL_ENV = set(os.environ) is computed at
# import time - a leaked DOCQA_* would count as explicit and skip the questions.
for _leaked in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL"):
    os.environ.pop(_leaked, None)
spec.loader.exec_module(launcher)
launcher.init_paths()

tmp = Path(tempfile.mkdtemp())
pids_file = tmp / "child-pid.txt"

# the service: a python that starts a CHILD python (both must die on stop())
CHILD_SCRIPT = (
    "import subprocess, sys, time;"
    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)']);"
    "open(sys.argv[1], 'w').write(str(child.pid));"
    "sys.stdout.flush();"
    "time.sleep(120)"
)

proc = launcher.Proc(
    "sleeper", [sys.executable, "-c", CHILD_SCRIPT, str(pids_file)],
    cwd=str(tmp), env=dict(os.environ), log_path=tmp / "sleeper.log",
    restart="never", max_restarts=0, essential=False, health=None,
)
proc.start()
deadline = time.monotonic() + 10
while (not pids_file.exists()) and time.monotonic() < deadline:
    time.sleep(0.05)
assert pids_file.exists(), "the sleeper never reported its child pid"
parent_pid, child_pid = proc.pid, int(pids_file.read_text().strip())
assert launcher.pid_alive(parent_pid), "the service process is not alive after start"
assert launcher.pid_alive(child_pid), "the service's child is not alive after start"

started = time.monotonic()
proc.stop(timeout=8.0)
duration = time.monotonic() - started
assert proc.poll() is not None, "the service survived its own stop()"
assert proc.state == "dead", f"stop() must mark the proc dead, saw {proc.state}"
assert duration < 8.0 + 3.0, f"stop() took {duration:.1f}s - longer than timeout + margin"

deadline = time.monotonic() + 3
while launcher.pid_alive(child_pid) and time.monotonic() < deadline:
    time.sleep(0.05)
assert not launcher.pid_alive(child_pid), \
    "ORPHAN: the service's child survived Proc.stop() - the process group was not killed"
assert not launcher.pid_alive(parent_pid), "ORPHAN: the service itself survived stop()"
print("PASS launcher_shutdown_kills_process_group")

# the SIGINT/SIGTERM wiring: signals must reach the orderly shutdown path
saved_int = signal.getsignal(signal.SIGINT)
saved_term = signal.getsignal(signal.SIGTERM)
try:
    launcher._install_term_handlers()
    handler_int = signal.getsignal(signal.SIGINT)
    handler_term = signal.getsignal(signal.SIGTERM)
    assert handler_int != signal.SIG_DFL and handler_int != signal.default_int_handler, \
        "SIGINT is not wired to the shutdown path"
    assert handler_term != signal.SIG_DFL, "SIGTERM is not wired to the shutdown path"
finally:
    signal.signal(signal.SIGINT, saved_int)
    signal.signal(signal.SIGTERM, saved_term)
print("PASS launcher_signal_handlers_wired")

print("PASS launcher shutdown (full process group / in time / signals wired)")
