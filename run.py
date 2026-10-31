#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
VENV_DIR = BASE_DIR / ".venv"
VENV_PY = VENV_DIR / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
LOGS_DIR = BASE_DIR / "data" / "logs"

DEPS_BASE = [
    "fastapi",
    "uvicorn",
    "python-multipart",
    "celery",
    "qdrant-client>=1.10",
    "sentence-transformers",
    "huggingface_hub",
    "pymupdf",
    "python-docx",
    "psutil",
]
TORCH_INDEX = "https://download.pytorch.org/whl/cpu"
LLAMA_CPP_CPU_INDEX = "https://abetlen.github.io/llama-cpp-python/whl/cpu"
LLAMA_CPP_CUDA_INDEX = "https://abetlen.github.io/llama-cpp-python/whl/{tag}"
DEPS_STATE = BASE_DIR / "data" / "deps.json"


def log(msg: str) -> None:
    print(f"[docqa] {msg}", flush=True)


def in_venv() -> bool:
    return sys.executable == str(VENV_PY) or str(VENV_DIR) in sys.prefix


def ensure_venv() -> None:
    if in_venv():
        return
    if not VENV_PY.exists():
        log(f"Creating venv in {VENV_DIR} ...")
        subprocess.check_call([sys.executable, "-m", "venv", str(VENV_DIR)])
    pip = [str(VENV_PY), "-m", "pip"]
    subprocess.check_call(pip + ["install", "--upgrade", "pip", "wheel", "setuptools"])
    subprocess.check_call(pip + ["install", "psutil", "huggingface_hub"])
    os.execv(str(VENV_PY), [str(VENV_PY), __file__] + sys.argv[1:])


def _read_deps_state() -> dict:
    try:
        return json.loads(DEPS_STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def install_deps(selection: dict) -> None:
    want = {"device": selection.get("device", "cpu"),
            "cuda_tag": selection.get("cuda_tag")}
    have = _read_deps_state()
    if have == want:
        log(f"Dependencies ready ({want['device'].upper()})")
        return

    pip = [str(VENV_PY), "-m", "pip"]
    first_time = not have
    log(f"Installing dependencies for {want['device'].upper()} mode "
        "(this may take a few minutes)...")

    if first_time:
        subprocess.check_call(pip + ["install", "torch", "--index-url", TORCH_INDEX])
    else:
        subprocess.call(pip + ["uninstall", "-y", "llama-cpp-python"])

    if want["device"] == "gpu":
        index = LLAMA_CPP_CUDA_INDEX.format(tag=want["cuda_tag"])
        cmd = pip + ["install", "llama-cpp-python", "--only-binary=llama-cpp-python",
                     "--extra-index-url", index]
    else:
        cmd = pip + ["install", "llama-cpp-python", "--prefer-binary",
                     "--extra-index-url", LLAMA_CPP_CPU_INDEX]
    try:
        subprocess.check_call(cmd)
    except subprocess.CalledProcessError:
        if want["device"] == "gpu":
            log("No prebuilt llama-cpp-python wheel available for your GPU "
                f"({want['cuda_tag']}). Run again and choose CPU.")
        raise SystemExit(1)

    if first_time:
        subprocess.check_call(pip + ["install"] + DEPS_BASE)
    DEPS_STATE.parent.mkdir(parents=True, exist_ok=True)
    DEPS_STATE.write_text(json.dumps(want), encoding="utf-8")
    log("Dependencies installed")


def ensure_models() -> None:
    import config
    if not (config.EMBEDDER_DIR / "model.safetensors").exists():
        log(f"Downloading embedder ({config.EMBEDDER_REPO}) -> {config.EMBEDDER_DIR} ...")
        log("  (only safetensors + tokenizer, about 470MB)")
        from huggingface_hub import snapshot_download
        snapshot_download(
            repo_id=config.EMBEDDER_REPO,
            local_dir=str(config.EMBEDDER_DIR),
            allow_patterns=[
                "model.safetensors",
                "config.json",
                "tokenizer.json",
                "tokenizer_config.json",
                "special_tokens_map.json",
                "vocab.txt",
                "sentence_bert_config.json",
                "modules.json",
                "1_Pooling/*",
                "*.txt",
            ],
            ignore_patterns=[
                "pytorch_model.bin",
                "onnx/*",
                "openvino/*",
                "tf_model.h5",
                "flax_model.msgpack",
                "*.gguf",
            ],
        )
    else:
        log("Embedder found")
    if not config.LLM_PATH.exists():
        log(f"Downloading {config.LLM_MODEL_NAME} ({config.LLM_REPO}/{config.LLM_FILENAME}) ...")
        from huggingface_hub import hf_hub_download
        hf_hub_download(
            repo_id=config.LLM_REPO,
            filename=config.LLM_FILENAME,
            local_dir=str(config.LLM_DIR),
        )
    else:
        log(f"{config.LLM_MODEL_NAME} found")


def clear_broker() -> None:
    import config
    for sub in (config.BROKER_IN, config.BROKER_OUT, config.BROKER_PROCESSED):
        if sub.exists():
            for entry in sub.iterdir():
                try:
                    if entry.is_dir():
                        shutil.rmtree(entry, ignore_errors=True)
                    else:
                        entry.unlink(missing_ok=True)
                except Exception:
                    pass


def start_worker(log_file) -> subprocess.Popen:
    env = os.environ.copy()
    env["CELERY_WORKER_RUNNING"] = "1"
    cmd = [
        str(VENV_PY), "-m", "celery", "-A", "worker", "worker",
        "-P", "solo", "-c", "1",
        "-Q", "docqa",
        "--loglevel=INFO",
    ]
    return subprocess.Popen(
        cmd, cwd=str(BASE_DIR), env=env,
        stdout=log_file, stderr=subprocess.STDOUT,
    )


def start_server(log_file) -> subprocess.Popen:
    import config
    cmd = [
        str(VENV_PY), "-m", "uvicorn",
        "server:app",
        "--host", config.HOST,
        "--port", str(config.PORT),
    ]
    return subprocess.Popen(
        cmd, cwd=str(BASE_DIR),
        stdout=log_file, stderr=subprocess.STDOUT,
    )


def main() -> None:
    ensure_venv()

    import config
    import db

    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

    config.ensure_dirs()
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    import importlib
    import model_selector
    selection = model_selector.choose_models()
    importlib.reload(config)
    config.ensure_dirs()
    if config.LLM_N_GPU_LAYERS == 0:
        os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")

    install_deps(selection)

    ensure_models()
    os.environ["HF_HUB_OFFLINE"] = "1"

    db.init()
    n = db.recover_stale()
    if n:
        log(f"recover_stale: {n} row(s) fixed")

    clear_broker()
    log("broker cleared")

    api_log = open(LOGS_DIR / "api.log", "w", encoding="utf-8")
    worker_log = open(LOGS_DIR / "worker.log", "w", encoding="utf-8")

    log("Starting Celery worker ...")
    w_proc = start_worker(worker_log)
    log("Starting FastAPI server ...")
    s_proc = start_server(api_log)

    time.sleep(1.5)
    url = f"http://{config.HOST}:{config.PORT}/"
    log(f"UI available at: {url}")
    try:
        webbrowser.open(url)
    except Exception:
        pass

    procs = [w_proc, s_proc]

    def shutdown(*_):
        log("Stopping processes ...")
        for p in procs:
            try:
                if p.poll() is None:
                    p.terminate()
            except Exception:
                pass
        time.sleep(2)
        for p in procs:
            try:
                if p.poll() is None:
                    p.kill()
            except Exception:
                pass
        for f in (api_log, worker_log):
            try: f.close()
            except Exception: pass
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    log("System running. Press Ctrl+C to stop.")
    try:
        while all(p.poll() is None for p in procs):
            time.sleep(1)
    except KeyboardInterrupt:
        shutdown()
    log("A process exited - shutting down ...")
    shutdown()


if __name__ == "__main__":
    main()
