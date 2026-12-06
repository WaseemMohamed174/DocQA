# ============== [LOGGING] ==============
# Services log through this module; print() inside service code is forbidden
# (Backend/00 section 5).
#
# v2: the console only shows WARNING and above (INFO goes to Logs/docqa-backend.log). The chatty third-party loggers (uvicorn access
# lines, httpx request lines, ollama) are silenced completely; the Launcher also writes the whole
# service output to its log file, so nothing is lost.

import logging
import logging.handlers
import os
from pathlib import Path

_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_NOISY = ("uvicorn", "uvicorn.access", "uvicorn.error", "httpx", "httpcore", "ollama")


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"docqa.{name}")


def silence_noisy_loggers() -> None:
    """Idempotent: safe to call again after a client rebuild (httpx/ollama re-create loggers state)."""
    for name in _NOISY:
        lg = logging.getLogger(name)
        lg.setLevel(logging.CRITICAL)
        lg.handlers.clear()
        lg.propagate = False
    logging.getLogger("uvicorn.access").disabled = True


LOG_FILE_NAME = "docqa-backend.log"
_FILE_HANDLER_TAG = "docqa-backend-file"


def log_file_path() -> Path:
    """Logs/docqa-backend.log: DOCQA_LOGS_DIR when the Launcher/test sets it, else <project>/Logs
    (the folder the Launcher bundles into the log zip)."""
    base = os.environ.get("DOCQA_LOGS_DIR")
    if base:
        return Path(base).expanduser() / LOG_FILE_NAME
    return Path(__file__).resolve().parent.parent.parent / "Logs" / LOG_FILE_NAME


def attach_file_log() -> Path | None:
    """The terminal only shows WARNING+, so the INFO detail (model load times, per-call timings,
    why a question was skipped) goes to its OWN file. Attached to the "docqa" logger only: the
    root logger / console level is untouched and the silenced third-party loggers stay silent.
    Idempotent; a read-only folder never stops the app."""
    docqa = logging.getLogger("docqa")
    for handler in docqa.handlers:
        if getattr(handler, "name", "") == _FILE_HANDLER_TAG:
            return Path(handler.baseFilename)
    try:
        path = log_file_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    except OSError:
        return None
    handler.name = _FILE_HANDLER_TAG
    handler.setLevel(logging.INFO)
    handler.setFormatter(logging.Formatter(_FORMAT))
    docqa.addHandler(handler)
    docqa.setLevel(logging.INFO)   # records still propagate to the root console handler (WARNING+)
    return path


def configure(level: int = logging.WARNING) -> None:
    logging.basicConfig(level=max(level, logging.WARNING), format=_FORMAT)
    silence_noisy_loggers()
    # the "docqa" logger is INFO (for the file) - the CONSOLE handler must still stop at WARNING
    for handler in logging.getLogger().handlers:
        if not isinstance(handler, logging.FileHandler):
            handler.setLevel(max(level, logging.WARNING))
    attach_file_log()
