# ============== [CONFIG] ==============
# Typed settings read ONCE from the environment (Backend/02 section 4); the Launcher
# writes .env. C23: the ONE other sanctioned os.environ read is shared.constants.
# default_ollama_host() - it must be evaluated at call time (FR-05 precedence).

import json
import os
import re
from pathlib import Path

from pydantic_settings import BaseSettings

ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    database_url: str = f"sqlite:///{ROOT / 'database' / 'app.db'}"
    ollama_host: str = "127.0.0.1:11434"

    class Config:
        env_file = ".env"
        extra = "ignore"


_config = Settings()

# The model lives in root selection.json (FR-11: {"model": "lfm3:1.7b"} only).
SELECTION_FILE = ROOT / "selection.json"


def _valid_tag(model) -> bool:
    """C29 (E2): the READ guard - exactly the write guard's regex (shared.constants
    LFM3_TAG_PATTERN, the same one clients.validate_lfm3_tag raises on). One pattern,
    no import cycle (core/config -> shared/constants only): the two readers of the
    same file can never disagree on what a valid tag is again."""
    from shared.constants import LFM3_TAG_PATTERN
    return isinstance(model, str) and bool(re.fullmatch(LFM3_TAG_PATTERN, model))


def load_selected_model() -> str:
    """C29 (E1): NEVER raises, NEVER writes - a hostile file (a non-dict root, a
    hostile model value, a truncated body, an unreadable path) is USER-STATE damage,
    never a crash: any non-dict root falls through to the default instead of an
    AttributeError (the old except (OSError, ValueError) never caught it), and only
    a valid lfm3 tag passes back (E2 - the old read returned any non-empty string,
    PROBE-proven). The default is announced, never guessed."""
    from shared.constants import DEFAULT_MODEL
    try:
        data = json.loads(SELECTION_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DEFAULT_MODEL
    if isinstance(data, dict):
        model = data.get("model")
        if _valid_tag(model):
            return model
    return DEFAULT_MODEL


def migrate_selection_file() -> str:
    """C29 (E3/D1): the REAL backend migration, called ONCE at startup. Collapses any
    legacy/hostile file to the exact {"model": <tag>} shape the Launcher and
    models_service._write_selection write (json.dumps(indent=2) + newline), keeping a
    VALID saved tag and defaulting everything else. Rules:
    - a MISSING file is never created (an absent choice is not a wrong choice);
    - an INTACT canonical file is never rewritten (bytes + mtime stay untouched);
    - the write is ATOMIC (temp in the same folder + os.replace) and a failure
      cleans the temp and re-raises (startup catches - the server keeps running);
    - the READ itself (load_selected_model) still never writes."""
    from shared.constants import DEFAULT_MODEL
    if not SELECTION_FILE.exists():
        return ""
    raw: bytes | None = None
    data = None
    try:
        raw = SELECTION_FILE.read_bytes()
        data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        raw, data = None, None   # unreadable/corrupt/hostile -> the default shape
    model = data.get("model") if isinstance(data, dict) else None
    target = model if _valid_tag(model) else DEFAULT_MODEL
    canonical = (json.dumps({"model": target}, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if raw == canonical:
        return target   # intact - an extra write would only churn the mtime
    tmp = SELECTION_FILE.with_name(SELECTION_FILE.name + ".tmp")
    try:
        tmp.write_bytes(canonical)
        os.replace(tmp, SELECTION_FILE)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)   # a failed replace never leaves torn state
        except OSError:
            pass
        raise
    return target


def get_config() -> Settings:
    return _config


def uploads_dir() -> Path:
    path = ROOT / "data" / "uploads"
    path.mkdir(parents=True, exist_ok=True)
    return path


def frontend_dir() -> Path:
    return ROOT / "frontend"


def project_root() -> Path:
    return ROOT


def env_database_url() -> str:
    return os.environ.get("DATABASE_URL") or _config.database_url
