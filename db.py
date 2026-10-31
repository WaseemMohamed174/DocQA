from __future__ import annotations

import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterable

import config

_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id          TEXT PRIMARY KEY,
    filename    TEXT NOT NULL,
    ext         TEXT NOT NULL,
    size_bytes  INTEGER NOT NULL,
    sha256      TEXT NOT NULL UNIQUE,
    stored_path TEXT NOT NULL,
    pages       INTEGER,
    chunk_count INTEGER,
    language    TEXT,
    status      TEXT NOT NULL DEFAULT 'uploaded',
    error       TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id            TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,           -- ingest | generate | delete
    document_id   TEXT NOT NULL,
    run_id        TEXT,
    status        TEXT NOT NULL DEFAULT 'queued',  -- queued|running|done|failed|cancelled
    stage         TEXT,
    progress      INTEGER NOT NULL DEFAULT 0,
    done_units    INTEGER NOT NULL DEFAULT 0,
    total_units   INTEGER NOT NULL DEFAULT 0,
    error         TEXT,
    created_at    TEXT NOT NULL,
    finished_at   TEXT,
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE,
    FOREIGN KEY (run_id)      REFERENCES generation_runs(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS generation_runs (
    id            TEXT PRIMARY KEY,
    document_id   TEXT NOT NULL,
    topics        TEXT NOT NULL,           -- JSON array
    types         TEXT NOT NULL,           -- JSON array
    per_combo     INTEGER NOT NULL,
    language      TEXT NOT NULL,           -- auto|ar|en
    total_planned INTEGER NOT NULL,
    done          INTEGER NOT NULL DEFAULT 0,
    skipped       INTEGER NOT NULL DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'queued',
    created_at    TEXT NOT NULL,
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS questions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          TEXT NOT NULL,
    topic           TEXT NOT NULL,
    qtype           TEXT NOT NULL,
    question        TEXT NOT NULL,
    options         TEXT,                  -- JSON array or NULL
    answer          TEXT,
    evidence        TEXT,
    grounded        INTEGER NOT NULL DEFAULT 0,  -- 0|1
    source_chunk_id TEXT,
    source_page     INTEGER,
    created_at      TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES generation_runs(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app_state (
    key        TEXT PRIMARY KEY,
    value      TEXT,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_document  ON jobs(document_id);
CREATE INDEX IF NOT EXISTS idx_jobs_run        ON jobs(run_id);
CREATE INDEX IF NOT EXISTS idx_runs_document   ON generation_runs(document_id);
CREATE INDEX IF NOT EXISTS idx_questions_run  ON questions(run_id);
"""


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def get_conn() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(
            config.DB_PATH,
            timeout=5.0,
            isolation_level="DEFERRED",
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")
        _local.conn = conn
    return conn


def init() -> None:
    conn = get_conn()
    conn.executescript(SCHEMA)
    conn.commit()


def new_id(prefix: str = "") -> str:
    return (prefix + uuid.uuid4().hex) if prefix else uuid.uuid4().hex


def insert_document(*, filename: str, ext: str, size_bytes: int,
                    sha256: str, stored_path: str) -> str:
    doc_id = new_id("doc_")
    conn = get_conn()
    conn.execute(
        """INSERT INTO documents
           (id, filename, ext, size_bytes, sha256, stored_path, status, created_at)
           VALUES (?,?,?,?,?,?, 'uploaded', ?)""",
        (doc_id, filename, ext, size_bytes, sha256, stored_path, now()),
    )
    conn.commit()
    return doc_id


def get_document(doc_id: str) -> dict | None:
    row = get_conn().execute(
        "SELECT * FROM documents WHERE id=?", (doc_id,)
    ).fetchone()
    return dict(row) if row else None


def get_document_by_sha(sha256: str) -> dict | None:
    row = get_conn().execute(
        "SELECT * FROM documents WHERE sha256=?", (sha256,)
    ).fetchone()
    return dict(row) if row else None


def list_documents() -> list[dict]:
    rows = get_conn().execute(
        "SELECT * FROM documents ORDER BY created_at DESC"
    ).fetchall()
    return [dict(r) for r in rows]


def update_document(doc_id: str, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    vals = list(fields.values()) + [doc_id]
    get_conn().execute(
        f"UPDATE documents SET {cols} WHERE id=?", vals
    ).connection.commit()


def delete_document_row(doc_id: str) -> None:
    conn = get_conn()
    conn.execute("DELETE FROM documents WHERE id=?", (doc_id,))
    conn.commit()


def insert_job(*, kind: str, document_id: str, run_id: str | None = None,
               total_units: int = 0) -> str:
    job_id = new_id("job_")
    conn = get_conn()
    conn.execute(
        """INSERT INTO jobs
           (id, kind, document_id, run_id, status, total_units, created_at)
           VALUES (?,?,?,?,'queued',?,?)""",
        (job_id, kind, document_id, run_id, total_units, now()),
    )
    conn.commit()
    return job_id


def get_job(job_id: str) -> dict | None:
    row = get_conn().execute(
        "SELECT * FROM jobs WHERE id=?", (job_id,)
    ).fetchone()
    return dict(row) if row else None


def update_job(job_id: str, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    vals = list(fields.values()) + [job_id]
    get_conn().execute(
        f"UPDATE jobs SET {cols} WHERE id=?", vals
    ).connection.commit()


def cancel_job(job_id: str) -> bool:
    conn = get_conn()
    cur = conn.execute(
        """UPDATE jobs SET status='cancelled', finished_at=?
           WHERE id=? AND status IN ('queued','running')""",
        (now(), job_id),
    )
    conn.commit()
    return cur.rowcount > 0


def job_cancelled(job_id: str) -> bool:
    row = get_conn().execute(
        "SELECT status FROM jobs WHERE id=?", (job_id,)
    ).fetchone()
    return bool(row and row["status"] == "cancelled")


def insert_run(*, document_id: str, topics: list[str], types: list[str],
               per_combo: int, language: str, total_planned: int) -> str:
    import json
    run_id = new_id("run_")
    conn = get_conn()
    conn.execute(
        """INSERT INTO generation_runs
           (id, document_id, topics, types, per_combo, language,
            total_planned, status, created_at)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (run_id, document_id, json.dumps(topics, ensure_ascii=False),
         json.dumps(types, ensure_ascii=False), per_combo, language,
         total_planned, "queued", now()),
    )
    conn.commit()
    return run_id


def get_run(run_id: str) -> dict | None:
    row = get_conn().execute(
        "SELECT * FROM generation_runs WHERE id=?", (run_id,)
    ).fetchone()
    return dict(row) if row else None


def list_runs(document_id: str | None = None) -> list[dict]:
    if document_id:
        rows = get_conn().execute(
            "SELECT * FROM generation_runs WHERE document_id=? ORDER BY created_at DESC",
            (document_id,),
        ).fetchall()
    else:
        rows = get_conn().execute(
            "SELECT * FROM generation_runs ORDER BY created_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def update_run(run_id: str, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    vals = list(fields.values()) + [run_id]
    get_conn().execute(
        f"UPDATE generation_runs SET {cols} WHERE id=?", vals
    ).connection.commit()


def delete_run(run_id: str) -> None:
    conn = get_conn()
    conn.execute("DELETE FROM generation_runs WHERE id=?", (run_id,))
    conn.commit()


def insert_question(*, run_id: str, topic: str, qtype: str, question: str,
                    options: list[str] | None, answer: str, evidence: str,
                    grounded: int, source_chunk_id: str,
                    source_page: int) -> int:
    import json
    conn = get_conn()
    cur = conn.execute(
        """INSERT INTO questions
           (run_id, topic, qtype, question, options, answer, evidence,
            grounded, source_chunk_id, source_page, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (run_id, topic, qtype, question,
         json.dumps(options, ensure_ascii=False) if options is not None else None,
         answer, evidence, grounded, source_chunk_id, source_page, now()),
    )
    conn.commit()
    return cur.lastrowid


def list_questions(run_id: str, after_id: int = 0) -> list[dict]:
    rows = get_conn().execute(
        """SELECT * FROM questions WHERE run_id=? AND id>? ORDER BY id""",
        (run_id, after_id),
    ).fetchall()
    return [dict(r) for r in rows]


def set_state(key: str, value: str) -> None:
    conn = get_conn()
    conn.execute(
        """INSERT INTO app_state(key, value, updated_at) VALUES(?,?,?)
           ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
        (key, value, now()),
    )
    conn.commit()


def get_state(key: str) -> dict | None:
    row = get_conn().execute(
        "SELECT * FROM app_state WHERE key=?", (key,)
    ).fetchone()
    return dict(row) if row else None


def recover_stale() -> int:
    conn = get_conn()
    ts = now()
    n = 0
    cur = conn.execute(
        """UPDATE jobs SET status='failed', error='interrupted by restart', finished_at=?
           WHERE status IN ('queued','running')""",
        (ts,),
    )
    n += cur.rowcount
    cur = conn.execute(
        """UPDATE documents SET status='failed', error='interrupted by restart'
           WHERE status='processing'"""
    )
    n += cur.rowcount
    conn.execute(
        """UPDATE generation_runs SET status='failed'
           WHERE status='queued' AND id NOT IN
                 (SELECT run_id FROM jobs WHERE kind='generate' AND status='done')"""
    )
    conn.commit()
    return n
