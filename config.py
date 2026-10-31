import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"


def _load_selection() -> dict:
    try:
        return json.loads((DATA_DIR / "selection.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


_SEL = _load_selection()
UPLOADS_DIR = DATA_DIR / "uploads"
QDRANT_DIR = DATA_DIR / "qdrant"
BROKER_DIR = DATA_DIR / "broker"
MODELS_DIR = DATA_DIR / "models"
LLM_DIR = MODELS_DIR / "llm"
LOGS_DIR = DATA_DIR / "logs"
DB_PATH = DATA_DIR / "app.db"

BROKER_IN = BROKER_DIR / "in"
BROKER_OUT = BROKER_DIR / "out"
BROKER_PROCESSED = BROKER_DIR / "processed"

_EMB = _SEL.get("embedder", {})
EMBEDDER_KEY = _EMB.get("key", "multilingual-e5-small")
EMBEDDER_REPO = _EMB.get("repo", "intfloat/multilingual-e5-small")
EMBEDDER_DIM = _EMB.get("dim", 384)
if EMBEDDER_KEY == "multilingual-e5-small" and (MODELS_DIR / "embedder" / "model.safetensors").exists():
    EMBEDDER_DIR = MODELS_DIR / "embedder"
else:
    EMBEDDER_DIR = MODELS_DIR / "embedder" / EMBEDDER_KEY

_LLM = _SEL.get("llm", {})
LLM_MODEL_NAME = _LLM.get("name", "Qwen2.5-0.5B-Instruct")
LLM_REPO = _LLM.get("repo", "Qwen/Qwen2.5-0.5B-Instruct-GGUF")
LLM_FILENAME = _LLM.get("filename", "qwen2.5-0.5b-instruct-q4_k_m.gguf")
LLM_PATH = LLM_DIR / LLM_FILENAME

CHUNK_SIZE = 1000
CHUNK_OVERLAP = 150
MIN_CHUNK_LEN = 80
MIN_EXTRACT_LEN = 50

PASSAGE_PREFIX = "passage: "
QUERY_PREFIX = "query: "
EMBED_BATCH = 16

COLLECTION_NAME = "chunks" if EMBEDDER_KEY == "multilingual-e5-small" else f"chunks_{EMBEDDER_KEY.replace('-', '_')}"
TOP_K_SEARCH = 12

LLM_N_GPU_LAYERS = _LLM.get("n_gpu_layers", 0)
LLM_N_CTX = 3072
CPU_THREADS = max(2, (os.cpu_count() or 4) // 2)
LLM_N_BATCH = 256
LLM_CONTEXT_CHARS = 900
LLM_MAX_TOKENS = 300
LLM_MAX_TOKENS_BY_TYPE = {
    "mcq": 350, "true_false": 200, "short_answer": 250,
    "essay": 400, "fill_blank": 200,
}
LLM_TEMP = 0.3
LLM_RETRY = 1

CELERY_APP_NAME = "docqa"
CELERY_QUEUE = "docqa"
WORKER_HEARTBEAT_INTERVAL = 3
WORKER_STALE_THRESHOLD = 15

HOST = "127.0.0.1"
PORT = 8000

MAX_FILE_SIZE = 100 * 1024 * 1024
ALLOWED_EXTS = {".pdf", ".docx", ".txt", ".md"}

QUESTION_TYPES = ("mcq", "true_false", "short_answer", "essay", "fill_blank")

def broker_url() -> str:
    return f"filesystem://{BROKER_DIR}"

def broker_transport_options() -> dict:
    return {
        "data_folder_in": str(BROKER_OUT),
        "data_folder_out": str(BROKER_OUT),
        "data_folder_processed": str(BROKER_PROCESSED),
    }

def ensure_dirs():
    for d in (
        DATA_DIR, UPLOADS_DIR, QDRANT_DIR,
        BROKER_DIR, BROKER_IN, BROKER_OUT, BROKER_PROCESSED,
        MODELS_DIR, EMBEDDER_DIR, LLM_DIR, LOGS_DIR,
    ):
        d.mkdir(parents=True, exist_ok=True)
