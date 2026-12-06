# Workflow / UML / ERD: DocQA v2.0.0

> A static description of the final expected shape. Nothing about progress lives here.
> Changes only at the owner's request, recorded in the PRD change log first. Mermaid syntax, identifiers and node labels stay English.

## 1. System Context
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
No Qdrant, no Redis, no Celery, no GGUF, no embedder.

## 2. Architecture (the layers and the single call direction)
```mermaid
flowchart TB
  UI["frontend: INDEX_HTML 5 tabs + fetch + WebSocket"] --> API["server.py routes"]
  API --> SET["settings service (app_state)"]
  API --> MR["model registry service (LFM3-only)"]
  API --> DB["db.py"]
  API --> THR["threading.Thread"]
  THR --> PIPE["pipeline.py"]
  PIPE --> FTS[("SQLite FTS5")]
  PIPE --> OUT["outline builder (LFM3)"]
  PIPE --> FAC["make_llm_client factory"]
  FAC --> OC["OllamaClient (ollama-python)"]
  OC --> OD[("Ollama daemon lfm3")]
  THR --> DB2["db.py"]
  LNC["Launcher.py"] --> SRV["uvicorn server:app"]
```

## 3. User Journeys (workflows)
### J1 - First launch
```mermaid
flowchart TD
  A["python Launcher.py"] --> B["ASCII banner DocQA (cyan) + v2.0.0 line"]
  B --> C{"Ollama daemon reachable?"}
  C -- no --> C1["cyan heading + red cross + install hint + retry loop"]
  C1 --> C
  C -- yes --> D["Hardware box + Device menu unchanged"]
  D --> E["LFM3 model menu: lfm3:1.7b recommended + installed LFM3 tags + guarded free text"]
  E --> F{"selected model present?"}
  F -- yes --> H["host/port question, Enter = 127.0.0.1:8000"]
  F -- no --> G["Download consent [y/N], default N"]
  G --> H
  H --> I["Start threading worker + uvicorn + open browser"]
  I --> J["End-of-run summary + Ctrl+C shutdown"]
```

### J2 - Upload, ingest and outline
```mermaid
flowchart TD
  A["Generate tab: drop file"] --> B{"extension in pdf, docx, txt, md?"}
  B -- no --> B1["inline error: unsupported"]
  B -- yes --> C{"size at most 500MB?"}
  C -- no --> C1["inline error: too large"]
  C -- yes --> D["POST /api/documents"]
  D --> E{"sha256 duplicate already ready?"}
  E -- yes --> F["toast duplicate + select existing"]
  E -- no --> G["job queued: extract, chunk, FTS5 insert, outline build, store doc_structure"]
  G --> H["progress bar + stage chip extract / outline"]
  G -- fail --> I["error state + reason (for example scanned file)"]
  G -- done --> J["toast ready + CTA configure run"]
```

### J3 - Generation run (outline-driven)
```mermaid
flowchart TD
  A["Run form: sections x types x per_section"] --> B{"limits respected? sections at most 10, per_section at most 5"}
  B -- no --> B1["inline rejection with max hint"]
  B -- yes --> C["POST /api/documents/id/generate"]
  C --> D["run + job rows + spawn threading.Thread"]
  D --> E["thread: load doc_structure from app_state"]
  E --> F["loop sections: LFM3 ask_json per section x type x k"]
  F -- invalid JSON after retries --> F1["count skipped + continue"]
  F -- ok --> G["insert question row"]
  G --> H["update job progress: Question X of N + elapsed"]
  H --> I["update run_stats tokens, duration, tokens/sec (live via WebSocket)"]
  I --> J["summary: counts + model + duration + avg tokens/sec"]
```

### J4 - Model tag switch (LFM3 only)
```mermaid
flowchart TD
  A["header badge: current LFM3 tag + reachability dot"] --> B["click badge: LFM3 tag menu"]
  B --> C["POST /api/models/select model=lfm3:x"]
  C --> D{"model installed?"}
  D -- no --> D1["consent prompt [y/N], default N"]
  D -- yes --> E["selection.json updated + worker reload with progress bar"]
  E --> F["badge updated + toast ready"]
```

### J5 - Settings edit (5 groups, restart-required)
```mermaid
flowchart TD
  A["Settings tab: 5 groups"] --> B["edit any value"]
  B --> C[Save]
  C --> D{"restart required for this group?"}
  D -- no --> E["instant apply toast + Default hints refresh"]
  D -- yes --> F["warning names the component, for example worker"]
  F --> G["progress bar counts to reload completion"]
  G --> H["toast saved"]
  B --> I["per-field reset or Reset all"]
  I --> J["values revert to defaults and are saved"]
```

### J6 - Stats tab (live and historical)
```mermaid
flowchart TD
  A["Stats tab opens"] --> B["open WebSocket /ws/stats"]
  B --> C{"WebSocket connected?"}
  C -- yes --> D["receive tokens/sec + counts + elapsed every 500ms; FPS measured in the browser"]
  C -- no --> E["fallback: 1s polling GET /api/stats"]
  D --> F["update 4 live cards"]
  E --> F
  F --> G["load historical run_stats rows"]
  G --> H["table: run, model, tokens, avg tokens/sec, duration, questions"]
```

### J7 - History management and export
```mermaid
flowchart TD
  A["History tab: run cards"] --> B["click card: bank filtered to run"]
  A --> C["delete icon: confirm dialog"]
  C -- cancel --> A
  C -- confirm --> D["DELETE /api/runs/id: run + questions + run_stats removed"]
  A --> E["export HTML or DOCX"]
  E --> F["download file: HTML page or DOCX header + question/answer table"]
```

## 4. Sequences of the core operations
### S1 - Generate via LFM3 (outline-driven, threading)
```mermaid
sequenceDiagram
  participant U as Owner
  participant F as UI
  participant B as FastAPI
  participant D as SQLite
  participant W as threading.Thread
  participant O as Ollama daemon
  U->>F: submit run (sections, types, per_section, language)
  F->>B: POST /api/documents/{id}/generate
  B->>D: insert generation_runs + jobs row
  B->>W: spawn thread run_pipeline(job_id)
  B-->>F: { ok: true, data: { run_id, job_id } }
  W->>D: load doc_structure from app_state
  loop per section from the outline
    W->>O: chat via ollama-python, num_ctx=4096
    O-->>W: JSON question draft + token metadata
    W->>W: parse + validate schema
    W->>D: insert questions row
    W->>D: update job progress + run_stats tokens/duration
    F->>B: WS /ws/stats (or GET /api/jobs/{id})
    B-->>F: Question X of N + stage + elapsed + tokens/sec
  end
  W->>D: run done + job done + run_stats final
```

### S2 - Outline build (long document)
```mermaid
sequenceDiagram
  participant W as threading.Thread
  participant O as Ollama daemon
  participant D as SQLite
  W->>D: load extracted text + chunks
  loop per chunk (only if the document is long)
    W->>O: summarize chunk (short prompt)
    O-->>W: summary
  end
  W->>O: build outline from summaries (hierarchical)
  O-->>W: outline JSON (sections + summaries)
  W->>D: store doc_structure in app_state
  W->>D: update job stage to outline done
```

### S3 - Settings save with a restart-required group
```mermaid
sequenceDiagram
  participant U as Owner
  participant F as UI
  participant B as FastAPI
  participant D as SQLite app_state
  participant W as threading.Thread
  U->>F: edit value + Save
  F->>B: PUT /api/settings { key, value }
  B->>D: upsert key + updated_at
  B-->>F: { ok, data: { restart_required: [component] } }
  F->>U: warning naming the component + progress bar
  B->>W: reload signal for the named component
  W->>D: heartbeat state reloading, then ready
  F->>B: GET /api/settings/reload-status (poll)
  B-->>F: progress 0..100
  F->>U: toast saved
```

### S4 - Cancel a run
```mermaid
sequenceDiagram
  participant U as Owner
  participant F as UI
  participant B as FastAPI
  participant D as SQLite
  participant W as threading.Thread
  U->>F: cancel button
  F->>B: POST /api/jobs/{id}/cancel
  B->>D: jobs.status = cancelled
  B-->>F: { ok: true }
  W->>D: check status before the next step
  W->>W: status is cancelled, stop
  F->>U: toast cancelled
```

### S5 - Stats WebSocket
```mermaid
sequenceDiagram
  participant F as UI (Stats tab)
  participant B as FastAPI
  participant D as SQLite
  participant W as threading.Thread
  F->>B: WS /ws/stats
  B-->>F: WS accepted
  loop every 500ms while a run is active
    B->>D: read job progress + run_stats + heartbeat
    B-->>F: { tokens_per_sec, done, total, elapsed, stage }
  end
  W->>D: run done
  B-->>F: { final: true, stats }
  F->>B: WS close
  F->>B: GET /api/stats?run_id=...
  B-->>F: historical run_stats rows
```
The `ui_fps` value is measured in the browser with requestAnimationFrame and rendered next to the server values; it never travels over the socket.

## 5. UML (class / component)
```mermaid
classDiagram
  class LLMClient {
    <<interface>>
    +ask_json(system_prompt, user_prompt, max_tokens, temperature) string
    +health() bool
    +describe() string
  }
  class OllamaClient {
    -string host
    -string model
    -int num_ctx
    +ask_json() string
    +health() bool
    +list_models() list
  }
  class MockClient {
    +ask_json() string
  }
  class make_llm_client {
    <<factory>>
  }
  class SettingsService {
    +get(key) any
    +set(key, value) restart_components
    +defaults() dict
    +reset(key_or_all) none
    +RESTART_GROUPS() dict
  }
  class ModelRegistry {
    +lfm3_tags() list
    +current() dict
    +select(model) none
  }
  class Pipeline {
    +run_ingest(job_id)
    +build_outline(doc_id) dict
    +run_generate(job_id, llm)
    +run_delete(doc_id)
  }
  class JobRunner {
    +spawn(job_id, fn)
    +cancel(job_id)
    +heartbeat()
  }
  class StatsService {
    +live(run_id) dict
    +historical(run_id) list
    +persist(run_id, stats) none
  }
  class Launcher {
    +ensure_venv()
    +install_deps()
    +banner()
    +menus()
    +consent_download(label) bool
    +ask_host_port()
    +summary()
  }
  LLMClient <|.. OllamaClient
  LLMClient <|.. MockClient
  make_llm_client ..> LLMClient
  Pipeline ..> LLMClient
  Pipeline ..> SettingsService
  Pipeline ..> JobRunner
  JobRunner ..> StatsService
  ModelRegistry ..> OllamaClient
  Launcher ..> ModelRegistry
  Launcher ..> SettingsService
```

## 6. Entity states (state machines)
```mermaid
stateDiagram-v2
  direction LR
  [*] --> queued
  queued --> running
  running --> done
  running --> failed
  queued --> cancelled
  running --> cancelled
```
(jobs; generation_runs use the same states minus `queued to cancelled`.)

```mermaid
stateDiagram-v2
  direction LR
  [*] --> uploaded
  uploaded --> processing
  processing --> outline_ready
  outline_ready --> ready
  processing --> failed
  ready --> deleting
  failed --> deleting
```
(documents)

```mermaid
stateDiagram-v2
  direction LR
  [*] --> starting
  starting --> ready
  ready --> reloading
  reloading --> ready
```
(worker_state, stored in app_state under `worker`.) There is no evidence state: the evidence check does not exist in v3.0.

## 7. ERD (mirrors db.py SCHEMA exactly)
```mermaid
erDiagram
  DOCUMENTS ||--o{ JOBS : has
  DOCUMENTS ||--o{ GENERATION_RUNS : feeds
  DOCUMENTS ||--o{ DOCUMENT_CHUNKS : indexes
  GENERATION_RUNS ||--o{ JOBS : tracked_by
  GENERATION_RUNS ||--o{ QUESTIONS : produces
  GENERATION_RUNS ||--o| RUN_STATS : records
  DOCUMENT_CHUNKS ||--|| DOCUMENT_CHUNKS_FTS : full_text_index

  DOCUMENTS {
    text id PK "doc_ + uuid"
    text filename
    text ext
    integer size_bytes
    text sha256 UK
    text stored_path
    integer pages
    integer chunk_count
    text language "ar|en"
    text status "uploaded|processing|outline_ready|ready|failed|deleting"
    text error
    text created_at
  }
  DOCUMENT_CHUNKS {
    integer id PK
    text document_id FK
    integer seq
    text text
    text text_norm "C24: normalized Arabic text (diacritics folded)"
    text section_title
    integer page
    text created_at
  }
  DOCUMENT_CHUNKS_FTS {
    text text_norm "indexed column (COALESCE(text_norm, text))"
    text section_title "indexed column"
  }
  JOBS {
    text id PK "job_ + uuid"
    text kind "ingest|generate|delete"
    text document_id FK
    text run_id FK "nullable"
    text status "queued|running|done|failed|cancelled"
    text stage "extract|outline|generate"
    integer progress "0..100"
    integer done_units
    integer total_units
    text error
    text created_at
    text finished_at
  }
  GENERATION_RUNS {
    text id PK "run_ + uuid"
    text document_id FK
    text model "lfm3 tag"
    text sections "JSON array of outline section ids"
    text types "JSON array"
    integer per_section
    text language "auto|ar|en"
    integer total_planned
    integer done
    integer skipped
    text status "queued|running|done|failed|cancelled"
    text created_at
  }
  QUESTIONS {
    integer id PK
    text run_id FK
    text section_id
    text topic
    text qtype "mcq|true_false|short_answer|essay|fill_blank"
    text question
    text options "JSON array or NULL"
    text answer
    text source_chunk_id
    integer source_page
    text created_at
  }
  RUN_STATS {
    text run_id PK, FK
    integer tokens_generated
    real tokens_per_sec_avg
    integer duration_seconds
    integer questions_generated
    integer questions_skipped
    text created_at
  }
  APP_STATE {
    text key PK "settings.* | worker | ui.theme | ui.language | doc_structure:doc_id"
    text value
    text updated_at
  }
```
Rules kept: plural snake_case tables (app_state and run_stats follow the existing names), id + created_at everywhere (app_state uses key + updated_at), foreign keys cascade on delete, indexes on `jobs(document_id)`, `jobs(run_id)`, `generation_runs(document_id)`, `questions(run_id)`, `document_chunks(document_id)`.

`document_chunks_fts` is an FTS5 virtual table over `document_chunks(text_norm, section_title)` using the external-content form with `tokenize='unicode61 remove_diacritics 2'` (C24: `text_norm` is the Arabic search form computed by `shared/text.normalize_arabic` at insert time - harakat/tatweel stripped, alef variants and alef maqsura unified - while `document_chunks.text` keeps the original characters for display; the index is kept in step by the insert/delete/UPDATE triggers, and existing v3.0 files are upgraded idempotently at every launch by `init_db.ensure_chunks_fts_norm` with a full index rebuild).

Migration (executed by F00): drop `generation_runs.backend`, drop `questions.evidence_state` and `questions.grounded`, create the FTS5 virtual table, create `run_stats`, and delete `data/qdrant/` through the migration script (R7.Q26) with a `--dry-run` preview flag.

app_state key registry (authoritative):
- `settings.generation.max_sections` (10), `settings.generation.max_per_section` (5), `settings.generation.per_section_default` (1), `settings.generation.*` (temperature, retry count, max tokens per type)
- `settings.chunking.*` (size, overlap, minimum lengths; restart required)
- `settings.retrieval.top_k` (compatibility key, unused by default)
- `settings.evidence.enabled` (compatibility key, ALWAYS false - C16: true is rejected with 400)
- `settings.model.name` (lfm3:1.7b; C16: MIRROR only - the source of truth is selection.json, written atomically by models_service.apply_model for both switch paths), `settings.model.num_ctx` (4096), `settings.model.ollama_host` (C16: validated scheme/hostname/bracketed-IPv6/port; a non-loopback/private value is accepted with a data-leaves-machine warning)
- `ui.theme` (dark or light), `ui.language` (en or ar)
- `worker` (heartbeat and state)
- `doc_structure:<doc_id>` (outline JSON, written with ensure_ascii=False; a corrupt or non-object value reads as "no outline"; C24: the key is deleted in the SAME transaction that deletes the document, and a re-ingest drops it before the new outline is built)

## 8. API Contract
Unified response shape for every endpoint: an object with the keys `ok` (bool), `data` (payload) and `error` (message or null). List endpoints that can grow return `total`.

| Method | Path | Role | Request | Response (data) | Errors |
|---|---|---|---|---|---|
| GET | /api/health | local user | none | api ok, worker_alive, worker_state, ollama (reachable, model_present) | none |
| POST | /api/documents | local user | multipart file | document_id, job_id, message (duplicate path included) | 400 extension or size |
| GET | /api/documents | local user | none | list of documents + total | none |
| DELETE | /api/documents/:doc_id | local user | none | deleted: true | 404 |
| POST | /api/documents/:doc_id/generate | local user | sections[], types[], per_section, language | run_id, job_id | 400 limits or empty, 409 document not ready |
| GET | /api/jobs/:job_id | local user | none | status, stage, progress, done_units, total_units, "Question X of N" | 404 |
| POST | /api/jobs/:job_id/cancel | local user | none | cancelled: bool | 404 |
| GET | /api/runs | local user | optional document_id | run cards incl. model, counts, duration, avg tokens/sec + total | none |
| GET | /api/runs/:run_id/questions | local user | optional after=0 | incremental question rows + total | 404 |
| DELETE | /api/runs/:run_id | local user | none | deleted: true (questions and run_stats cascade) | 404 |
| GET | /api/runs/:run_id/export | local user | format=html or docx | file download (HTML page or DOCX header + table) | 404 |
| GET | /api/settings | local user | none | groups[] with key, value, default, restart_required | none |
| PUT | /api/settings | local user | key, value | updated key + restart_required[] (C16: only when the effective value changed - a no-op write reports [] and starts no reload) + warnings[] (non-private ollama_host; C17: "could not verify the tag" when the daemon is down) + reload_started | 400 unknown key or out of range; 400 MODEL_NOT_INSTALLED (C17: model.name not installed - no silent pull, FR-10) |
| POST | /api/settings/reset | local user | key, or all: true | reset keys + restart_required[] (C16: real changes only) + warnings[] + reload_started | 400 |
| GET | /api/settings/reload-status | local user | none | progress, state (C18: a ready worker always reports progress 100 - the idle state never hangs a progress-waiting client) | none |
| GET | /api/models | local user | none | lfm3_tags[], current (model), ollama_reachable | none |
| POST | /api/models/select | local user | model | model + reload_started (+ warnings[] C17) | 400 MODEL_REJECTED; 400 MODEL_NOT_INSTALLED (C17: not installed - run: ollama pull) |
| POST | /api/models/select | local user | model | current + reload_started bool | 400 unknown model (not lfm3*) |
| GET | /api/stats | local user | optional run_id | historical run_stats rows + total | 404 unknown run_id |
| WS | /ws/stats | local user | none | tokens_per_sec, done, total, elapsed, stage every 500ms; final: true at the end | origin rejected |

## 9. Page Map
| Page | Path | API used | States |
|---|---|---|---|
| Generate | #/generate | POST/GET documents, POST generate, GET jobs, POST cancel | upload / configuring / running / done / error |
| Question bank | #/bank | GET runs, GET questions | filters active / empty / loaded |
| Stats | #/stats | WS /ws/stats, GET /api/stats | live / ws-fallback / historical |
| Settings | #/settings | GET/PUT/reset settings, reload-status | clean / dirty / saving / reloading |
| History | #/history | GET runs, DELETE runs, GET export | cards / empty / deleting / exporting |
| Header | all tabs | GET models, POST models/select, GET health | badge + reachability dot + tag menu |

## 10. Security Boundaries (feeds the security tests)
| Boundary | Rule | Verified by security test |
|---|---|---|
| Local exposure | default bind 127.0.0.1; a wider host only through the explicit Launcher question (no API key by decision R4.Q10) | sec_host_binding_probe |
| Upload input | extension allowlist + 500MB cap + sha256 dedupe + `Path(name).name` sanitization | upload_bypass_probe, path_traversal_probe |
| SQL | parameterized queries only, including FTS5 MATCH input | sec_fts_query_injection, sec_bank_search_injection |
| XSS | all UI rendering escapes; free-text search, model names and generated questions are treated as text | sec_bank_xss_probe, sec_generation_output_escaped |
| Prompt injection | document text is data inside the prompt; outputs are schema-validated before storage | sec_outline_prompt_injection_probe, sec_generation_prompt_injection_probe |
| Secrets | none in source; the Ollama host is configuration, not a secret | sec_secrets_scan |
| Downloads | nothing downloads without consent [y/N] | sec_consent_gate |
| Model choice | the server rejects any model name not matching lfm3* | sec_model_select_rejects_non_lfm3 |
| WebSocket | same-origin only, no auth (local) | ws_origin_probe |
| Global | baseline headers, no cookies (no auth by design), error pages leak nothing | global security suite |

## 11. The Expected Final Shape
DocQA v2.0.0 opens with a cyan block-letter DocQA banner and `DocQA v2.0.0 - LFM3 Engine` in the terminal, walks the owner through the device menus and the LFM3 tag menu (`lfm3:1.7b` recommended), asks consent before any download, takes host/port last, starts the threading worker and the server, opens the browser, and prints an end-of-run summary.

The web UI shows five tabs on a 135deg charcoal gradient with a faint cyan halo (a light paper gradient is selectable in Settings). The Generate tab centers an upload card of about 640px (500MB cap) surrounded by a 3-6% opacity scatter of the word "DocQA"; runs show "Question X of N", the stage (extract, outline, generate) and elapsed time. The Question bank filters by type, free text and document. The Stats tab shows four live cards (UI FPS, tokens/sec, done/total, elapsed) over a historical run_stats table, driven by a WebSocket with a 1s polling fallback. Settings groups expose every mutable value with default hints, per-field reset, reset-all, and restart-required warnings with progress bars. History lists one card per run (document, model, date, status, duration, count, avg tokens/sec) with a confirm-cascading delete. The header carries an LFM3-only badge with a reachability dot and a tag menu that reloads the worker with a progress bar. Export produces the existing HTML plus a DOCX with a header and a question/answer table. `Test.py` covers every part, and the owner merges `lfm3-v3` into `main` only after a green full run on his machine. The dashboard has no charts (STYLE_GUIDE section 7).

## Changelog

### v2.0.0
- Launcher: ASCII banner + plain "Welcome to DocQA" shown once; "Keep this selection" starts immediately with zero prompts; quiet console (no access/INFO logs, uvicorn `--no-access-log`).
- Backend: monotonic weighted progress (`services/progress.py`), live thinking stream (`think=True` with per-host/model fallback), nullable `questions.thinking` column with a safe migration, `live.thinking` / `current_question_index` in `/api/jobs/{id}`.
- UI: no page scroll on any tab (lists scroll inside containers); redesigned Generate (one setup card + Generated questions card with progress, timer, tok/s, Cancel); model-loading banner that blocks Generate until ready; live "Thinking" card and "Show thinking" toggle; centered values, capitalized English labels, start-aligned search bars; one-screen Settings (card grid, sticky action bar, tooltips instead of raw keys); responsive Desktop / Tablet / Phone.
- Version strings changed to 2.0.0 everywhere user-facing (the SQLite `schema.version` marker is internal and unchanged).
