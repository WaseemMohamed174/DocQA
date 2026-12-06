# tests/test_F16_upload_bounded.py
# CORE_FEATURE: F16
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: the upload endpoint enforces the size cap (500 MB) BEFORE the body enters memory
"""C30 (V1) SST proof: an early DECLARED Content-Length check rejects an oversized
upload with ZERO bytes read, the bounded read pulls at most MAX_UPLOAD_BYTES + 1 bytes
before the same unified ValidationError (PROBE-proven gap: the old code read the WHOLE
21 MB file before validating - a 1 GB upload cost 1 GB of RAM), and a valid 1 KB file
still walks the full happy path (validate_upload -> dedupe -> insert -> spawn stub).
The cap (500 MB) lives in shared/constants.py (FR-34); this test lowers it to 1 MB in-process so it stays light. PROBE-labeled runs
only: the official result is the owner's Test.py run."""
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f16_upload.db"

from database.init_db import initialize  # noqa: E402

initialize()

from fastapi import Request  # noqa: E402
from starlette.datastructures import Headers  # noqa: E402

from backend.api import documents as documents_api  # noqa: E402
from core.errors import ValidationError  # noqa: E402
from services import storage_service  # noqa: E402
import shared.constants as _constants  # noqa: E402
from shared.constants import MAX_UPLOAD_BYTES as REAL_CAP  # noqa: E402

assert REAL_CAP == 500 * 1024 * 1024, f"the real cap must be 500 MB, got {REAL_CAP}"
# keep the probe light: lower the cap to 1 MB in every module that imported it by name
MAX_UPLOAD_BYTES = 1024 * 1024
for _module in (_constants, documents_api, storage_service):
    _module.MAX_UPLOAD_BYTES = MAX_UPLOAD_BYTES


class CountingFile:
    """A SpooledTemporaryFile stand-in that counts every byte the endpoint pulls."""

    def __init__(self, payload: bytes):
        self._payload = payload
        self.bytes_read = 0

    def read(self, size=-1):
        chunk = self._payload if size < 0 else self._payload[:size]
        self.bytes_read += len(chunk)
        return chunk


def fake_upload(payload: bytes):
    counter = CountingFile(payload)
    return SimpleNamespace(file=counter, filename="probe.txt"), counter


def fake_request(declared: int | None):
    raw = [] if declared is None else [(b"content-length", str(declared).encode())]
    raw.append((b"host", b"test"))
    return Request(scope={"type": "http", "http_version": "1.1", "method": "POST",
                          "scheme": "http", "path": "/api/documents",
                          "headers": Headers(raw=raw).raw})


# 1) a DECLARED Content-Length far over the cap is rejected BEFORE reading a byte
upload, counter = fake_upload(b"x")
try:
    documents_api.upload_document(fake_request(MAX_UPLOAD_BYTES + 10 * 1024 * 1024), upload)
    raise AssertionError("an oversized declared upload must be rejected")
except ValidationError as error:
    assert "larger than 1 MB" in str(error), f"the unified message must stay: {error}"
assert counter.bytes_read == 0, \
    f"the declared-size rejection must happen BEFORE the body is read, read {counter.bytes_read:,}"
print("PASS upload_declared_size_rejected_before_read")

# 2) a real 21 MB body is rejected after AT MOST MAX_UPLOAD_BYTES + 1 bytes
upload, counter = fake_upload(b"A" * (MAX_UPLOAD_BYTES + 1))
try:
    documents_api.upload_document(fake_request(None), upload)
    raise AssertionError("a 21 MB body must be rejected")
except ValidationError as error:
    assert "larger than 1 MB" in str(error), f"the unified message must stay: {error}"
assert counter.bytes_read <= MAX_UPLOAD_BYTES + 1, \
    (f"the read must be bounded at MAX_UPLOAD_BYTES + 1, pulled {counter.bytes_read:,} "
     "(the old code read the WHOLE file first)")
print("PASS upload_read_is_bounded")

# 3) a valid 1 KB file walks the full happy path (spawn stubbed - no threads here)
real_spawn = documents_api._spawn_ingest
real_uploads = storage_service.uploads_dir
documents_api._spawn_ingest = lambda *args, **kwargs: "job_stub"
storage_service.uploads_dir = lambda: Path(tempfile.mkdtemp())
try:
    upload, counter = fake_upload(b"hello world" * 90)
    response = documents_api.upload_document(fake_request(None), upload)
    assert response["ok"] is True and response["data"]["job_id"] == "job_stub", response
    assert response["data"]["message"] == "upload accepted", response
    assert counter.bytes_read == 990, f"a valid file is read fully: {counter.bytes_read}"
finally:
    documents_api._spawn_ingest = real_spawn
    storage_service.uploads_dir = real_uploads
print("PASS upload_read_is_bounded")
