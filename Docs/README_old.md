# DocQA v2.0.0 - LFM3 Engine

Turn your local documents into exam questions - offline.

DocQA reads PDF / DOCX / TXT / MD files (plus MARKDOWN / TEXT / RST / HTML / ODT; up to 500 MB, any page count), builds a hierarchical outline with the
**LFM3** model through **Ollama**, and generates exam questions (mcq, true_false,
short_answer, essay, fill_blank) per outline section. Everything is local: SQLite
(+ FTS5 full-text search) for storage, a threading job runner for background work,
and one dependency-free HTML file for the UI. No GGUF, no Qwen, no Qdrant, no Redis,
no Celery, no evidence check (v2.0.0 scope - see `Docs/PRD.md`).

## Quick start

```bash
python Launcher.py
```

The Launcher asks: device menu -> the **LFM3-only** model menu (`lfm3:1.7b`
recommended; typing any non-LFM3 name is rejected) -> download consent `[y/N]`
(default **N** - nothing downloads without explicit consent) -> host/port LAST
(Enter = `127.0.0.1:8000`) - then starts the worker + server and opens the browser.

Prerequisites: Python 3.10+, [Ollama](https://ollama.com) installed with an LFM3 tag
(`ollama pull lfm3:1.7b`). The banner shows the live Ollama status.

## Quick start (Arabic) | التشغيل السريع

```bash
python Launcher.py
```

المتطلبات: بايثون 3.10+ وبرنامج Ollama مثبت مع موديل LFM3 (`ollama pull lfm3:1.7b`).
اللانشر هيطلب منك: الجهاز -> اختيار موديل LFM3 (الافتراضي `lfm3:1.7b` — أي اسم غير
LFM3 مرفوض) -> إذن التنزيل `[y/N]` (الافتراضي N — مفيش أي تنزيل من غير موافقة صريحة)
-> أخيرًا الهوست والبورت (Enter = 127.0.0.1:8000) وبعدها يفتح المتصفح.

## Testing

```bash
python Test.py
```

Menu: `1` = the current Phaze's tests only (F00 first), `2` = ALL tests. The harness
bootstraps everything (venvs, Playwright) on its own. Core engine checks run first,
then functional + security suites on three parallel browsers (1440x900 / 820x1180 /
390x844). Results land in `tests/results.json` + `tests/stage-report.md` and the
screenshot gallery in `screenshots/`.

## Layout

```
Launcher.py   interactive terminal launcher (envs, menus, consent, banner, summary)
Test.py       the test harness (core SST + functional + security, 3 viewports)
database/     SQLite schema, queries, init, v3.0 migration (FTS5 + run_stats)
backend/      FastAPI: api / services / schemas / core / shared (LLM via ollama-python)
frontend/     one HTML file (vanilla, 5 tabs, 2 themes, AR/EN RTL, vendored fonts)
tests/        SST core engine checks (test_Fxx_*.py) + harness results
Docs/         PRD, WORKFLOW_UML_ERD, STYLE_GUIDE, ToDo_List (English)
```

Version v2.0.0, branch `lfm3-v3`. Docs are the source of truth - start at `Docs/PRD.md`.

## Changelog

### v2.0.0
- Launcher: ASCII banner + plain "Welcome to DocQA" shown once; "Keep this selection" starts immediately with zero prompts; quiet console (no access/INFO logs, uvicorn `--no-access-log`).
- Backend: monotonic weighted progress (`services/progress.py`), live thinking stream (`think=True` with per-host/model fallback), nullable `questions.thinking` column with a safe migration, `live.thinking` / `current_question_index` in `/api/jobs/{id}`.
- UI: no page scroll on any tab (lists scroll inside containers); redesigned Generate (one setup card + Generated questions card with progress, timer, tok/s, Cancel); model-loading banner that blocks Generate until ready; live "Thinking" card and "Show thinking" toggle; centered values, capitalized English labels, start-aligned search bars; one-screen Settings (card grid, sticky action bar, tooltips instead of raw keys); responsive Desktop / Tablet / Phone.
- Version strings changed to 2.0.0 everywhere user-facing (the SQLite `schema.version` marker is internal and unchanged).
