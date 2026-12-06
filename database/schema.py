# ============== [SCHEMA] ==============
# Mirrors Docs/WORKFLOW_UML_ERD.md section 7 exactly (plural snake_case, id + created_at,
# FKs cascade on delete, indexes on every FK and filtered column).
# SQLite with the FTS5 full-text index (FR-28); no Qdrant, no Redis, no Celery (R7).

CREATE_DOCUMENTS = """
CREATE TABLE IF NOT EXISTS documents (
    id          TEXT PRIMARY KEY,
    filename    TEXT NOT NULL,
    ext         TEXT NOT NULL,
    size_bytes  INTEGER NOT NULL,
    sha256      TEXT NOT NULL UNIQUE,
    stored_path TEXT NOT NULL,
    pages       INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    language    TEXT NOT NULL DEFAULT 'en',
    status      TEXT NOT NULL DEFAULT 'uploaded',
    error       TEXT,
    created_at  TEXT NOT NULL
)
"""

CREATE_DOCUMENT_CHUNKS = """
CREATE TABLE IF NOT EXISTS document_chunks (
    id            INTEGER PRIMARY KEY,
    document_id   TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    seq           INTEGER NOT NULL,
    text          TEXT NOT NULL,
    section_title TEXT,
    page          INTEGER,
    created_at    TEXT NOT NULL,
    text_norm     TEXT
)
"""

# C24 (F05): the FTS index runs over text_norm (the normalized Arabic search form
# computed in Python at insert time) instead of the raw text - document_chunks.text
# keeps the ORIGINAL characters for display and evidence. On existing databases the
# init_db.ensure_chunks_fts_norm() migration adds the column, backfills it and
# rebuilds this index (init_db runs at every launch, so old v3.0 files upgrade
# in place). The section_title column stays indexed as written (its exact tokens).
CREATE_DOCUMENT_CHUNKS_FTS = """
CREATE VIRTUAL TABLE IF NOT EXISTS document_chunks_fts USING fts5(
    text_norm,
    section_title,
    content='document_chunks',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
)
"""

# C24: COALESCE(text_norm, text) indexes the normalized form when the row carries
# one (every app insert does, via chunks_replace_for_document) and falls back to the
# raw text for hand-written rows without the column - their exact tokens stay
# searchable exactly as before. The delete trigger must hand back the SAME value
# that was indexed, so it coalesces identically.
FTS_SYNC_TRIGGERS = (
    """
    CREATE TRIGGER IF NOT EXISTS document_chunks_ai AFTER INSERT ON document_chunks BEGIN
        INSERT INTO document_chunks_fts(rowid, text_norm, section_title)
        VALUES (new.id, COALESCE(new.text_norm, new.text), new.section_title);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS document_chunks_ad AFTER DELETE ON document_chunks BEGIN
        INSERT INTO document_chunks_fts(document_chunks_fts, rowid, text_norm, section_title)
        VALUES ('delete', old.id, COALESCE(old.text_norm, old.text), old.section_title);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS document_chunks_au AFTER UPDATE ON document_chunks BEGIN
        INSERT INTO document_chunks_fts(document_chunks_fts, rowid, text_norm, section_title)
        VALUES ('delete', old.id, COALESCE(old.text_norm, old.text), old.section_title);
        INSERT INTO document_chunks_fts(rowid, text_norm, section_title)
        VALUES (new.id, COALESCE(new.text_norm, new.text), new.section_title);
    END
    """,
)

CREATE_JOBS = """
CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    document_id TEXT REFERENCES documents(id) ON DELETE CASCADE,
    run_id      TEXT REFERENCES generation_runs(id) ON DELETE CASCADE,
    status      TEXT NOT NULL DEFAULT 'queued',
    stage       TEXT,
    progress    INTEGER NOT NULL DEFAULT 0,
    done_units  INTEGER NOT NULL DEFAULT 0,
    total_units INTEGER NOT NULL DEFAULT 0,
    error       TEXT,
    created_at  TEXT NOT NULL,
    finished_at TEXT
)
"""

CREATE_GENERATION_RUNS = """
CREATE TABLE IF NOT EXISTS generation_runs (
    id            TEXT PRIMARY KEY,
    document_id   TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    model         TEXT NOT NULL,
    sections      TEXT NOT NULL DEFAULT '[]',
    types         TEXT NOT NULL DEFAULT '[]',
    per_section   INTEGER NOT NULL DEFAULT 1,
    language      TEXT NOT NULL DEFAULT 'auto',
    total_planned INTEGER NOT NULL DEFAULT 0,
    done          INTEGER NOT NULL DEFAULT 0,
    skipped       INTEGER NOT NULL DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'queued',
    created_at    TEXT NOT NULL
)
"""

CREATE_QUESTIONS = """
CREATE TABLE IF NOT EXISTS questions (
    id              INTEGER PRIMARY KEY,
    run_id          TEXT NOT NULL REFERENCES generation_runs(id) ON DELETE CASCADE,
    section_id      TEXT,
    topic           TEXT,
    qtype           TEXT NOT NULL,
    question        TEXT NOT NULL,
    options         TEXT,
    answer          TEXT NOT NULL,
    source_chunk_id INTEGER,
    source_page     INTEGER,
    created_at      TEXT NOT NULL,
    thinking        TEXT
)
"""

CREATE_RUN_STATS = """
CREATE TABLE IF NOT EXISTS run_stats (
    run_id             TEXT PRIMARY KEY REFERENCES generation_runs(id) ON DELETE CASCADE,
    tokens_generated   INTEGER NOT NULL DEFAULT 0,
    tokens_per_sec_avg REAL NOT NULL DEFAULT 0.0,
    duration_seconds   INTEGER NOT NULL DEFAULT 0,
    questions_generated INTEGER NOT NULL DEFAULT 0,
    questions_skipped  INTEGER NOT NULL DEFAULT 0,
    created_at         TEXT NOT NULL
)
"""

CREATE_APP_STATE = """
CREATE TABLE IF NOT EXISTS app_state (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""

INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_document_chunks_document ON document_chunks(document_id)",
    "CREATE INDEX IF NOT EXISTS idx_jobs_document ON jobs(document_id)",
    "CREATE INDEX IF NOT EXISTS idx_jobs_run ON jobs(run_id)",
    "CREATE INDEX IF NOT EXISTS idx_generation_runs_document ON generation_runs(document_id)",
    "CREATE INDEX IF NOT EXISTS idx_questions_run ON questions(run_id)",
)

ALL_STATEMENTS: tuple[str, ...] = (
    CREATE_DOCUMENTS,
    CREATE_DOCUMENT_CHUNKS,
    CREATE_DOCUMENT_CHUNKS_FTS,
    *FTS_SYNC_TRIGGERS,
    CREATE_JOBS,
    CREATE_GENERATION_RUNS,
    CREATE_QUESTIONS,
    CREATE_RUN_STATS,
    CREATE_APP_STATE,
    *INDEXES,
)


def fts5_supported(conn) -> bool:
    """Is the running SQLite build compiled with FTS5?"""
    try:
        conn.execute("CREATE VIRTUAL TABLE temp.fts5_probe USING fts5(x)")
        conn.execute("DROP TABLE temp.fts5_probe")
        return True
    except Exception:
        return False
