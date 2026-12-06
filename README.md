<p align="center">
  <img src="assets/icon.png" alt="DocQA icon" width="160" height="160" />
</p>

<h1 align="center">DocQA</h1>

<p align="center"><strong>Turn your local documents into exam questions, fully offline.</strong></p>

---

## Project Description

DocQA reads your documents and writes exam questions from them, without sending anything to the cloud.

Upload a PDF, DOCX, TXT or MD file (plus Markdown, text, RST, HTML and ODT variants, up to 500 MB and any page count). DocQA splits it into chunks, builds a hierarchical outline with the **LFM3** model running locally through [Ollama](https://ollama.com), and then generates questions for every outline section in five types: multiple choice, true/false, short answer, essay and fill in the blank.

Everything stays on your machine:

- **Storage:** SQLite with FTS5 full-text search.
- **Background work:** a plain threading job runner with database polling. No Celery, no Redis.
- **Interface:** one dependency-free HTML file with five tabs (Generate, Question bank, Stats, Settings, History), dark and light themes, English and Arabic with right-to-left layout, and bundled fonts.
- **Model:** LFM3 only, served by Ollama. Nothing is downloaded unless you consent to it.

## Workflow

<p align="center">
  <img src="assets/docqa-workflow.gif" alt="Animated DocQA workflow: upload, ingest, outline, question generation and export" width="900" />
</p>

<p align="center">
  <a href="assets/docqa-workflow.html">Open the interactive diagram</a>
</p>

The pipeline runs in two phases:

1. **Ingest (no model involved).** The upload is validated (type, size, hash) and a background job extracts the text, splits it into numbered chunks, and indexes them in SQLite with FTS5. The document is then marked ready.
2. **Outline and questions.** When you start a run, the first generation for a document builds its outline from a sample of up to ten chunks. LFM3 then answers one request per section and question type. Every answer is validated, retried or salvaged, and stored together with the run statistics.

Finished runs appear in the question bank and can be exported as HTML or DOCX. Progress, tokens per second and UI frame rate update live while a run is going.

## Features

- Local-only generation with the LFM3 model through Ollama
- Outline-driven pipeline: extract, outline, generate
- Five question types per section
- Live Stats tab with UI FPS, tokens per second, counts and elapsed time
- Run history with per-run statistics and safe deletion
- Cancel a run at any time, with the document kept intact
- Export a run to HTML or DOCX
- Bilingual interface (English and Arabic) with dark and light themes
- Interactive launcher with device menu, model menu and download consent (default: no)

## Quick Start

Prerequisites: Python 3.10 or newer, and [Ollama](https://ollama.com) with an LFM3 tag installed:

```bash
ollama pull lfm3:1.7b
```

Then start the launcher:

```bash
python Launcher.py
```

The launcher asks for the device, the LFM3 model (`lfm3:1.7b` is recommended and any non-LFM3 name is rejected), download consent `[y/N]`, and finally the host and port (press Enter for `127.0.0.1:8000`). It then starts the worker and the server and opens your browser.

## Testing

```bash
python Test.py
```

Choose `1` to run only the current phase's tests, or `2` to run everything. The harness sets up its own virtual environments and Playwright, runs the core engine checks first, and then the functional and security suites on three browser viewports (1440x900, 820x1180 and 390x844). Results are written to `tests/results.json` and `tests/stage-report.md`.

## Project Layout

```
Launcher.py   interactive terminal launcher
Test.py       test harness (core, functional and security suites)
database/     SQLite schema, queries, init and migrations (FTS5, run stats)
backend/      FastAPI app: api, services, schemas, core, shared
frontend/     single HTML file UI with bundled fonts
tests/        core engine checks (test_Fxx_*.py)
Docs/         PRD, workflow and ERD, style guide, to-do list
assets/       project icon and workflow diagram
```

The documents in `Docs/` are the source of truth. Start with `Docs/PRD.md`.

## Version

Current release: v2.0.0. See [CHANGELOG.md](CHANGELOG.md) for the full history.
