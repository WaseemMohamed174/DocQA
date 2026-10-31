<div align="center">

# 📄 DocQA v1

**Turn your documents into exam questions - fully local**

</div>

---

## 🚀 About

**DocQA v1** turns your documents (PDF, DOCX, TXT, MD) into exam questions automatically. Everything runs **locally on your machine**: no external API and no internet connection needed after the models are downloaded the first time.

### How it works

1. 📄 Upload a file from the web UI.
2. ✂️ The text is extracted, split into chunks, embedded, and stored in a vector database (Qdrant).
3. 🎯 Enter your topics (one per line), choose question types, count, and language.
4. 🔎 For each topic, a semantic search finds the most relevant chunks of the file.
5. 🤖 A local LLM (Qwen, GGUF format) writes the question, answer, and supporting evidence from the file text.
6. ✅ The evidence is checked against the source chunk. Questions without matching evidence are flagged with a ⚠ **No evidence** badge.
7. 📤 Export the quiz as an HTML file (questions only, or questions with answers).

| Feature | Details |
|---|---|
| 📚 Input formats | PDF, DOCX, TXT, MD |
| ❓ Question types | Multiple choice, True/False, Short answer, Essay, Fill in the blank |
| 🌍 Languages | Arabic, English, or Auto (follows the file language) |
| 🧠 Models | Qwen (GGUF) for generation, multilingual-e5 for embeddings |
| 🔒 Privacy | Files never leave your machine |

---

## ⚠️ Important: model quality

> [!WARNING]
> The quality of the generated questions depends **directly on the size of the model** you select at startup.

- 🔴 **Small models** (such as `Qwen2.5-0.5B` and `Qwen3.5-0.8B`) are weak. It is completely normal for them to produce:
  - Wrong, illogical, or duplicated questions.
  - Wrong answers, even when the evidence exists.
  - Incomplete options, or a correct answer that does not match the question.
  - Much weaker results in Arabic compared to English.
- 🟠 A smaller **embedding model** may retrieve chunks that do not fit the topic, so the question ends up far from what you asked.
- 🟡 The **⚠ No evidence** flag reduces the problem but does **not** guarantee correctness. Having evidence also does not mean the answer is right.
- 🟢 **Always review every question and answer yourself** before using them in a real exam.
- 💡 For better results, choose the largest model your machine can run comfortably (the tool recommends a suitable one) and use clear, specific topics.

---

## 📋 Requirements

- Python **3.10+**
- Internet connection on the **first run only** (installing packages and downloading models)
- Free disk space and RAM depending on the selected models (the base download is about 1.5 GB for the smallest choices and grows with larger models)
- An NVIDIA GPU is optional and speeds up the LLM. Without it everything runs on CPU.

---

## ▶️ Getting started

```bash
python run.py
```

That is all. The command does everything in order:

1. 📦 Creates a `.venv` and restarts itself from it (first run only).
2. 🖥️ Inspects your hardware (RAM / GPU / CPU cores) and shows selection menus in the terminal:
   - Device: CPU or GPU
   - Embedding model
   - LLM model (Qwen)

   Available options are numbered. Options that do not fit your machine are marked with `x` and cannot be selected. Press Enter to pick the recommended one.
3. 🔧 Installs the required packages for your choice (CPU / GPU).
4. ⬇️ Downloads any missing models.
5. 🗄️ Prepares the database and starts the **Celery worker** and the **FastAPI server**.
6. 🌐 Opens your browser at `http://127.0.0.1:8000/`

Press `Ctrl+C` to stop.

**Notes**

- `requirements.txt` is provided for reference. `run.py` installs packages automatically and picks the right `torch` and `llama-cpp-python` builds for your machine.
- To run without prompts (auto-select the recommended models), set the environment variable `DOCQA_AUTO=1`.
- The LLM is loaded on the first generation only, so the first generation can take longer.

---

## 🗂️ Project structure

```
.
├── run.py              # Entry point: venv + model selection + install + launch
├── model_selector.py   # Hardware detection and model selection menus (terminal UI)
├── config.py           # Constants, paths, and model settings
├── db.py               # SQLite layer (documents / jobs / runs / questions)
├── worker.py           # Celery worker, model loading, heartbeat
├── pipeline.py         # Extraction, chunking, embedding, Qdrant, question generation
├── server.py           # FastAPI + embedded web UI + HTML export
├── requirements.txt    # Package names
└── data/               # Created automatically at runtime
    ├── app.db          # SQLite database
    ├── selection.json  # Last model and device selection
    ├── deps.json       # Last install configuration (CPU/GPU)
    ├── uploads/        # Uploaded files
    ├── qdrant/         # Vector database
    ├── broker/         # Celery filesystem broker (in/out/processed)
    ├── models/         # Embedder and LLM (GGUF)
    └── logs/           # api.log and worker.log
```

---

## 🏗️ Architecture

```mermaid
flowchart LR
    A[Browser UI] -->|HTTP| B[FastAPI server]
    B -->|reads / writes| C[(SQLite)]
    B -->|.delay| D[Celery broker<br/>filesystem]
    D --> E[Celery worker]
    E --> F[Embedder]
    E --> G[(Qdrant)]
    E --> H[Local LLM]
    E -->|progress| C
    A -.->|polling| B
```

- **server.py** receives requests, writes to SQLite, and dispatches jobs to the worker.
- **worker.py** runs the heavy jobs (ingest, generate, delete), one at a time.
- **Communication**: Celery over a filesystem broker (no Redis). Progress is stored in SQLite and the browser polls it.

---

## 🛠️ Troubleshooting

- Logs are in `data/logs/api.log` and `data/logs/worker.log`.
- If the worker shows as **Stopped** in the UI, check `worker.log`.
- If model or device selection goes wrong, delete `data/selection.json` and `data/deps.json`, then run `python run.py` again.
