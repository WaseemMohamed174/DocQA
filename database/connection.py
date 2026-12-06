# ============== [CONNECTION] ==============
# The single connection module: DATABASE_URL is parsed once here; every query goes
# through db()/tx() from this module (Database/01 section 5 - one module owns the
# engine/session). DocQA is a local single-user tool: ONE process-wide connection
# guarded by a re-entrant lock keeps every writer and reader on the SAME SQLite
# snapshot (per-call connections in a thread + async process can read stale WAL
# snapshots); an explicit `url` always gets its own dedicated connection instead.

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote

BUSY_TIMEOUT_MS = 5000
DEFAULT_DATABASE_URL = "sqlite:///database/app.db"

_shared_lock = threading.RLock()
_shared_conn: sqlite3.Connection | None = None
_shared_path: Path | None = None


def database_path(url: str | None = None) -> Path:
    """Resolve the sqlite file path from a DATABASE_URL (sqlite:///relative or absolute).
    Relative paths resolve against the PROJECT ROOT (database/ sits directly in it)."""
    raw = url or _env_database_url()
    if raw.startswith("sqlite:///"):
        raw_path = raw[len("sqlite:///"):]
    elif raw.startswith("sqlite://"):
        raw_path = raw[len("sqlite://"):]
    else:
        raw_path = raw
    path = Path(unquote(raw_path))
    if not path.is_absolute():
        path = Path(__file__).resolve().parent.parent / path
    return path


def _env_database_url() -> str:
    import os
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


def _apply_pragmas(conn: sqlite3.Connection) -> sqlite3.Connection:
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return conn


def connect(url: str | None = None) -> sqlite3.Connection:
    """A dedicated connection with the project's PRAGMAs (used by init/migrate/tests).
    Query code goes through db()/tx() - which share the process-wide connection."""
    path = database_path(url)
    path.parent.mkdir(parents=True, exist_ok=True)
    return _apply_pragmas(sqlite3.connect(path, timeout=BUSY_TIMEOUT_MS / 1000))


def _shared() -> sqlite3.Connection:
    global _shared_conn, _shared_path
    path = database_path()
    if _shared_conn is None or _shared_path != path:
        if _shared_conn is not None:
            _shared_conn.close()
        # check_same_thread=False: the RLock above serializes every use across the
        # async loop, the job thread and the heartbeat thread (local single-user tool).
        _shared_conn = _apply_pragmas(sqlite3.connect(
            path, timeout=BUSY_TIMEOUT_MS / 1000, check_same_thread=False))
        _shared_path = path
    return _shared_conn


@contextmanager
def db(url: str | None = None):
    """Query-scoped access: the shared connection under the lock (or a dedicated one
    when an explicit url is given). Reads see every committed write, always."""
    if url:
        conn = connect(url)
        try:
            yield conn
        finally:
            conn.close()
        return
    with _shared_lock:
        yield _shared()


@contextmanager
def tx(url: str | None = None):
    """One atomic unit of work: all writes commit together or none does."""
    if url:
        conn = connect(url)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return
    with _shared_lock:
        conn = _shared()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def utc_now() -> str:
    """UTC timestamp in ISO format (timestamps are stored in UTC, Database/01 section 2)."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
