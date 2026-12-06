# ============== [STORAGE SERVICE] ==============
# Upload validation (Backend/02 section 7): extension allowlist + 500 MB cap (FR-34) +
# sha256 dedupe + client filename never trusted (Path(name).name, generated stored name).

import hashlib
from pathlib import Path

from core.config import uploads_dir
from core.errors import ValidationError
from database.queries import documents as documents_queries
from shared.constants import ALLOWED_EXTENSIONS, MAX_UPLOAD_BYTES, UPLOADS_DIR_NAME

LANGUAGE_AR = "ar"
LANGUAGE_EN = "en"
ARABIC_RANGE_START = 0x0600
ARABIC_RANGE_END = 0x06FF


def size_limit_error() -> ValidationError:
    """C30 (V1): the ONE size-limit rejection - the upload endpoint raises it early
    (declared Content-Length) and after the bounded read; validate_upload keeps it.
    The cap value itself stays in shared/constants.py (FR-34)."""
    return ValidationError(f"file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB (FR-34)")


def validate_upload(filename: str, size_bytes: int, content: bytes) -> tuple[str, str]:
    """Validate name/size/content. Returns (safe_filename, ext). Raises ValidationError."""
    safe_name = Path(filename).name
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError(
            f"unsupported file type '{ext or '(none)'}' - allowed: {', '.join(ALLOWED_EXTENSIONS)}"
        )
    if size_bytes > MAX_UPLOAD_BYTES:
        raise size_limit_error()
    if len(content) != size_bytes or not content:
        raise ValidationError("file content is empty or does not match the announced size")
    if not safe_name or safe_name.startswith("."):
        raise ValidationError("file name is not acceptable")
    return safe_name, ext


def store_upload(safe_name: str, content: bytes, ext: str, doc_id: str) -> Path:
    stored = stored_path_for(doc_id, ext)
    stored.write_bytes(content)
    return stored


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def detect_language(text: str) -> str:
    arabic = sum(1 for ch in text
                 if ARABIC_RANGE_START <= ord(ch) <= ARABIC_RANGE_END)
    return LANGUAGE_AR if arabic * 10 > len(text) else LANGUAGE_EN


def detect_language_preview(content: bytes) -> str:
    return detect_language(content[:20000].decode("utf-8", errors="replace"))


def stored_path_for(doc_id: str, ext: str) -> Path:
    return uploads_dir() / f"{doc_id}{ext}"


def find_duplicate(content: bytes):
    return documents_queries.documents_get_by_sha256(sha256_bytes(content))
