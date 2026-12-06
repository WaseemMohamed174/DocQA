# ============== [CONSTANTS] ==============
# Every named value in the project lives here once (CleanCode 3.5). No magic numbers.

import os

# ------------------------------------------------------------------ upload limits
# The four core types plus close siblings that need NO new dependency (plain-text
# variants, HTML via the stdlib parser, ODT = a zip of XML like DOCX).
ALLOWED_EXTENSIONS = (".pdf", ".docx", ".txt", ".md",
                      ".markdown", ".text", ".rst", ".html", ".htm", ".odt")
MAX_UPLOAD_MB = 500
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024   # FR-34: 500 MB cap (was 20 MB)

# ------------------------------------------------------------------ generation limits (FR-14)
MAX_SECTIONS = 10
MAX_PER_SECTION = 5
DEFAULT_PER_SECTION = 1

# ------------------------------------------------------------------ question types (R7.Q23)
QUESTION_TYPES = ("mcq", "true_false", "short_answer", "essay", "fill_blank")

# ------------------------------------------------------------------ pipeline stages (R7.Q24)
STAGE_EXTRACT = "extract"
STAGE_OUTLINE = "outline"
STAGE_GENERATE = "generate"
PIPELINE_STAGES = (STAGE_EXTRACT, STAGE_OUTLINE, STAGE_GENERATE)

# ------------------------------------------------------------------ entity states (WORKFLOW section 6)
JOB_STATUSES = ("queued", "running", "done", "failed", "cancelled")
DOCUMENT_STATUSES = ("uploaded", "processing", "outline_ready", "ready", "failed", "deleting")
RUN_STATUSES = ("queued", "running", "done", "failed", "cancelled")
WORKER_STATES = ("starting", "ready", "reloading", "error")   # C21: error = the client rebuild failed

# ------------------------------------------------------------------ languages
LANGUAGE_AUTO = "auto"
LANGUAGE_AR = "ar"
LANGUAGE_EN = "en"
RUN_LANGUAGES = (LANGUAGE_AUTO, LANGUAGE_AR, LANGUAGE_EN)

# ------------------------------------------------------------------ jobs / worker
HEARTBEAT_INTERVAL_S = 5
HEARTBEAT_STALE_S = 15
RELOAD_TICK_S = 0.5
RELOAD_STALE_S = 30   # C21: a 'reloading' heartbeat older than this is a crash leftover
WS_PUSH_INTERVAL_S = 0.5
CANCEL_CHECK_INTERVAL_S = 2.0

# ------------------------------------------------------------------ LLM (FR-01..FR-06)
DEFAULT_MODEL = "lfm3:1.7b"
LFM3_MODEL_PREFIX = "lfm3"
# C29: the ONE lfm3 tag regex - the read guard (core/config.py), the write guard
# (services/ai/clients.validate_lfm3_tag) and the migrate decision all share it, so
# the readers and the writers of selection.json can never disagree on what is valid.
LFM3_TAG_PATTERN = r"lfm3[a-zA-Z0-9._:\-]{0,60}"
DEFAULT_NUM_CTX = 4096
DEFAULT_OLLAMA_HOST = "127.0.0.1:11434"


def default_ollama_host() -> str:
    """FR-05: the daemon address the CLIENT and the model.ollama_host REGISTRY DEFAULT
    both use. C23: the OLLAMA_HOST env var (written by the Launcher into .env) wins over
    the constant, and it is read AT CALL TIME - a changed env never needs a restart.
    This is the ONE sanctioned os.environ read in the backend (core/config.py owns the
    rest). Full precedence: stored Settings value > OLLAMA_HOST env > the constant."""
    return os.environ.get("OLLAMA_HOST") or DEFAULT_OLLAMA_HOST


LLM_TIMEOUT_S = 300            # the per-call HTTP timeout the client actually uses
OLLAMA_PROBE_TIMEOUT_S = 3     # list/health probes must fail FAST (settings tab + badge never wait 120 s)
LLM_SUMMARY_MAX_TOKENS = 200   # chunk summaries are 2-3 sentences - not essays
LLM_MAX_TOKENS_PER_QUESTION = 300   # mcq/true_false/fill_blank/short_answer fit here
LLM_MAX_TOKENS_ESSAY = 512     # essay answers are the long ones
LLM_THINK_EXTRA_TOKENS = 1024   # extra num_predict (and the thinking cap) when think=True: the reasoning gets this much room before the JSON budget starts
LLM_OUTLINE_MAX_TOKENS = 1024

# ------------------------------------------------------------------ storage
UPLOADS_DIR_NAME = "data/uploads"
SELECTION_FILE_NAME = "selection.json"
DOC_STRUCTURE_PREFIX = "doc_structure:"

# ------------------------------------------------------------------ FTS5 search (FR-28, C24)
FTS_LIMIT_DEFAULT = 10        # chunks_fts_search's default page size
FTS_LIMIT_MIN = 1             # chunks_fts_search clamps limit into [FTS_LIMIT_MIN, FTS_LIMIT_MAX]
FTS_LIMIT_MAX = 50
FTS_QUERY_MAX_CHARS = 500     # longer queries are truncated, never an error

# ------------------------------------------------------------------ app_state keys (WORKFLOW section 7)
SETTINGS_PREFIX = "settings."
WORKER_STATE_KEY = "worker"
UI_THEME_KEY = "ui.theme"
UI_LANGUAGE_KEY = "ui.language"
SCHEMA_VERSION_KEY = "schema.version"

# ------------------------------------------------------------------ HTTP envelope codes
CODE_NOT_FOUND = "NOT_FOUND"
CODE_CONFLICT = "CONFLICT"
CODE_VALIDATION = "VALIDATION"
CODE_BAD_REQUEST = "BAD_REQUEST"
CODE_MODEL_REJECTED = "MODEL_REJECTED"
CODE_MODEL_NOT_INSTALLED = "MODEL_NOT_INSTALLED"   # C17 (1.2)
CODE_LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
CODE_INTERNAL = "INTERNAL"
