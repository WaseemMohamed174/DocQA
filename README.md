<div align="center">

<img src="assets/banner.png" alt="DocQA - turn your local documents into exam questions, fully offline" width="100%">

**DocQA v2.0.0 — LFM3 Engine**

Turn your local documents into exam questions — fully offline.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Backend](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)
![Storage](https://img.shields.io/badge/Storage-SQLite%20%2B%20FTS5-4479A1?logo=sqlite&logoColor=white)
![LLM](https://img.shields.io/badge/LLM-Ollama%20%C2%B7%20LFM3-22d3ee)
![Mode](https://img.shields.io/badge/Mode-offline--first-34d399)
![Tests](https://img.shields.io/badge/Tests-pytest%20%2B%20Playwright-fbbf24?logo=pytest&logoColor=white)

</div>

---

## Overview

DocQA reads **PDF / DOCX / TXT / MD** files (plus MARKDOWN / TEXT / RST / HTML / ODT; up to **500 MB**, any page count), builds a **hierarchical outline** with the **LFM3** model through **Ollama**, and generates exam questions (**mcq**, **true_false**, **short_answer**, **essay**, **fill_blank**) per outline section.

Everything is local: **SQLite (+ FTS5 full-text search)** for storage with Arabic-normalized indexing, a **threading job runner** for background work, and **one dependency-free HTML file** for the UI. No GGUF, no Qwen, no Qdrant, no Redis, no Celery, no evidence check (v2.0.0 scope — see `Docs/PRD.md`).

**Highlights**

- **Fully offline, local-only by default** — binds to `127.0.0.1:8000`; nothing downloads without explicit consent `[y/N]`.
- **Outline-driven generation** — questions follow the document structure section by section, not random chunks.
- **Arabic-ready** — FTS5 index with diacritics folded and alef variants unified; AR / EN RTL interface, Western numerals.
- **Live run telemetry** — WebSocket `/ws/stats` (1 s polling fallback): tokens/sec, "Question X of N", elapsed time, live thinking stream.
- **Two themes, five tabs** — "Charcoal Cyan Depth" (dark, default) and "Warm Paper" (light); Generate / Question bank / Stats / Settings / History.
- **Bounded, validated pipeline** — upload allowlist + size cap + sha256 dedupe, parameterized SQL only, schema-validated model output with retry + skip counting.
- **Exports** — question banks as a styled HTML page or a DOCX with a header and question/answer table.

## Workflow

The animated pipeline below is the full journey of one document (authored frame-by-frame in the project's own "Charcoal Cyan Depth" theme, archify-style semantic colors: cyan = frontend, green = backend, violet = database, amber = model service):

<div align="center">
<img src="assets/workflow.gif" alt="DocQA animated pipeline: upload, extract, chunk + FTS5 index, outline, generate, live stats, export" width="100%">
</div>

| # | Stage | What happens |
|---|-------|--------------|
| 1 | **Launch** | `python Launcher.py` — device menu → LFM3-only model menu (`lfm3:1.7b` recommended) → download consent `[y/N]` → host/port (Enter = `127.0.0.1:8000`), then worker + server start and the browser opens. |
| 2 | **Upload** | Drop a file on the Generate tab → `POST /api/documents` → extension allowlist + 500 MB cap + sha256 duplicate detection. |
| 3 | **Extract & index** | Text and pages are extracted, split into chunks, and pushed into the **SQLite FTS5** index (`text_norm` is Arabic-normalized at insert time). |
| 4 | **Outline** | The LFM3 model summarizes long documents chunk-by-chunk and builds a **hierarchical outline** stored in `app_state` as `doc_structure:<doc_id>`. |
| 5 | **Generate** | Per outline section × question type × per-section count: LFM3 returns schema-validated JSON; invalid outputs are retried then skipped and counted. |
| 6 | **Live stats** | A threading job runner updates progress; the UI streams **tok/s, done/total, elapsed, stage and thinking** over the WebSocket. |
| 7 | **Export & manage** | Download the bank as HTML or DOCX; inspect run cards in History with cascading delete (questions + run_stats). |

### System context

```mermaid
flowchart LR
  U[Owner] --> T["Terminal: Launcher.py"]
  T --> A[FastAPI server]
  T --> JOB["threading.Thread job runner"]
  U --> B["Browser UI v2.0.0"]
  B --> A
  B <-.->|"WebSocket /ws/stats"| A
  A --> DB[("SQLite data/app.db")]
  JOB --> DB
  JOB --> OD["Ollama daemon lfm3:1.7b"]
  JOB --> FTS[("SQLite FTS5 document_chunks_fts")]
```

No Qdrant, no Redis, no Celery, no GGUF, no embedder. The complete UML sequences, state machines, ERD and API contract live in [`Docs/WORKFLOW_UML_ERD.md`](Docs/WORKFLOW_UML_ERD.md).

## Quick start

```bash
python Launcher.py
```

The Launcher asks: device menu -> the **LFM3-only** model menu (`lfm3:1.7b` recommended; typing any non-LFM3 name is rejected) -> download consent `[y/N]` (default **N** - nothing downloads without explicit consent) -> host/port LAST (Enter = `127.0.0.1:8000`) - then starts the worker + server and opens the browser.

Prerequisites: Python 3.10+, [Ollama](https://ollama.com) installed with an LFM3 tag (`ollama pull lfm3:1.7b`). The banner shows the live Ollama status.

## Testing

```bash
python Test.py
```

Menu: `1` = the current Phaze's tests only (F00 first), `2` = ALL tests. The harness bootstraps everything (venvs, Playwright) on its own. Core engine checks run first, then functional + security suites on three parallel browsers (1440x900 / 820x1180 / 390x844). Results land in `tests/results.json` + `tests/stage-report.md` and the screenshot gallery in `screenshots/`.

## Project layout

```
Launcher.py   interactive terminal launcher (envs, menus, consent, banner, summary)
Test.py       the test harness (core SST + functional + security, 3 viewports)
database/     SQLite schema, queries, init, v3.0 migration (FTS5 + run_stats)
backend/      FastAPI: api / services / schemas / core / shared (LLM via ollama-python)
frontend/     one HTML file (vanilla, 5 tabs, 2 themes, AR/EN RTL, vendored fonts)
tests/        SST core engine checks (test_Fxx_*.py) + harness results
Docs/         PRD, WORKFLOW_UML_ERD, STYLE_GUIDE, ToDo_List (English)
assets/       README media: banner (PNG + SVG source) and the animated workflow GIF
```

## Documentation

| File | Contents |
|------|----------|
| [`Docs/PRD.md`](Docs/PRD.md) | Product requirements — the source of truth for scope and decisions |
| [`Docs/WORKFLOW_UML_ERD.md`](Docs/WORKFLOW_UML_ERD.md) | Workflows, sequences, state machines, ERD, API contract |
| [`Docs/STYLE_GUIDE.md`](Docs/STYLE_GUIDE.md) | Every visual token — themes, contrast, motion, terminal banner |
| [`Docs/ToDo_List.md`](Docs/ToDo_List.md) | Task board |
| [`CHANGELOG.md`](CHANGELOG.md) | Release history |

Version v2.0.0, branch `lfm3-v3`. Docs are the source of truth - start at `Docs/PRD.md`.

## Changelog

### v2.0.0
- Launcher: ASCII banner + plain "Welcome to DocQA" shown once; "Keep this selection" starts immediately with zero prompts; quiet console (no access/INFO logs, uvicorn `--no-access-log`).
- Backend: monotonic weighted progress (`services/progress.py`), live thinking stream (`think=True` with per-host/model fallback), nullable `questions.thinking` column with a safe migration, `live.thinking` / `current_question_index` in `/api/jobs/{id}`.
- UI: no page scroll on any tab (lists scroll inside containers); redesigned Generate (one setup card + Generated questions card with progress, timer, tok/s, Cancel); model-loading banner that blocks Generate until ready; live "Thinking" card and "Show thinking" toggle; centered values, capitalized English labels, start-aligned search bars; one-screen Settings (card grid, sticky action bar, tooltips instead of raw keys); responsive Desktop / Tablet / Phone.
- Version strings changed to 2.0.0 everywhere user-facing (the SQLite `schema.version` marker is internal and unchanged).
