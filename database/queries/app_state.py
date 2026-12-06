# ============== [APP_STATE QUERIES] ==============
# The key/value registry: settings.*, worker heartbeat, ui.theme, ui.language and
# doc_structure:<doc_id> (the outline storage, R7.Q10).

from database.connection import db, tx, utc_now


def app_state_get(key: str):
    with db() as conn:
        return conn.execute("SELECT value FROM app_state WHERE key = ?", (key,)).fetchone()


def app_state_set(key: str, value: str) -> None:
    with tx() as conn:
        conn.execute(
            "INSERT INTO app_state(key, value, updated_at) VALUES(?, ?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (key, value, utc_now()),
        )


def app_state_delete(key: str) -> bool:
    with tx() as conn:
        cursor = conn.execute("DELETE FROM app_state WHERE key = ?", (key,))
        return cursor.rowcount > 0


def app_state_delete_many(keys: list[str]) -> int:
    """Delete MANY keys in ONE transaction (B8): a failure rolls the whole reset back,
    never a half-reset registry."""
    if not keys:
        return 0
    with tx() as conn:
        total = 0
        for key in keys:
            total += conn.execute("DELETE FROM app_state WHERE key = ?", (key,)).rowcount
        return total


def app_state_list(prefix: str = "") -> dict:
    with db() as conn:
        if prefix:
            rows = conn.execute(
                "SELECT * FROM app_state WHERE key LIKE ? ORDER BY key",
                (f"{prefix}%",),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM app_state ORDER BY key").fetchall()
        return {"items": rows, "total": len(rows)}
