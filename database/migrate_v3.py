# ============== [MIGRATION v3.0] ==============
# The one-shot v3.0 migration (PRD section 12, R7.Q26): rebuilds the legacy v2.0 tables
# without the removed columns (generation_runs.backend, questions.evidence_state,
# questions.grounded), creates run_stats + the FTS5 index, and deletes data/qdrant/
# (the whole vector stack is gone). Idempotent; --dry-run previews every action.

import argparse
import os
import shutil
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
if str(_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(_ROOT / "backend"))   # C24: the FTS upgrade normalizes via shared.text

from database import schema  # noqa: E402
from database.connection import connect, database_path  # noqa: E402
from database.init_db import ensure_chunks_fts_norm, ensure_questions_thinking  # noqa: E402

QDRANT_DIR = Path(__file__).resolve().parent.parent / "data" / "qdrant"

LEGACY_TABLES = {
    "documents": [
        "id", "filename", "ext", "size_bytes", "sha256", "stored_path",
        "pages", "chunk_count", "language", "status", "error", "created_at",
    ],
    "jobs": [
        "id", "kind", "document_id", "run_id", "status", "stage", "progress",
        "done_units", "total_units", "error", "created_at", "finished_at",
    ],
    "generation_runs": [
        "id", "document_id", "model", "sections", "types", "per_section",
        "language", "total_planned", "done", "skipped", "status", "created_at",
    ],
    "questions": [
        "id", "run_id", "section_id", "topic", "qtype", "question", "options",
        "answer", "source_chunk_id", "source_page", "created_at",
    ],
}

DROP_COLUMNS = {
    "generation_runs": ["backend"],
    "questions": ["evidence_state", "grounded"],
}


def table_columns(conn, table: str) -> list[str]:
    return [row["name"] for row in conn.execute(f"PRAGMA table_info({table})")]


def table_exists(conn, table: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


def rebuild_table(conn, table: str, actions: list[str]) -> None:
    """Rebuild without the removed columns (works on any SQLite, keeps the data)."""
    keep = [c for c in LEGACY_TABLES[table] if c in table_columns(conn, table)]
    columns = ", ".join(keep)
    conn.execute(f"ALTER TABLE {table} RENAME TO {table}_legacy_v2")
    conn.execute(getattr(schema, f"CREATE_{table.upper()}"))
    conn.execute(
        f"INSERT INTO {table} ({columns}) SELECT {columns} FROM {table}_legacy_v2"
    )
    conn.execute(f"DROP TABLE {table}_legacy_v2")
    actions.append(f"rebuilt {table} without: {', '.join(DROP_COLUMNS[table])}")


def migrate_database(conn, actions: list[str]) -> None:
    with conn:
        if table_exists(conn, "generation_runs"):
            present = [c for c in DROP_COLUMNS["generation_runs"] if c in table_columns(conn, "generation_runs")]
            if present:
                rebuild_table(conn, "generation_runs", actions)
        else:
            conn.execute(schema.CREATE_GENERATION_RUNS)
            actions.append("created generation_runs")
        if table_exists(conn, "questions"):
            present = [c for c in DROP_COLUMNS["questions"] if c in table_columns(conn, "questions")]
            if present:
                rebuild_table(conn, "questions", actions)
        else:
            conn.execute(schema.CREATE_QUESTIONS)
            actions.append("created questions")
        if not table_exists(conn, "run_stats"):
            conn.execute(schema.CREATE_RUN_STATS)
            actions.append("created run_stats")
        for statement in schema.ALL_STATEMENTS:
            conn.execute(statement)
        actions.append("ensured schema v3.0 (FTS5 + triggers + indexes)")
        actions.extend(ensure_questions_thinking(conn))
        actions.extend(ensure_chunks_fts_norm(conn))   # C24: text_norm + au trigger + rebuild


def remove_qdrant(dry_run: bool, actions: list[str]) -> None:
    if not QDRANT_DIR.exists():
        actions.append("data/qdrant already absent")
        return
    if dry_run:
        size = sum(f.stat().st_size for f in QDRANT_DIR.rglob("*") if f.is_file())
        actions.append(f"DRY-RUN would delete data/qdrant ({size / 1024 / 1024:.1f} MB)")
        return
    shutil.rmtree(QDRANT_DIR)
    actions.append("deleted data/qdrant")


def migrate(db_url: str | None, dry_run: bool) -> list[str]:
    actions: list[str] = []
    path = database_path(db_url)
    actions.append(f"database file: {path}")
    if not path.is_file():
        actions.append("database file does not exist yet - nothing to migrate")
        remove_qdrant(dry_run, actions)
        return actions
    conn = connect(db_url)
    try:
        migrate_database(conn, actions)
    finally:
        conn.close()
    remove_qdrant(dry_run, actions)
    return actions


def main() -> int:
    parser = argparse.ArgumentParser(description="DocQA v3.0 one-shot migration (R7.Q26)")
    parser.add_argument("--dry-run", action="store_true", help="preview every action, change nothing")
    parser.add_argument("--db", default=os.environ.get("DATABASE_URL"), help="DATABASE_URL override")
    args = parser.parse_args()
    actions = migrate(args.db, args.dry_run)
    print("DocQA v3.0 migration" + (" (dry-run)" if args.dry_run else "") + ":")
    for action in actions:
        print(f"  - {action}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
