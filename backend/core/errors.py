# ============== [ERRORS] ==============
# Domain errors are typed and raised; ONE global handler (in main.py) translates them
# into the unified envelope {ok, data, error:{code, message}} (Backend/03 section 7).

import re

from shared.constants import (
    CODE_BAD_REQUEST,
    CODE_CONFLICT,
    CODE_INTERNAL,
    CODE_NOT_FOUND,
    CODE_VALIDATION,
)


class AppError(Exception):
    http_status = 400
    code = CODE_BAD_REQUEST

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.user_message = message
        if code:
            self.code = code


class NotFoundError(AppError):
    http_status = 404
    code = CODE_NOT_FOUND


class ConflictError(AppError):
    http_status = 409
    code = CODE_CONFLICT


class ValidationError(AppError):
    http_status = 400
    code = CODE_VALIDATION


class ModelRejectedError(AppError):
    http_status = 400
    code = "MODEL_REJECTED"


class ModelNotInstalledError(AppError):
    """C17 (1.2): the tag is a valid lfm3 name but the daemon does not have it. The app
    never pulls silently (FR-10 consent gate) - the message tells the owner what to run."""
    http_status = 400
    code = "MODEL_NOT_INSTALLED"


class LLMUnavailableError(AppError):
    """C23 (2d): the daemon is unreachable (connection refused / transport failure) or
    a generation call timed out. ONE clean line by construction - the host is part of
    the diagnosis, no path, no stack - and the retry layer reads .retryable: a timeout
    may be retried, a dead daemon never succeeds on retry and fails fast."""
    http_status = 503
    code = "LLM_UNAVAILABLE"

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


_PATHISH_RE = re.compile(r"(?:[A-Za-z]:\\|/)\S+")
_TRACEBACK_RE = re.compile(r"Traceback(?:\s*\(most recent call last\))?\s*:?", re.IGNORECASE)


def readable_error(exc: BaseException) -> str:
    """C17 (1.3): ONE sanitized line for the UI and the database - no file paths, no
    stack, no newlines, at most 200 chars. Falls back to the class name when the
    message is empty. This is what document.error / job.error store. C21: stack
    MARKERS inside a hostile message ("Traceback (most recent call last):") are
    scrubbed too - the marker itself is stack residue. C23: a TYPED AppError carries a
    message WE constructed (LLMUnavailableError's host must survive for diagnosis), so
    it is trusted after truncation; every other exception keeps the full scrub."""
    if isinstance(exc, AppError):
        text = " ".join(exc.user_message.split())[:200].strip()
        return text or exc.__class__.__name__
    text = " ".join(str(exc).split())
    text = _PATHISH_RE.sub("<path>", text)
    text = _TRACEBACK_RE.sub(" ", text)
    text = " ".join(text.split())   # re-collapse after the scrub
    text = text[:200].strip()
    return text or exc.__class__.__name__


def internal_error_message() -> str:
    return CODE_INTERNAL
