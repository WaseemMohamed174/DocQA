# PRD: DocQA v2.0.0

> The source of truth for requirements. Every user answer and every change is recorded here.
> This PRD documents a **modification** of the existing DocQA project (documents to exam
> questions, fully local). The decision log lives in section 13 (the Q&A Log, which keeps the
> owner's language) and in `Discussion/round-7-answers.txt`. Docs language is **English** (R5.Q10).

## 1. Overview
- Name / slug / tagline: **DocQA** (unchanged) - slug `docqa` - "Turn your local documents into exam questions - offline."
- The problem it solves: DocQA v2.0 carried a heavy stack (GGUF + Qwen models, Qdrant, multilingual-e5, Celery + Redis, an evidence check). v3.0 makes the LLM layer **LFM3-only via Ollama** (no GGUF, no Qwen, no free-text model names), **removes the vector/retrieval stack entirely**, replaces Celery/Redis with a FastAPI-triggered `threading.Thread` plus DB polling, turns generation into an **outline-driven pipeline** (extract, outline, per-section questions), and adds a **fifth Stats tab** (UI FPS + tokens/sec + counts + elapsed, live over WebSocket).
- Goals (measurable):
  1. Fresh start with Ollama installed and LFM3 missing: the user is told the default is `lfm3:1.7b`, and nothing downloads without explicit consent (R2.Q1, R5.Q6).
  2. Generation uses **only** `lfm3:1.7b` (or a newer LFM3 tag the owner types) through Ollama - no GGUF, no Qwen, no arbitrary model names (R7.Q1-Q5).
  3. The pipeline needs **only** SQLite (documents + FTS5 + app_state + run_stats) - zero Qdrant, zero Redis, zero Celery (R7.Q6, R7.Q12-Q13).
  4. A Stats tab shows **UI FPS + tokens/sec + total/done/remaining/elapsed**, persisted per run (R7.Q17-Q21, T1).
  5. Success criterion (R1.Q10): flexible with any machine, light and fast, runs LFM3; accuracy follows the model.
- Out of scope (governing, R7): GGUF path, Qwen models, free-text model entry, llama-cpp-python, multilingual-e5, Qdrant, Redis, Celery, evidence check (grounded / not_grounded / unchecked), Arabic quality measurement (removed in R1.Q7). Hardware/Device menus stay as-is (R1.Q6).

## 2. Audience and Personas
| Persona | Description | Goal | Key need |
|---|---|---|---|
| The Owner (primary) | Egyptian power user running DocQA locally on modest hardware, Arabic and English documents | Generate exam questions from his own PDF/DOCX files with LFM3 via Ollama by default | Full control: no silent downloads, terminal-first launch, editable settings, polished UI, live stats |
| Offline teacher | Teacher with no reliable internet | Prepare question banks from course material | 100% offline operation after initial setup; bundled fonts; LFM3-only |
| Low-end machine user | User on a CPU-only laptop | Use LFM3 quickly | Light dependencies (no llama-cpp, no torch, no Qdrant, no Redis), fast UI, clear progress and live stats |

## 3. Roles and Permissions
Single-user local tool. There is **no auth layer** (R4.Q10: no API key). The role is the local machine owner; anyone with network access to the chosen host/port can reach the UI, so the host question in the Launcher is the deliberate exposure control (`127.0.0.1` default means local only).

| Permission / action | Local user |
|---|---|
| Upload / delete documents | yes |
| Start / cancel generation runs | yes |
| Edit settings and reset defaults | yes |
| Open the Stats tab (live and historical) | yes |
| Delete a run (cascades to its questions and stats) | yes |
| Silent downloads of any kind | **forbidden** (R2.Q1 governing rule) |

Forbidden behaviors (governing):
- Nothing downloads without explicit consent (R2.Q1).
- No background/daemon mode - the owner launches `Launcher.py` in the terminal (R3.Q9).
- No non-LFM3 model selection anywhere in the UI or the Launcher (R7.Q1-Q3).

## 4. Functional Requirements
| ID | Description | Priority | Acceptance criterion | Phaze |
|---|---|---|---|---|
| FR-01 | One LLM interface `ask_json()` with **one real implementation** (`OllamaClient`) behind a factory (factory retained for test mocking). Callers in `pipeline.py` do not change ; **C23 (2026-12-03)**: transport failures raise the typed `LLMUnavailableError` (503 `LLM_UNAVAILABLE`, one clean line naming the host + `ollama serve`), which the retry wrappers treat like `ModelNotInstalledError` (fail fast); a think=False rejection is remembered PER (host, model) under a lock, matched STRICTLY (never a word-only match); a missing model is decided by the daemon's HTTP 404 first; the factory caches one client per (host, num_ctx, model), bounded and closed on eviction | Must | a known input returns valid question JSON through Ollama; a MockClient satisfies the same contract in tests | F04 |
| FR-02 | Default backend + model = **Ollama + `lfm3:1.7b`**, announced in the terminal banner and the header badge | Must | fresh start shows the default in banner and badge | F04, F08, F23 |
| FR-03 | Ollama transport = the official **ollama-python** library only (no raw HTTP) | Must | client module imports `ollama`; no `requests`/`httpx` call to the daemon | F04 |
| FR-04 | `num_ctx = 4096` on every Ollama request (setting `model.num_ctx`, default 4096) ; **C23 (2026-12-03)**: the REQUEST itself is pinned by the core test `ollama_client_request_shape` (num_ctx, num_predict = max_tokens, temperature, format only in json_mode, think=False, keep_alive) - not just object attributes | Must | observed request option equals 4096 | F04 |
| FR-05 | Ollama host from the `OLLAMA_HOST` env var with default `127.0.0.1:11434`, overridable in Settings ; **C23 (2026-12-03)**: the env var is read AT CALL TIME by `shared.constants.default_ollama_host()` (the ONE sanctioned os.environ read beside core/config) and feeds BOTH the client factory and the `model.ollama_host` registry default - precedence: stored Settings value > `OLLAMA_HOST` env > the constant; the Settings page shows the effective default and reset restores it, with no restart | Must | client connects to the configured host | F04 |
| FR-06 | Model selection is **LFM3-only**: a fixed LFM3 tag menu (`lfm3:1.7b` recommended, plus any newer LFM3 tags the Launcher detects via `ollama list`) and a guarded free-text entry that **rejects** any name not matching `lfm3*`. Enter = recommended | Must | typing `qwen:7b` is rejected with a clear message; typing `lfm3:3b` is accepted if installed | F09 |
| FR-07 | GGUF path removed: no `GGUFClient`, no `llama-cpp-python`, no Qwen entries, no source menu. `requirements.txt` contains no llama-cpp | Must | grep finds no `llama_cpp` or `GGUFClient`; the Launcher never installs llama-cpp | F04, F07 |
| FR-08 | No download without explicit consent - applies to Ollama pulls and the first-time model download; prompt `[y/N]`, default **N** | Must | automated probe: no network download starts without `y` | F10 |
| FR-09 | `Launcher.py` replaces `run.py` with the same venv/deps/shutdown behavior, plus: ASCII banner, version line `DocQA v2.0.0 - LFM3 Engine`, live Ollama status, end-of-run summary; `DOCQA_AUTO` is removed | Must | fresh clone then `python Launcher.py` runs the full interactive flow; grep finds no `DOCQA_AUTO` | F07, F08, F11 |
| FR-10 | host/port asked as the **last** Launcher question (Enter = `127.0.0.1:8000`) | Must | server binds to the entered values | F11 |
| FR-11 | `selection.json` stores `model` only (backend is implicitly Ollama; num_ctx lives in Settings). Migration from the old `{ backend, model }` file clears `backend` | Must | the file contains `{ "model": "lfm3:1.7b" }` after any switch or migration | F12 |
| FR-12 | Settings tab covers ALL mutable values in 5 groups (Generation / Chunking / Retrieval / Evidence / Model); the Model group exposes only `num_ctx`, `ollama_host` and the LFM3 tag. Retrieval and Evidence keys are kept only as compatibility keys (see ToDo open issue G3) | ; **C16 (2026-12-03)**: the model has ONE source of truth - selection.json, written atomically by models_service.apply_model for both /api/models/select and PUT /api/settings (model.name), with the app_state row as a mirror; PUT/reset report restart_required[] only when the effective value actually changed (no-op writes never start a reload); ollama_host is structurally validated (scheme/hostname/bracketed-IPv6/port 1-65535, no path/query/userinfo) and a non-loopback/private host is accepted but returns warnings:["data would leave this machine"]; per_section_default can never exceed max_per_section (both directions); evidence.enabled accepts only false; a corrupt stored value falls back to its default with invalid_stored_value:true and never 500s; reset deletes in ONE transaction; **C17 (2026-12-03)**: a syntactically valid lfm3 tag that the daemon does not have is REJECTED with 400 MODEL_NOT_INSTALLED and the message "model 'X' is not installed - run: ollama pull X" (FR-10: no silent pull); when the daemon is unreachable a valid tag is accepted with warnings:["could not verify the tag"]; ingest/generation failures store a sanitized ONE-LINE readable error (no paths, no stack, <= 200 chars) in document.error/job.error and a missing model keeps its typed error instead of a retried ValidationError ; **C19 (2026-12-03)**: the tab saves changed fields SEQUENTIALLY in a cross-field-safe order (max_per_section raised first, lowered last), every failed PUT renders its 400 message inline next to the field (role=alert) while the valid fields persist, server warnings[] persist as a line under the field, an empty/NaN number is blocked client-side, model.name is a select fed only from the INSTALLED daemon tags and evidence.enabled renders as a disabled compatibility key Must | every mutable `config.py` constant is editable and persists across restart | F01, F02 |
| FR-13 | Settings that need a restart show a warning naming the affected component and a progress bar until the reload finishes ; **C19 (2026-12-03)**: the banner names the affected component in the UI language with a real progressbar (role=progressbar + aria-valuenow) and reports polling failures instead of hanging ; **C21 (2026-12-03)**: a failed client rebuild stores a RECOVERABLE state=error (ONE sanitized line: no path, no stack, <= 200 chars; the last progress is kept and a new reload is allowed), a stale 'reloading' state left by a crash self-heals at startup and on read (RELOAD_STALE_S=30 -> "reload interrupted"), /api/settings/reload-status ADDS error + components without changing existing fields, fast sequential PUTs MERGE their components (union) into the running reload so no component is lost, and the banner shows the error (role=alert, EN/AR) with the progress hidden while Save stays usable | Must | changing a chunk setting triggers the warning and the progress bar; a forced rebuild failure shows the error state and a later save reloads normally | F03 |
| FR-14 | Generation limits become settings: **max sections (default 10)**, **max per_section (default 5)**, **per_section default (1)**. The UI and the server reject values above max. Sections replace topics in the outline-driven pipeline | Must | entering 11 sections is rejected with a clear message | F22 |
| FR-15 | Header model badge (LFM3-only) displays the current tag and the Ollama reachability dot; no dropdown switch to GGUF; changing the LFM3 tag triggers a worker reload with a progress bar | Must | badge shows `lfm3:1.7b`; switching to `lfm3:3b` shows a reload bar | F23 |
| FR-16 | History tab: one card per run (document, model, date, status, duration, question count, avg tokens/sec); clicking a card opens its questions in the bank; per-run delete with a confirm dialog cascading to its questions **and its run_stats row** | Must | delete removes the run, its questions and its stats from the DB | F18 |
| FR-17 | Bank filters: **question type + free-text search + document**. The evidence-state filter is removed | Must | each filter narrows the grid correctly, combinable | F17 |
| FR-18 | Removed (evidence check deleted in R7.T2) | - | - | - |
| FR-19 | Removed (evidence check deleted in R7.T2) | - | - | - |
| FR-20 | Export: HTML (existing behavior) + **DOCX** with a header (document + model + date) and a table of question / answer. **No evidence column** | Must | the DOCX opens with a valid table and no evidence column | F21 |
| FR-21 | UI v2.0.0: dark charcoal **gradient** theme (default) + light paper theme, toggle in Settings; **five** fixed tabs: Generate / Question bank / Stats / Settings / History | Must | theme toggle persists in `app_state`; five tabs present; Stats tab opens | F15 |
| FR-22 | Bilingual UI (Arabic + English) with correct RTL; **default English** | Must | language switch flips `dir` and all strings; default is EN | F15 |
| FR-23 | Home (Generate) tab: centered upload card (about 640px) + scattered "DocQA" watermark (12-18 copies, 3-6% opacity, varied size and rotation) + soft glow on primary elements + 150-200ms transitions | Must | visual review screenshots at 3 viewports | F16 |
| FR-24 | Bundled fonts (woff2, about 200KB total): **Cairo** for Arabic text + **JetBrains Mono** for numbers/code; zero external requests | Must | offline probe: no font CDN request | F15 |
| FR-25 | README in English + a short Arabic quick-start section; internal docs in English | Should | both sections present | F00, F30 |
| FR-26 | Test coverage spans every part: SST core tests per engine piece + functional + security pairs + 3 viewports, run by the owner via `Test.py` | Must | `Test.py` menu 2 is green on the owner's machine | F00-F30 |
| FR-27 | Git: branch `lfm3-v3`, structured commits, merge to `main` only after the owner's `Test.py` run is green; version **v3.0** | Must | branch exists; merge happens after green | F00, F30 |
| FR-28 | **Document storage**: extracted text is stored in SQLite; a **SQLite FTS5** virtual table provides full-text search over document chunks (C24: the index runs over `text_norm` - the Arabic search form computed by `normalize_arabic`: harakat/tatweel stripped, alef variants and alef maqsura unified; the stored `text` keeps the original characters). Search supports `match="all"` (strict AND, default) and `match="any"` (OR for natural-language questions), an optional single-document filter, and a limit clamped 1-50; ranking stays bm25 with the section title weighted above the body. Zero Qdrant, zero multilingual-e5 | Must | FTS5 table exists; a search query returns ranked chunks; a simplified Arabic query finds the decorated text; deleting a document leaves zero index rows | F00, F05 |
| FR-29 | **Outline-driven pipeline**: extract, then LFM3 builds a hierarchical outline (sections + per-section summaries), then LFM3 generates questions per section. The outline is stored in `app_state` under `doc_structure:<doc_id>` (written with `ensure_ascii=False`; a corrupt or non-object value reads as "no outline", never a 500). C24: the key is removed in the SAME transaction that deletes the document, and a re-ingest drops it before the new outline is built - no orphaned outline rows. Chunking (semantic, structure-aware) is used **only** as an internal step for building the outline of long documents | Must | a 30-page PDF produces a stored outline; generation reads sections from it; deleting the document removes chunks, index and structure together | F05, F13, F14 |
| FR-30 | **Stats tab** (5th tab): live **UI FPS** (requestAnimationFrame) + **tokens/sec** (from Ollama response metadata) + **total questions / done / remaining / elapsed**; historical per-run stats read from `run_stats` | Must | the tab shows a live FPS counter, a live tokens/sec value and per-run historical rows | F20 |
| FR-31 | **WebSocket** `/ws/stats` pushes live stats to the Stats tab; falls back to 1s polling if the WebSocket fails | Must | live updates arrive via WS; disabling WS falls back to polling | F20 |
| FR-32 | **`run_stats` table**: `run_id` (FK, PK), `tokens_generated`, `tokens_per_sec_avg`, `duration_seconds`, `questions_generated`, `questions_skipped`, `created_at`. Deleting a run cascades to its stats | Must | after a run completes, a row exists; delete removes it | F19 |
| FR-33 | **Background jobs**: a FastAPI endpoint creates a `jobs` row and spawns a `threading.Thread` that runs the pipeline and updates progress in the DB; cancellation sets `jobs.status='cancelled'` and the thread checks before each step. One job at a time. Worker heartbeat kept | Must | starting a run returns immediately; cancel stops within 2s; heartbeat visible in `/api/health` | F06 |
| FR-34 | **Document size cap** lowered to **20 MB** (was 100 MB) to match the outline-driven, context-based understanding | Must | uploading a 25 MB file is rejected with a clear message | F16 |

## 5. Non-Functional Requirements
- **Light and fast**: an LFM3-only install ships no torch / llama-cpp / Qdrant / Redis; the UI stays a single dependency-free HTML file (vanilla CSS/JS, no build step); bundled fonts about 200KB or less.
- **Any device**: Ollama manages GPU/CPU; Device/hardware menus remain untouched (R1.Q6).
- **Privacy**: everything local; the only network uses are user-consented downloads (Ollama model pulls) and the local Ollama daemon; fonts never come from a CDN at runtime.
- **Security level**: local single-user tool with the paired security suite on every Phaze; baseline headers, parameterized SQL, escaped rendering, WebSocket same-origin check.
- **Accessibility**: text contrast at least 4.5:1 in both themes (STYLE_GUIDE section 2), visible focus ring at least 3:1, full keyboard support, correct RTL.
- **Browsers/devices**: Playwright Chromium + Firefox + WebKit at 375px / 768px / 1280px.
- **Reliability**: worker heartbeat preserved (app_state); cooperative cancel via DB flag; no Celery/Redis; `recover_stale()` adapted for the threading model.
- **Language**: code and identifiers English; conversation with the owner Egyptian Arabic; internal docs English (R5.Q10); the Q&A Log keeps the owner's language.

## 6. Pages and Screens
| Page | Path | Role access | States (loading / empty / error / success) | FRs |
|---|---|---|---|---|
| Web UI (SPA, **5 tabs**) | `/` | local user | loading placeholders under 200ms; empty states with CTAs; inline error banners; success toasts | FR-21, FR-22, FR-23, FR-30 |
| Generate tab | `#/generate` | local user | upload card centered; run config form; live progress | FR-23, FR-29, FR-34 |
| Question bank tab | `#/bank` | local user | filter bar + grid; empty = "no questions yet" | FR-17 |
| Stats tab | `#/stats` | local user | live FPS + tokens/sec + counts + elapsed; historical table from run_stats | FR-30, FR-31, FR-32 |
| Settings tab | `#/settings` | local user | 5 groups; dirty-field indicators; restart-required warning + progress bar | FR-12, FR-13, FR-14, FR-21 |
| History tab | `#/history` | local user | run cards; empty = "no runs yet"; delete confirm dialog | FR-16 |
| Terminal (Launcher) | `python Launcher.py` | local user | banner + menus + consent prompts + host/port + end-of-run summary | FR-06 to FR-11 |

## 7. Entities (high level - details in WORKFLOW_UML_ERD section 7)
| Entity | Owner (who may see/modify) | Deletion | Notes |
|---|---|---|---|
| documents | local user | hard (row + file + FTS5 rows) | sha256 dedupe retained |
| document_chunks (FTS5) | system | cascade with document | full-text index (FR-28) |
| jobs | system | hard (cascade with document) | queued/running/done/failed/cancelled; owned by a threading.Thread (FR-33) |
| generation_runs | local user | per-run delete with confirm (R5.Q4) | **no** `backend` column (LFM3-only); keeps `model` |
| questions | local user | hard (cascade with run) | **no** `evidence_state` |
| run_stats | system | cascade with run | new (FR-32) |
| app_state | system | reset via Settings | settings registry + worker heartbeat + UI prefs + `doc_structure:*` |

## 8. AI Features
- Role: exam question generation from a document outline (outline-driven pipeline, FR-29).
- Provider: **LFM3 only via Ollama** - no GGUF, no Qwen, no arbitrary models (R7.Q1-Q5).
- Streaming: none to the UI (batch JSON per question, unchanged contract); live progress and tokens/sec arrive through the stats channel.
- Prompt/JSON schema per question type unchanged (5 types: mcq, true_false, short_answer, essay, fill_blank); evidence check removed (R7.T2).
- Keys: none needed; the Ollama host is configuration, not a secret.

## 9. Integrations
| Integration | Purpose | Posture |
|---|---|---|
| Ollama daemon | sole LLM runtime (LFM3 only) | ollama-python; host = `OLLAMA_HOST` (default 127.0.0.1:11434); health check in banner |
| HuggingFace Hub | **removed** (no embedder download in v3.0) | none |
| Fonts | Cairo + JetBrains Mono | bundled woff2 in the project, no CDN |
| WebSocket | live stats push to the Stats tab | same-origin, no auth (local) |

## 10. Design (the locked design contract)
- Client Style (verbatim in the Q&A Log R5.Q11 and R6.Q1-Q10): terminal branding + gradient + scattered watermark + front-end focus.
- Chosen theme + why: "Charcoal Cyan Depth" (dark, default) + "Warm Paper" (light); a local, terminal-branded engineering tool wants a deep, quiet surface where one cyan accent carries state and focus.
- Themes: **both** (R6.Q4) - dark charcoal gradient default (`#0b1220` to `#16233b` at 135deg + 8% cyan halo top corner) + light paper gradient (`#faf7f2` to `#f0e9df`), toggle in Settings.
- Tabs: **five** fixed tabs (R7.Q19) - Generate / Bank / **Stats** / Settings / History.
- Terminal branding (R6.Q1, R6.Q8): block-letter ASCII "DocQA" in cyan + `DocQA v2.0.0 - LFM3 Engine`; full ANSI palette; no spinner.
- Graphics percentage (D7): about 15% decorative - no data charts.
- Charts: types (D8): **none**; quantity/percentage (D9): 0%; placement (D10): not applicable. The Stats tab shows numeric counters in JetBrains Mono, not charts.
- Display modes required (D11): table (bank, desktop) to cards (bank, mobile); cards (history, settings groups, stats history); upload card (generate).
- Mode (D3): dark default + light; devices priority (D5): desktop first, mobile supported; motion (D6): light 150-200ms; fonts (D12): Cairo + JetBrains Mono bundled.
- **No-touch rule (2026-12-03)**: no element may be glued to another element or to its container/viewport edge - siblings keep at least one spacing token (>= 8 px), text keeps padding from its own border, nothing is flush with the screen edge; all 3 viewports, both themes, EN and AR, dialogs and toasts included. The only exceptions are explicit and marked `data-touch-ok="reason"` (currently: the collapsed table grid). Enforced by `ui_no_touching_elements` (F15).

## 11. Technical Decisions
| Decision | Choice | Reason | Source |
|---|---|---|---|
| Ollama transport | ollama-python official library | shorter code, tracks daemon versions | R1.Q1 direct |
| LLM scope | **LFM3 only** via Ollama | owner's explicit instruction | R7.Q1-Q5 direct |
| GGUF / llama-cpp | **removed entirely** | simplifies install and code | R7.Q1, R7.Q4 direct |
| Default model | `lfm3:1.7b` | owner's explicit default | R1.Q2, R2.Q1 |
| num_ctx | 4096 | wider than the old 3072 GGUF ctx, safely | R1.Q4 recommended |
| Vector store | **none - SQLite FTS5 replaces Qdrant** | light, embedded, zero deps | R7.Q6 recommended |
| Embedder | **removed - multilingual-e5 deleted** | no vectors needed | R7.Q7 recommended |
| Retrieval | **removed - outline-driven generation** | owner wants LFM3 to understand the whole document | R7.Q8-Q11, T3 |
| Document structure | stored in `app_state` under `doc_structure:<doc_id>` | no migration, key/value fits | R7.Q10 recommended |
| Chunking | semantic structure-aware, used only to build the outline of long documents | preserves meaning | R7.Q9 recommended |
| Job system | **FastAPI endpoint + threading.Thread + DB polling** (no Celery, no Redis) | owner's explicit direction | R7.Q12-Q13 direct |
| Heartbeat | kept in `app_state` | still useful for `/api/health` | R7.Q14 recommended |
| Cancel | cooperative flag in `jobs.status` | works with any execution model | R7.Q15 recommended |
| Concurrency | 1 job at a time | single user, simplest | R7.Q16 recommended |
| Evidence check | **removed entirely** | no retrieval means no evidence | R7.T2 direct |
| Document size cap | **20 MB** | fits outline-driven, context-based understanding | R7 owner decision (question ID to confirm, ToDo G2) |
| Generation limits | 10 sections / 5 per_section / default 1 | owner's choice | R7.Q25 direct |
| Progress stages | extract, outline, generate | matches the outline-only pipeline | R7.Q24 recommended |
| Stats | UI FPS + tokens/sec + counts + elapsed, live via WebSocket + persisted in run_stats | owner's choice | R7.Q17-Q21, T1 |
| Settings storage | `app_state` table (key/value) | survives restart, no schema churn | R3.Q4 recommended |
| Launcher | `run.py` becomes `Launcher.py`, terminal-only, no background mode | owner's workflow | R3.Q9, R4.Q1 direct |
| Server binding | host/port asked last, Enter = 127.0.0.1:8000, no API key | owner's explicit flow | R4.Q10, R5.Q1 |
| Versioning | v3.0 on branch `lfm3-v3` | major architectural change | R7.Q28 direct |
| Phazes | **F00-F30 (31 Phazes), 50 stages** | the mandatory frame of the Think & Act skill; replaces the draft 26-Phaze plan | R7.Q27 re-plan, C7 |
| Docs language | English (docs) / Arabic (conversation + Q&A Log verbatim) | unify with code and README | R5.Q10 direct |
| UI stack | vanilla CSS/JS single file (no framework, no build step) | light and fast success criterion; offline tool | AI choice consistent with R1.Q10 |
| Terminal banner | block-letter ASCII (figlet banner3, 49 cols) + big-font fallback under 60 cols | matches the owner's "big block letters" request | R6.Q1 recommended |

## 12. Deployment and Operation
- Target: the owner's local machine, launched only via `python Launcher.py` (FR-09).
- Sequence: venv check, deps (no GGUF), hardware/device menus, LFM3 model menu, consent-gated download (if missing), host/port, threading background worker + uvicorn, browser opens, Ctrl+C shuts both down.
- The skill's `prod --auto` unattended mode is **not used** in this project: the owner forbade background/unattended mode (R3.Q9), so final verification (F30) runs the interactive launch instead.
- Backups: none (local files under `data/` are the owner's own); a migration script deletes `data/qdrant/` on the first v3.0 start, with a `--dry-run` preview (R7.Q26).
- Monitoring: worker heartbeat shown in `/api/health`, the banner Ollama status and the Stats tab.

## 13. Q&A Log (the discussion, recorded)
> Rounds R1-R6 are recorded with the short question and the recorded decision as supplied in the owner's decision log. Round R7 keeps the owner's own words (Egyptian Arabic) verbatim. The raw answer string of R7 is in `Discussion/round-7-answers.txt`.

| ID | Question (short) | Answer / decision | Type |
|---|---|---|---|
| R1.Q1 | How to connect Ollama? | official ollama-python library | direct |
| R1.Q2 | What about Qwen models? | default Ollama + lfm3:1.7b; Qwen stays available (overridden by R7.Q2) | direct |
| R1.Q3 | Who guarantees Ollama readiness? | auto-check (later overridden by the R2.Q1 consent rule) | recommended |
| R1.Q4 | num_ctx? | 4096 | recommended |
| R1.Q5 | Model menu scope? | LFM3 family + Qwen + anything (overridden by R7.Q3) | direct |
| R1.Q6 | Hardware menus? | keep as-is | direct |
| R1.Q7 | Arabic quality stage? | removed from scope entirely | direct |
| R1.Q8 | Touch the embedder? | no (overridden by R7.Q7: removed) | recommended |
| R1.Q9 | DOCQA_AUTO? | clarified in R2, removed entirely (R3.Q9) | direct |
| R1.Q10 | Success criterion? | flexible + light + fast + any model | direct |
| R2.Q1 | Silent model pull? | forbidden - announce the default, pull only with consent (governing) | direct |
| R2.Q2 | Menu order? | Device, Embedding, Model source, Model | recommended |
| R2.Q3 | Ollama model list? | dynamic from `ollama list` (overridden by R7.Q2) | direct |
| R2.Q4 | Free-text model entry? | kept (overridden by R7.Q3: closed to LFM3 only) | direct |
| R2.Q5 | When to install llama-cpp? | only when the GGUF source is chosen (overridden by R7.Q4: removed) | recommended |
| R2.Q6 | Ollama connection config? | OLLAMA_HOST env, default 127.0.0.1:11434 | direct |
| R2.Q7 | Settings page scope? | ALL mutable values + per-field default button + save anything (governing) | direct |
| R2.Q8 | One interface or two? | one `ask_json()` interface, one real implementation + mock (overridden by R7.Q1) | recommended |
| R2.Q9 | Where does the choice live? | selection.json (overridden by R7.Q5: model only) | recommended |
| R2.Q10 | Web UI state? | full redesign per the skill's design standards (governing) | direct |
| R3.Q1 | Theme? | dark charcoal + cyan (overridden by R6.Q4: both themes) | recommended |
| R3.Q2 | Layout? | fixed tabs (overridden by R7.Q19: 5 tabs) | recommended |
| R3.Q3 | Languages? | AR + EN high quality, RTL correct, default EN | direct |
| R3.Q4 | Settings storage? | app_state table | recommended |
| R3.Q5 | Which groups? | all five: generation / chunking / retrieval / evidence / model | recommended |
| R3.Q6 | Restart-required settings? | warning naming the component + progress bar (governing) | direct |
| R3.Q7 | Default hints? | "Default: X" under each field + reset per field + reset-all | recommended |
| R3.Q8 | Model switching in UI? | header badge + dropdown (overridden by R7.Q15: LFM3-only badge) | recommended |
| R3.Q9 | Background mode? | none - terminal Launcher.py always; DOCQA_AUTO removed (governing) | direct |
| R3.Q10 | Test scope? | everything covered | direct |
| R4.Q1 | Launcher name? | Launcher.py with full current behavior | recommended |
| R4.Q2 | Dropdown contents? | Ollama models + local GGUF (overridden by R7.Q1) | direct |
| R4.Q3 | History tab shape? | card per run; click opens questions | recommended |
| R4.Q4 | Bank filters? | type + evidence state + free text + document (overridden by R7.Q22: no evidence) | recommended |
| R4.Q5 | Evidence check off? | questions saved as "unchecked" (overridden by R7.T2: removed) | recommended |
| R4.Q6 | Progress detail? | X of N + stage indicator + time | recommended |
| R4.Q7 | Git strategy? | branch; merge after a green Test.py | recommended |
| R4.Q8 | Version label? | v2.0 (overridden by R7.Q28: v3.0) | recommended |
| R4.Q9 | Export formats? | HTML + DOCX (evidence column removed in R7.T2) | direct |
| R4.Q10 | Server binding? | host/port asked in the terminal, Enter = default, no API key (governing) | direct |
| R5.Q1 | When to ask host/port? | last step after the model choice | recommended |
| R5.Q2 | Generation limits? | settings group (overridden by R7.Q25: 10 sections / 5 per_section) | recommended |
| R5.Q3 | DOCX contents? | header + question/answer table (evidence column removed in R7.T2) | recommended |
| R5.Q4 | Run management? | per-run delete with confirm, cascades to questions (extended to run_stats by R7.Q21) | recommended |
| R5.Q5 | Launcher welcome? | announces default + consent rule + Ollama status | recommended |
| R5.Q6 | Pull consent form? | `[y/N]` one line, default N | recommended |
| R5.Q7 | Dropdown persistence? | selection.json (overridden by R7.Q5: model only) | recommended |
| R5.Q8 | End-of-run summary? | count + model + duration + UI URL + HTML path | recommended |
| R5.Q9 | README language? | English + short Arabic quick-start | direct |
| R5.Q10 | Docs language? | English docs, Q&A Log in the owner's language | direct |
| R5.Q11 | Meta - next topic? | owner picks STYLE; directives recorded (governing) | direct |
| R6.Q1 | Terminal banner? | cyan block-letter ASCII + version line, zero deps | recommended |
| R6.Q2 | Dark gradient? | 135deg `#0b1220` to `#16233b` + 8% cyan halo top corner | recommended |
| R6.Q3 | Watermark scatter? | "DocQA" x12-18, 3-6% opacity, varied size and rotation around the upload card | recommended |
| R6.Q4 | Dark only or both themes? | both (dark default + light paper, toggle in Settings) (governing) | direct |
| R6.Q5 | Cyan intensity? | soft glow on primary buttons / progress / badge / active tab | recommended |
| R6.Q6 | Cards? | 12px radius, 1px slate border, very light shadow, one grid | recommended |
| R6.Q7 | Fonts? | bundled Cairo + JetBrains Mono (about 200KB) | recommended |
| R6.Q8 | Terminal colors? | full ANSI, no spinner | recommended |
| R6.Q9 | Animation level? | light 150-200ms transitions only | recommended |
| R6.Q10 | Home composition? | centered upload card about 640px, scatter around it | recommended |
| R6.Q11 | Meta - wrap up? | discussions closed; docs first, code only after the owner reviews (governing) | direct |
| R7.Q1 | GGUFClient fate? | 1 (recommended): **GGUFClient يتشال بالكامل** من الكود والمنيوهات والـ dependencies. | direct |
| R7.Q2 | Qwen GGUF entries? | 1 (recommended): **Qwen GGUF يتشال بالكامل** — المشروع LFM3 بس. | direct |
| R7.Q3 | Free-text model entry? | 1 (recommended): **الإدخال الحر يتقفل على LFM3** (lfm3:1.7b وأي إصدار LFM3 تاني فقط). | direct |
| R7.Q4 | llama-cpp-python? | 1 (recommended): **llama-cpp-python يتشال** من Launcher.py وrequirements. | direct |
| R7.Q5 | selection.json shape? | 1 (recommended): **selection.json = `{ "model": "lfm3:1.7b" }`** بس — backend ثابت ollama. | direct |
| R7.Q6 | Qdrant replacement? | 1 (recommended): **SQLite FTS5** بدل Qdrant — خفيف ومدمج وFTS5 بيدعم العربي. | recommended |
| R7.Q7 | multilingual-e5 fate? | 1 (recommended): **multilingual-e5 يتشال بالكامل** — مفيش embeddings. | recommended |
| R7.Q8 | How LFM3 reads the document? | 1 (يعدّله T3=ج): **outline-driven** (مش map-reduce) → LFM3 يبني outline → لكل section أسئلة. | direct |
| R7.Q9 | Chunking strategy? | 1 (recommended): **semantic structure-aware chunking** — يحافظ على المعنى (يُستخدم فقط لبناء الـ outline للمستندات الطويلة). | recommended |
| R7.Q10 | Structure storage? | 1 (recommended): **app_state تحت `doc_structure:<doc_id>`** — مفيش migration. | recommended |
| R7.Q11 | Generation selection? | 4 (T3=ج يؤكد): **outline-driven** — LFM3 يبني outline → لكل section أسئلة. | direct |
| R7.Q12 | Redis broker replacement? | 2 (direct): **FastAPI BackgroundTasks** (مش Filesystem broker) — مفيش Celery/Redis. (التنفيذ الفعلي حسب R7.Q13: thread.) | direct |
| R7.Q13 | Background execution? | 2 (direct): **threading.Thread + DB polling** — بسيط ومدمج. | direct |
| R7.Q14 | Worker heartbeat? | 1 (recommended): **worker heartbeat يفضل** في app_state للـ /api/health. | recommended |
| R7.Q15 | Cancel mechanism? | 1 (recommended): **cooperative cancel عبر DB flag** — job.status='cancelled'. | recommended |
| R7.Q16 | Concurrency? | 1 (recommended): **1 job في نفس الوقت** — single user. | recommended |
| R7.Q17 | FPS meaning? | 1 (T1=UI FPS + tokens/sec): **UI FPS** (requestAnimationFrame) **+ tokens/sec** (من Ollama response metadata). | direct |
| R7.Q18 | Stats displayed? | 3 (direct): **total + done + remaining + elapsed** في Stats tab. | direct |
| R7.Q19 | Stats location? | 3 (direct): **تبويب Stats خامس جديد** (5 tabs بدل 4). | direct |
| R7.Q20 | Stats update mechanism? | 2 (direct): **WebSocket** للـ real-time updates (fallback: polling كل 1s). | direct |
| R7.Q21 | Historical stats? | 2 (direct): **جدول `run_stats`** منفصل (run_id FK, tokens, tokens_per_sec_avg, duration, questions, created_at). | direct |
| R7.Q22 | Evidence check fate? | 1 (T2=أ): **evidence check يتشال بالكامل** — evidence_state مش موجود، FR-18/FR-19 ملغيين، DOCX من غير عمود evidence. | direct |
| R7.Q23 | Question types? | 1 (recommended): **الـ 5 أنواع تفضل** (mcq, true_false, short_answer, essay, fill_blank). | recommended |
| R7.Q24 | Progress stages? | 1 (recommended): **مراحل التقدم: extract → outline → generate** (بدل extract → understand → map → generate). | recommended |
| R7.Q25 | Generation limits? | 2,5 (direct): **حدود التوليد تقل**: 10 sections / 5 per_section / default 1، ونستخدم sections بدل topics (يطابق outline-driven). | direct |
| R7.Q26 | data/qdrant fate? | 1 (direct): **حذف data/qdrant في migration script** (مع --dry-run للعرض). | direct |
| R7.Q27 | Phase plan? | 1 (direct): **إعادة تخطيط** للمراحل (الإطار الإجباري F00–F30 بعد مطابقة المهارة). | direct |
| R7.Q28 | Version? | 1 (direct): **v3.0**. | direct |
| R7.Q29 | Duplicate of Q28 | 1 — نسخة من Q28 (مش فارق). | direct |
| R7.Q30 | No dedicated question | 3 — رقم الميتا (لا يوجد سؤال مخصص). | direct |
| R7.Q31 | Meta - wrap up? | 3: **«خلصنا المناقشة — جمّع كل الوثائق والمعلومات في ملف مضغوط وابعتهولي علطول»** | direct |

### R7 clarifications (T1-T3)
- T1: UI FPS + tokens/sec — المستخدم أكد أن Stats يعرض **UI FPS + tokens/sec معاً** (مش واحد بس).
- T2: أ) شيله بالكامل زي ما اخترت (1) — **evidence check يتشال بالكامل** (مش optional)، أنضف ومنطقي مع إزالة Qdrant.
- T3: ج) Outline فقط (س11) — **outline-only** (مش hybrid، مش map-reduce): LFM3 يبني outline الأول → لكل section أسئلة.

### Accumulated governing rules from R7 (constraints, no further discussion)
- 14. **LFM3-only عبر Ollama**: مفيش GGUF، مفيش Qwen، مفيش إدخال حر لغير LFM3، مفيش llama-cpp (R7.Q1-Q5).
- 15. **مفيش Qdrant، مفيش multilingual-e5**: SQLite FTS5 للبحث النصي، والتخزين في SQLite (R7.Q6-Q7).
- 16. **مفيش Redis، مفيش Celery**: FastAPI endpoint + threading.Thread + DB polling + cooperative cancel (R7.Q12-Q16).
- 17. **Outline-driven pipeline**: extract → outline → generate per-section. مفيش retrieval، مفيش evidence (R7.Q8-Q11, T2, T3).
- 18. **Stats tab (خامس تبويب)**: UI FPS + tokens/sec + total/done/remaining/elapsed، live via WebSocket، persisted in run_stats (R7.Q17-Q21, T1).
- 19. **حد المستند 20MB**، **حدود التوليد 10 sections / 5 per_section / default 1**.
- 20. **v3.0 · branch `lfm3-v3` · F00–F30 (31 phase) · 50 stage**.

## 14. Change Log
| ID | Date | Change request | Affected (PRD/UML/STYLE/ToDo) |
|---|---|---|---|
| C1 | 2026-11-29 | Modification opened: LFM3-1.7B default via Ollama | PRD |
| C2 | 2026-11-30 | R5 locked pre-implementation details; docs language = English | PRD, all docs |
| C3 | 2026-11-30 | R6 locked style details; **both themes** (overrides R3.Q1 dark-only) | PRD, STYLE |
| C4 | 2026-11-30 | Discussions closed (R6.Q11). Gate: docs reviewed by the owner before any code | PRD, ToDo |
| C5 | 2026-11-30 | Stage budget extended 25 to 50 (31 mandatory Phazes need at least 31 stages) | ToDo, PRD |
| C6 | 2026-12-01 | **R7**: LFM3-only, no Qdrant (SQLite FTS5), no Redis/Celery (threading + DB polling), no evidence check, outline-driven pipeline, Stats tab (UI FPS + tokens/sec + counts + elapsed), run_stats table, 20 MB cap, limits 10/5, v3.0 | PRD, UML, STYLE, ToDo |
| C18 | 2026-12-03 | Owner-run round 2 (193/195): both failures were TEST bugs - settings_api_roundtrip hard-coded lfm3:3b as the alternate model (the app correctly answered 400 MODEL_NOT_INSTALLED) and worker_reload_updates_state assumed a second installed tag (the B6 no-op rule correctly did not reload). Fixes: _alt_installed_tag picks a DIFFERENT INSTALLED tag from /api/models; the model.name PUT in the roundtrip is skipped with one tag (model.num_ctx still asserts ["model"]); worker_reload_updates_state runs a REAL switch with two tags (assert reload_started true, wait progress 100, restore) and proves the B6 no-op (PUT current -> reload_started false, state ready) with a visible WARN when only one tag exists. App polish: reload-status reports progress 100 whenever state is ready (the startup heartbeat wrote ready/progress 0, which hangs progress-waiting clients) | Test.py, backend/services/models_service.py |
| C19 | 2026-12-03 | F02 settings-tab UI round (owner directive, after the 195/195 owner run): the UI compared dirty/saved against data-default so restoring the default over a saved change never PUT (settings_save_back_to_default_persists); the dirty CSS targeted .field while rows are .field-row so the marker never showed; saves ran as one Promise.all (cross-field race, silent partial failure) -> SEQUENTIAL PUTs in a cross-field-safe order with per-field inline 400 errors (role=alert + aria-describedby), successful fields persist, failed rows stay dirty; empty/NaN numbers blocked client-side; PUT warnings[] + invalid_stored_value render as persistent yellow lines; model.name became a <select> of the installed lfm3_tags only; evidence.enabled is a disabled compatibility key; full EN/AR i18n incl. the confirm dialog (button text + kind parameter); the reload banner names the affected component in the UI language with a real progressbar and ONE poll timer + a polling-failure line; save disabled while clean with a change counter; unsaved-leave confirm on tab switch (draft survives in the hidden form); rows wrap under 640 px with no 375 px overflow; row.innerHTML removed (createElement/textContent only) and a paired security test sec_settings_error_message_escaped; F15 theme_toggle_persists fixed (TEST race: fixed 300 ms sleep vs the async ui.theme PUT under parallel load - now waits for the PUT response). Backend settings contract untouched | frontend/index.html, Test.py, Docs/* |
| C17 | 2026-12-03 | F01 owner-run round (191/192, settings_model_single_source failed on a non-installed tag): (1) the test rebuilt in TWO layers - a core test_F01_model_single_source (no daemon: selection.json exact shape, factory, settings mirror, generation_runs.model via MockClient, reset restores) and the functional switch that picks a DIFFERENT INSTALLED tag from /api/models and WARNs with a visible reason when only one tag exists; (2) the install gate: PUT model.name and POST /api/models/select answer 400 MODEL_NOT_INSTALLED with the ollama pull hint BEFORE any write, and accept with warnings when the daemon is unreachable (settings_model_not_installed_rejected); (3) human-readable failures: run_ingest_job/_run_wrapped store readable_error(exc) (no paths, no class names, <= 200 chars) and Ollama's model-not-found maps to the typed error without retries (the owner saw bare "ValidationError" before); (4) the harness state guard: selection.json + settings.* snapshotted before the first case, restored at the end and on fatal, a per-case leak check (mutates_state opt-out) and harness_state_restored running last; (5) ONE fixed-name result file tests/Test_result.zip (atomic overwrite, legacy bundle-*.zip deleted, self-check) - the double bundle came from the outer bootstrap's finally firing during sys.exit unwinding; only the inner process writes now | Test.py, tests/test_F01_model_single_source.py, tests/test_F01_settings_registry.py, backend/core/errors.py, backend/services/models_service.py, backend/services/settings_service.py, backend/services/ai/{clients,outline_service,generation_service}.py, backend/services/pipeline.py, backend/services/jobs_service.py |
| C16 | 2026-12-03 | F01 build round (owner directive): closed the planned-but-missing F01 tests (settings_crud_roundtrip, settings_api_roundtrip, settings_reset_defaults, sec_settings_injection + the SST extension settings_registry_matches_erd) and fixed the defects the new tests exposed, tests-first: (B1) one model source via models_service.apply_model - selection.json atomic write, mirror row, reload on both switch paths, reset writes the default back (settings_model_single_source); (B2) ONE strict LFM3 validator (the client regex) everywhere; (B3) ollama_host structural validation + normalization + the leave-machine warning (settings_host_validation, sec_settings_host_ssrf_probe); (B4) cross-field per_section_default<=max_per_section in both directions (settings_cross_field_validation); (B5) evidence.enabled only false (A1/A2 coverage); (B6) no-op PUT/reset never reports restart_required nor starts a reload (settings_noop_no_reload); (B7) corrupt stored values fall back to the default with invalid_stored_value, GET /api/settings never 500s (settings_corrupt_value_tolerated); (B8) reset_all in ONE transaction via app_state_delete_many; error messages never echo a hostile submitted key | Test.py, tests/test_F01_settings_registry.py, tests/test_F01_settings_erd.py, backend/services/settings_service.py, backend/services/models_service.py, backend/services/ai/clients.py, backend/api/settings.py, database/queries/app_state.py |
| C15 | 2026-12-03 | Fix round from the owner's directive (5 items): (1) every Test.py run produces one result zip (try/finally, path printed LAST; C17 renamed it to the FIXED-NAME tests/Test_result.zip - atomic overwrite, single-writer, legacy bundle-<stamp> removed) with per-failure evidence dirs, this-run screenshots, logs, env.json with a concurrency map, server-log tail and the test DB. (2) The Stage column is parsed from the Stage Plan table (name -> stage, Phaze fallback, --stage still overrides) - the hand-edited 0/50 is gone and the 'stage 2 of 50' contradiction is resolved to stage 50/50 with the four affected stages honestly set to Act (fixing). (3) Stale FAIL-*.png are wiped at run start and reconciled in the report. (4) The 6 owner-run failures: seed_export_run's 2nd questions INSERT was verified BROKEN by execution (4 placeholders before NULL -> '7 values for 8 columns') and fixed; both DOCX tests seed their own unique run and assert status + media type before opening the zip; export_service is NULL/legacy-row and control-character safe; every real-Ollama test moved to a SERIAL phase before the parallel viewport phase; blocking async routes (documents/generate/runs/settings/health/index) became threadpool def; goto has a 60 s timeout with one logged retry; the shared LLM fixture cuts real generations from 5-7 to 4. (5) The No-Touch Rule added to STYLE_GUIDE section 13 + this section, enforced by ui_no_touching_elements (5 tabs x 2 themes x EN/AR x 3 viewports + dialog + toast, negative-control tested); the collapsed table is the single marked exception; mobile table rows got field separators | Test.py, backend/main.py, backend/api/*, backend/services/export_service.py, frontend/index.html |
| C14 | 2026-12-03 | Round-4 fixes from the owner's real-machine run (170/2/2): docx_export_valid_structure failed because the REAL model wrote a question containing the word 'evidence' - the check now forbids the evidence COLUMN structurally (header row of the first table) instead of the word anywhere. stats_tab_renders mobile timed out on networkidle when the app's polling piled up on a slow machine - goto is now domcontentloaded + a bounded 3s best-effort settle. Both security WARNs cleared: Permissions-Policy added and the CSP hardened (default-src 'self' ...), HSTS-over-plain-HTTP is an info note. UI: the theme gradient moved to the ROOT element (canvas propagation) - the white bottom strip on desktop/phone (100% of the last 12 pixel rows) is now 0% on all viewports; overflow-wrap:anywhere on ids/chips; two new F15 guards: ui_no_overlapping_elements (bounding-box audit on all 5 tabs x 3 viewports) and ui_background_covers_page | backend/main.py, frontend/index.html, Test.py |
| C13 | 2026-12-03 | Round-3 pipeline cost fixes (owner analysis): outline summarizes a DISTRIBUTED SAMPLE of <=10 chunks (evenly spread, first+last kept) at 200 tokens each - hundreds of per-chunk calls whose output was mostly discarded by the 6000-char cap are now a fixed small set. Generation makes ONE call per (section, type) asking for all its questions as {"questions": [...]} (250 questions used to mean 250+ full-prompt calls); truncated envelopes are salvaged item-by-item; transport errors are retryable attempts. Ollama calls now send format="json" and think=False (daemon that rejects the flag is remembered), the per-call HTTP timeout is the wired LLM_TIMEOUT_S=120 instead of a silent 600s default, every call logs model/tokens/rate/duration. Defaults: retry_count 2->1, temperature 0.7->0.3, question tokens 300 (essay keeps 512) | backend/services/ai/*, backend/services/pipeline.py, backend/services/settings_service.py, backend/shared/constants.py |
| C12 | 2026-12-03 | Owner-requested redesign + hygiene: terminal shows ONE banner (setup only), programmatic launcher runs are silent (--auto skips banner/menu echo), two harness tests redirected their stdout (nothing lands inside the result tables anymore). UI: fluid full-width layout (the 1200px cap and 640px cards removed), themed native controls + dark scrollbars (no white patches), auto-fill grids with roomier gaps, watermark reduced to ONE blurred DocQA mark. Real-CPU robustness: ollama client timeout 600s, outline retries + truncated-JSON salvage + 6000-char prompt cap, 4000-char section cap, GET /api/documents/{id}/outline, e2e runs 1 section x 1 question, waits 900s | Test.py, Launcher.py, frontend/index.html, backend/services/ai/*, backend/api/documents.py |
| C11 | 2026-12-02 | Suite fully green (171+14). Root causes fixed: navigate() double-hashed tab clicks (tab navigation NEVER worked - data-route already carries #/), theme persistence (localStorage synchronous + server reconcile + /api/settings ui block), history/stats empty states (an empty grid reads as hidden), websocket moved to /ws/stats (the /api prefix swallowed it), GET /api/jobs queue list, chat keep_alive=10m for real CPU models, stats_service import regression, harness serialization safety (wait_worker_free + cancel-on-timeout + 300-600s real-CPU timeouts) + export run seeding | Test.py, frontend/index.html, backend/* |
| C10 | 2026-12-02 | First full "All tests" run on the owner's machine surfaced 35 reds; 23 fixed at the root: missing db() imports (chunks/stats_service), json import in models_service.reload_status, wait_ready required a non-existent web service, settings UI duplicate rows (render guard), PUT settings now starts the worker reload and the heartbeat preserves progress, generate endpoint missing sections + chunk_range text materialization, llama-cpp scan word-boundary, init_paths in the test loader, raw-bytes export checks, unique test fixtures, empty model tag rejected with the 400 envelope. 160/172 green; the remaining 12 are the UI build-out (F15/F16/F20) | Test.py, backend/*, frontend/index.html |
| C9 | 2026-12-02 | Owner decision: the terminal banner now comes from banner.py (pyfiglet "big" font, the owner's own code) instead of the banner3 art from R6.Q1 - banner.py sits at the project root, the Launcher loads it, and the SAME art stays embedded as the offline fallback when pyfiglet is missing. Also fixed on the owner's machine: the DocQA section's missing urlsplit import, the auto-mode stdin consumption that broke the host/port defaults, and host/port validation before base_ports() | Launcher, banner.py |
| C8 | 2026-12-02 | Build started on the owner's "continue" instruction: F00-F30 implemented (OllamaClient LFM3-only, SQLite FTS5, threading jobs, outline pipeline, 5-tab UI v3.0, Launcher/Test harness configured). The 20 MB cap stays per the PRD (G2 closed: the cap is the R7 owner decision recorded in section 11); G3 stays as recorded (compatibility keys). FTS5 tokenizer note: unicode61 matches Arabic tokens exactly (article-prefixed forms need prefix queries); diacritics-insensitive matching is NOT promised | PRD, ToDo |
| C7 | 2026-12-02 | Reconciled the v3.0 drafts with the Think & Act skill: the plan is the mandatory 31 Phazes F00-F30 (the draft F00-F25 plan is replaced), the stage budget is 50 (multiple of 25, the draft 40 is replaced), the Q&A Log lives inside PRD section 13 (no separate QA_LOG file), every Phaze registers a security test, `prod --auto` is replaced by the interactive launch because of R3.Q9, progress stages follow R7.Q24 (extract, outline, generate) | PRD, ToDo |

## 15. Stage Plan Summary
Initial budget: 50 stages across all 31 Phazes (F00-F30). Extensions: none. History: an earlier 25-stage draft was raised to 50 on 2026-11-30 (C5); the v3.0 re-plan of 2026-12-01 proposed 40, which the skill's multiple-of-25 rule replaces with 50 (C7). The v3.0 plan allocates all 50 stages, so any fix round or new requirement triggers the fixed step to 75, announced first. Current position: stage 0 of 50 (docs gate, awaiting the owner's review). The living table is `Docs/ToDo_List.md`.

## Changelog

### v2.0.0
- Launcher: ASCII banner + plain "Welcome to DocQA" shown once; "Keep this selection" starts immediately with zero prompts; quiet console (no access/INFO logs, uvicorn `--no-access-log`).
- Backend: monotonic weighted progress (`services/progress.py`), live thinking stream (`think=True` with per-host/model fallback), nullable `questions.thinking` column with a safe migration, `live.thinking` / `current_question_index` in `/api/jobs/{id}`.
- UI: no page scroll on any tab (lists scroll inside containers); redesigned Generate (one setup card + Generated questions card with progress, timer, tok/s, Cancel); model-loading banner that blocks Generate until ready; live "Thinking" card and "Show thinking" toggle; centered values, capitalized English labels, start-aligned search bars; one-screen Settings (card grid, sticky action bar, tooltips instead of raw keys); responsive Desktop / Tablet / Phone.
- Version strings changed to 2.0.0 everywhere user-facing (the SQLite `schema.version` marker is internal and unchanged).
