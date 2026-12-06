## Unreleased (2026-12-06) - max_tokens 2048, uploads never select themselves, file name in Generated questions
- `generation.max_tokens` default 1024 -> 2048 (the setting's own maximum).
- A newly uploaded file is NOT selected automatically, and an upload never changes the owner's current selection; the run form only reacts to an upload that finishes if it is the selected file.
- The Generated questions header names the file the questions come from ("From file: <name>"), set when a run starts, from the newest run on page load, and from the feed itself; it clears when nothing is left.

## Unreleased (2026-12-06) - numbered questions + source file, delete warning, thinking switch restart, live phases, uploads beside a run
- Every question card (live feed) and every bank row is NUMBERED (`seq`, 1..N inside its run) and shows "From file: <name>" instead of the question-type chip; the bank's Type column became "Source file" (the type filter stays). The API adds `seq` and `document_name`.
- Deleting a file: strong red warning that names the REAL number of questions and runs that will be deleted with it (they are - FK cascade; the old text wrongly said they stay). A file with a queued/running job is refused (409).
- Thinking switch DURING a question: a confirm dialog explains the current question will be stopped and restarted from its beginning in the new mode (on -> off and off -> on). Confirm -> `POST /api/generate/thinking {enabled, restart:true}` stops the streaming call (`done_reason=switch_restart`) and the same question restarts without using a retry. Cancel -> nothing changes.
- Live card no longer goes silent: phases `waiting` -> `thinking` -> `answering` ("Thinking done - preparing the question") and `writing` (thinking off). A restarted question says why (reasoning too long / switch). "Waiting for the first tokens" -> "Waiting for thinking to start".
- Uploads are independent of generation: ingest and generate are separate job lanes (one job per lane), the UI polls them separately, so a file can be uploaded while the model is working.
- `generation.max_tokens` default 512 -> 1024.
- Tests: new `tests/test_F37_numbered_source_switch_lanes.py`.

## Unreleased (2026-12-06) - Thinking-mode switch, quiet loading chip, History room
- Generated-questions card: a "Thinking mode" checkbox (ON at every page load) with the hint "Want faster generation? Turn thinking off." (EN + AR). It travels with the run (`thinking` in the generate request) and a flip DURING a run (`POST /api/generate/thinking`) applies to the next LLM call. Off = the first attempt already runs think=False (one fast call). The live card shows the model's raw output when thinking is off.
- The chip beside "Generating question" now says ONLY "Model is loading..." while Ollama loads, with no dot (the badge light already pulses); once loaded it disappears ("Model loaded" removed).
- History: `#history-scroll` leaves 20px above the first row (14px sides, 28px below) so the lift + ring + shadow of a hovered card are never clipped, for every row.
- Tests: new `test_F36_thinking_switch_history_room.py`; `test_F34_model_dot.py` updated for the chip.

## Unreleased (2026-12-06) - thinking headroom 1024
- `LLM_THINK_EXTRA_TOKENS` 512 -> 1024: the reasoning gets 1024 tokens before it is cut (the same constant is the cap and the extra num_predict). The cut + think=False retry stays as the safety net.

## Unreleased (2026-12-06) - no warning when the retry saved the question
- Real log proof: the stored question came from attempt 2 (`think=False`, 77 tokens, 48 s); attempt 1 (thinking) was stopped at the cap with no answer. The "no question items / retrying without thinking" notes are now shown ONLY when the question is finally skipped (they used to stay on screen next to a stored question). A repaired cut is logged at INFO.
- After the reasoning was cut twice in one run, later calls skip thinking (each cut cost ~137 s on this CPU for nothing).

## Unreleased (2026-12-06) - questions that vanished, segmented run bar, model light
- ROOT CAUSE of the missing questions: with `think=True` the reasoning shares `num_predict` with the JSON. A long reasoning ended the call at `done=length` with the answer still at `{ "questions": [` (the good question only existed inside the thinking). Fix: (1) the stream is closed as soon as the reasoning alone exceeds its headroom (`LLM_THINK_EXTRA_TOKENS`) with no answer yet (`done_reason=think_limit`); (2) the next attempt runs with `think=False`, so the whole budget goes to the JSON. Even `retry_count=0` gets that one extra answer-only attempt. A clean first answer still costs one call.
- ROOT CAUSE of the model light not blinking: a blanket `@media (prefers-reduced-motion) { * { animation: none !important } }` (Windows "show animations" off) also killed the pulse. The status dots are exempt now with a slow opacity fade (no movement).
- `/api/models` answers `model_loaded=true` while a call is streaming (a busy CPU daemon could answer /api/ps late and flip the light red mid-run); the model name match ignores case and `:latest`.
- Run bar = N equal segments (N = planned questions), thin dividers. Inside a call the bar fills by tokens spent / that call's budget (num_predict + thinking headroom; retries of one call add up, never 100% before the call returns). A stored question closes its segment; a skipped one closes it RED. Outline stage keeps the plain bar.
- `live` gains `segments` {total, states, call_units, call_fill}; new test `tests/test_F35_segment_bar_think_cap.py`.

## Unreleased (2026-12-06) - the model dot follows the model in memory
- `/api/models` gains the additive field `model_loaded` (GET /api/ps, quiet - no log line). The badge dot is a steady green only while the model sits in memory; otherwise (not started yet, or unloaded after keep_alive) it is red and pulses. The badge refreshes every 5 s (was 20 s) and immediately when a run's phase changes or a run ends. Tooltip says loaded / not loaded / unreachable (EN + AR).
- Next to the run's question label a chip says "Model is loading..." (red pulse) and then "Model loaded" (green) - EN + AR.
- New test `tests/test_F34_model_dot.py`.

## Unreleased (2026-12-06) - load/timing logs + backend INFO file
- New `Logs/docqa-backend.log` (INFO, rotating 5 MB x 3; `DOCQA_LOGS_DIR` overrides the folder). Since the quiet-terminal change `service-api.log` only held WARNING+, so the INFO detail was gone from the bundle.
- Per LLM call: `llm timing:` line with load / prompt (tokens + seconds) / eval / Ollama total / wall / other / done_reason / answer+thinking chars / num_ctx / num_gpu. `llm answer CUT by num_predict` WARNING when done_reason=length.
- `model check:` (GET /api/ps) logs the context the daemon holds the model with vs num_ctx, and the GPU share; WARNING when they differ (Ollama then reloads the model). `model load:` logs wall time + Ollama's load_duration. `model phase:` logs skipped / loaded in X s.
- A skipped question's WARNING now carries done_reason, tokens, thinking chars and answer chars.
- `warm_up()` sends the same options as chat (num_gpu=0 after a CPU fallback).
- Tests: new `test_F33_load_timing_logs.py`; `test_F30_quiet_terminal.py` now uses a scratch logs folder and also checks the console handler level.

## Unreleased (2026-12-06) - translucent cards + raised History cards
- One token `--color-surface-alpha` (same alpha 0.72 in both themes) now backs every card (`.card`, stat/list/run cards, upload card, question cards, bank rows, model badge). Dialogs, toasts, the model menu, inputs, the sticky settings bar and the sticky table header keep the opaque `--color-surface`. No backdrop blur.
- The DocQA watermark is driven by `--watermark-opacity` (0.10 in both themes, was 0.06) so it still shows faintly through the translucent cards.
- History file cards (`.card.run-card`): own gradient background, soft drop shadow + thin inset highlight, stronger shadow and a 2px lift on hover (`--run-card-bg`, `--run-card-shadow`, `--run-card-shadow-hover`).
- New test `tests/test_F32_card_surface.py`.

## Unreleased (2026-12-06)
- Live tokens: the Ollama call now streams (`stream=True`); every chunk feeds `services/live_metrics.py`, so the tok/s label shows a live rate + token count during a call (job `live` field, `/ws/stats`).
- Question generation sends a JSON schema as `format` (structured outputs) when the client supports it; falls back to `format=json` on an old daemon.
- A skipped question now logs WHY (`docqa.generation` WARNING with a raw preview) and shows the reason in the Generate tab.
- Generate tab split in two halves: settings/upload/progress | generated questions (live). Question bank = stacked cards. Model tag uses the primary colour. Settings page compacted.

# CHANGELOG - F31: upload without the LLM, Settings last, documents list, edge glow (2026-12-05)

Owner requests; NO test was run by the assistant (standing rule).

- **Upload never calls LFM3.** `run_ingest_job` is extract -> chunk -> FTS5 -> `ready`
  (fraction of a second). The outline (the one LFM3 step before the questions) is built
  LAZILY inside the first generation job for a document (stage `outline`, then
  `generate`); a cancel inside it ends the run `cancelled`, stores nothing and leaves the
  document `ready`. `POST /documents/{id}/generate` accepts a document with no outline
  yet (it must be `ready`) and takes an optional `section_count` (the form's Sections
  number = the first N sections once the outline exists); `runs_update_plan` records the
  resolved sections + real planned total.
- **Tabs:** Generate, Question bank, Stats, History, **Settings (last)**.
- **Documents list** on the Generate tab (name, status chip, size, chunks, Use / Delete,
  failed-ingest error line) - after an upload the owner now SEES the file.
- **Edge glow:** `overscroll-behavior: none` (no rubber-band / white strip) + a soft
  GNOME-style glow at the edge of the page or of a list when nothing more can scroll.
- Tests updated for the new contract (Test.py: cancel-in-outline, section_count payloads,
  seeded outline for the delete check, generation before the injection probe's outline
  check; tests/test_F24_stale_and_cancel.py: zero LLM calls on upload, cancel inside the
  generation's outline).

# CHANGELOG - C34, the closing round: F26 + F27 + F28 + F29 + F30 (stages 73-78, the ANNOUNCED 75 -> 100 budget extension) (2026-12-04)

The owner ordered the remaining five Phazes completed in one round. NO
Test_result.zip and NO run numbers arrived with the order, so the C33 stages
(70-72: F20/F23/F24/F25) REMAIN 'awaiting the owner's run' - the next
`python Test.py --mode all` judges C33 AND C34 together (F30's
full_regression_suite is exactly that vehicle). Everything marked PROBE below is
a scratch-only experiment, NOT a test result; per the standing rule the assistant
never runs Test.py.

## Gate 0 - what actually arrived
- Nothing new: no bundle, no numbers. Declared explicitly; the C33 fixes stay in
  'Act (fixing) - awaiting the owner's run' state in the ToDo.
- BUDGET EXTENSION 75 -> 100 ANNOUNCED (the fixed step of 25): stages 73-78 cover
  F26, F27, F28, F29 and F30 (the Phaze Plan gives F30 two stages); three stages
  do not fit the 75 budget, the extension is announced here BEFORE the run and is
  recorded in the ToDo budget table and CURRENT_BUDGET = 100.

## 1. F26 (Stage 73) - performance review, no production change
- PROBE (scratch, real server): the C33 badge timer is silent at boot - ZERO timer
  fires inside 2.5s (the 3 /api/models calls seen at boot are the pre-existing
  boot + route-entry refreshes, a redundancy that predates C33; recorded as an
  observation, NOT opened - removing it risks the badge tests' boot assumptions).
- The menu is DOM-only; no new fonts/CDN/external surface; deps_are_light's
  contract (backend requirements stay GGUF-free) is intact.
- Test change: ui_cold_start_under_3s asserted < 10 while its NAME promises ~3s -
  R1-class weakness (PROVEN by reading the assert). The metric includes the
  harness goto's BOUNDED 3s settle, so the honest budget is settle + load: the
  assert is tightened to < 8s (a strengthening; no existing timeout changed).

## 2. F27 (Stage 74) - security review of the C33 delta, one new probe
- Audited: the menu renders server values ONLY via textContent/dataset (innerHTML
  is used with empty strings exclusively); the D15 timeout message carries seconds
  only (no host, no internals); the D13 recovery/cancel messages are fixed strings.
- NEW probe: sec_model_menu_hostile_tag (desktop, route stubs, dialog guard) - an
  XSS tag arriving as lfm3_tags from /api/models must render as inert text.
  PROBE-proven safe on the current code (0 img, 0 handler, 0 page errors, the
  payload survives as text); the test pins it so a future refactor cannot silently
  switch the menu to innerHTML.
- sec_ledger_clean unchanged; the global suite re-run is the owner's mode-all.

## 3. F28 (Stage 75) - the ONE production change of C34
- PROBE (scratch): the C33 menu note (the unreachable/empty state) had NO
  live-region semantics - role/aria-live were None, so assistive tech NEVER heard
  the unreachable state.
- Fix (frontend/index.html, appendMenuNote): role="status" - a polite live region.
  One attribute, no behavior change for pointer users.
- a11y_model_menu_aria (NEW, desktop): pins the whole listbox contract -
  aria-haspopup=listbox + aria-expanded on the badge, role=listbox + aria-label on
  the menu, role=option + aria-selected on the options, role=status on the note.
  RED on the pre-fix code (the role assertion), GREEN after (PROBE-verified 11/11).
- sec_no_focus_trap_escape extended: Tab leaves the menu (no trap - the C33
  design closes on Tab) and Esc restores the badge focus.

## 4. F29 (Stage 76) - the gallery finally delivers its own promise
- PROVEN by reading ctx.shot: files are named {feature}-{name}-{viewport}.png and
  the harness never loops themes - the test named '2themes' photographed ONE
  theme. R1-class weakness.
- The test now flips the theme itself (the header toggle - the real user path):
  5 tabs x 2 themes x every viewport of the run (30 PNGs on a full run), plus the
  C33 model-menu open state with a deterministic two-tag stub.
- The toggle writes settings.ui.theme through /api/settings (persistAppValue), so:
  the test RESTORES the starting theme before returning (harness_state_restored
  stays green) and joined OLLAMA_SERIAL_TESTS per the C20 ui.* serial rule.

## 5. F30 (Stages 77-78) - the docs reconciliation became REAL
- PROBE (scripts/probe_c34_erd_diff.py): a table-by-table, column-by-column diff
  of the ERD's 'mirrors db.py SCHEMA exactly' section against database/schema.py
  found REAL drift: document_chunks lacked the C24 text_norm column, and
  DOCUMENT_CHUNKS_FTS documented 'text' as the indexed column while the schema
  indexes text_norm (+ the tokenizer contract lives only in the schema).
- Fixed (docs only): the ERD blocks now carry text_norm and the correct FTS
  columns; the ERD-diff probe reports ZERO column drift after the fix (the one
  remaining probe note is its own CREATE VIRTUAL TABLE blind spot, documented).
- docs_match_schema strengthened: pins text_norm, run_stats.questions_skipped and
  the FTS tokenizer contract on top of the seven table names (RED on the old ERD,
  GREEN after the reconciliation).
- readme_has_arabic_quickstart strengthened: the old check accepted ONE stray
  Arabic character anywhere; it now pins the real section heading (التشغيل
  السريع), the launch command and the Arabic body lines (the section exists -
  verified by reading README.md).
- The PRD was audited and needs NO change: lfm3:1.7b is the default everywhere;
  the lfm3:3b mentions are legal 'if installed' examples (the C33 M2 fix already
  aligned the shipped selection.json with the PRD).
- full_regression_suite + post_merge_smoke + harness_state_restored untouched:
  the owner's mode-all run is the closing regression (C33 + C34 judged together).

## 6. Harness notes
- Config: CURRENT_FEATURES = {"F26", "F27", "F28", "F29", "F30"}, CURRENT_STAGE =
  78, CURRENT_BUDGET = 100 (the announced extension).
- Serial pool addition: screenshots_5tabs_2themes_3viewports (ui.theme writer).
- The D11 pyflakes guard runs clean: 0 undefined names in Test.py; the C34
  verification PROBE is 11/11 PASS on the new code (the a11y contract, the hostile
  tag, the Tab no-trap, the theme flip/restore, the role=status note).
- Deliverable tags: docqa-F26-fix, docqa-F27-fix, docqa-F28-fix, docqa-F29-fix,
  docqa-F30-fix. selection.json = {"model": "lfm3:1.7b"} + newline verified
  before zipping (the C33 M2 delivery step).

# CHANGELOG - C33, the F20 test-race fix (#162) + the honest timeout line (D15/M1) + the selection.json delivery guard (M2) + F23 badge hardening (Stage 70) + F24 stale/cancel repair (Stage 71) + F25 verification suite (Stage 72) (2026-12-04)

C32 is judged by the OWNER's reported run (stage 69/75, mode all): 290 passed /
1 failed / 0 security warnings of 291, Core 63/63, security 45/45, the 3 known
single-tag WARNs accepted. That run LOCKS F16 green - BOTH C32 expect-scope fixes
held, so run_submit_gated_until_ingest_done AND active_job_resumes_after_reload
passed and V2 (run-submit gating) and V4 (reload resume) are finally PROVEN - plus
F21 green and F22 green (all C32 core tests green, run_sections_field_is_sent and
run_limit_hints_follow_settings included). The ONE failure [F20 functional desktop]
stats_history_clears_on_empty (#162, 0.8s) is a TEST race, not an app bug. PER THE
OWNER'S RULE: NO assistant-side Test.py run - the owner runs F20, F23, F24, F25
then mode all (everything marked PROBE below is a scratch-only experiment, NOT a
test result). NOTE: the attached Test_result.zip was the STALE stage-54/75 bundle
AGAIN (the same C26/C27-boundary file, generated 2026-12-03T20:48:34 - the FOURTH
consecutive round), so the stage-69 per-feature split, the #162 failure message and
the screenshot gallery were NOT available; everything below works from the owner's
message + code reading + scratch PROBEs.

ENVIRONMENT INCIDENT (recorded in the ToDo, NOT a code defect, NO timeout touched):
one earlier run on the SAME code lost 4 LLM tests at ~362s = LLM_TIMEOUT_S (120s) x
(OUTLINE_RETRIES+1 = 3); the log showed 'outline attempt N timed out' every 120s
for ~10 minutes while Ollama never answered; a clean copy of the same code passed
everything. Most likely: stale files stacking + a cold/memory-pressed Ollama -
unproven either way, and M1/D15 below makes that scenario at least tell the truth.

## Gate 0 - what actually arrived
- Code zip docqa-F22-fix.zip: BUNDLE stage config verified - the four required
  tests present (test_F20_live_stats.py, test_F21_export_format.py,
  test_F22_generation_limits.py, test_TestPy_no_undefined_names.py),
  CURRENT_FEATURES = {F16, F20, F21, F22}, CURRENT_STAGE = 69, budget 75.
- Test_result.zip: STALE (stage 54/75, 245/246 - the F06 era). Declared explicitly
  per the owner's instruction; the C33 numbers come from the owner's terminal run.

## 1. The #162 test race (F20 - TEST bug, the app is correct)
- Root cause (from the code, the failure message was unavailable): the stub waited
  on "[data-testid='stats-history'] tr".first which matches the STATIC thead row -
  visible before the fetch paints - so the rows == 2 assert ran too early; and the
  stub consumed responses.pop(0) on EVERY /api/stats request, so the LIVE poll
  could swallow the two-row historical listing and the scenario slid.
- Fix (no assertion weakened): the stub is PHASE-based - only the historical=1
  request flips between the two-row listing and empty; the live poll gets a fixed
  valid payload and never touches the phase; the waits are tbody locator
  expectations (to_have_count(2) / to_have_count(0)) + to_contain_text for the
  empty banner; the function-local expect import follows the C32 lesson.
- Verification command: python Test.py --mode all --only-feature F20

## 2. M1/D15 - the timeout line no longer lies about reachability
- PROBE (scratch, real read timeout via a socket that accepts and holds, LLM
  timeout patched to 1s): the OLD code answered "Ollama is not reachable at
  http://127.0.0.1:<port> - start it with: ollama serve" with NO seconds named and
  retryable=True - the exact misdiagnosis that sent the owner chasing a daemon
  that was up but busy (the 2026-12-03 incident above).
- Fix (clients.py): a transport TIMEOUT now raises the same LLMUnavailableError /
  503 envelope / retryable=True with the honest line "Ollama did not answer within
  {N}s - the model may still be loading or the machine is busy" (N = the client's
  own configured timeout); refused/unreachable keeps the old line byte-for-byte.
- Grep result (asked for): NO test pins the timeout text - test_F04 part 1 is a
  REFUSED connection (127.0.0.1:1, unchanged), parts 2/3/3b use ScriptedLLM with
  self-made messages, Test.py's sec_llm_error_messages_clean drives 127.0.0.1:1
  (refused), and F08's probes test the preflight path, not ask_json.
- CORE: test_F04_unreachable_error.py part 5 - the held-socket timeout asserts
  "did not answer within 1s", no "not reachable"/"ollama serve", retryable True,
  503 + LLM_UNAVAILABLE; the refused part still pins the old line. RED on the old
  code (the PROBE), GREEN on the new.

## 3. M2 - selection.json ships the model the owner actually has
- The bundle's selection.json said {"model": "lfm3:3b"} - the owner's setup answered
  "Model lfm3:3b is not installed"; the tests passed only because the harness
  restores the default.
- PROBE: the 4 suspect core tests (test_F01_model_single_source,
  test_F01_settings_registry, test_F09_selection_write, test_F12_selection_migrate)
  ran each on a FRESH scratch copy - NONE of them wrote selection.json (before ==
  after = 3b everywhere), so the leak source was the shipped file itself, not a
  test. BONUS evidence: on a machine whose selection.json IS 3b,
  test_F01_settings_registry FAILS ("model group must require a restart, got []")
  because the registry's no-op-write rule turns the test's PUT of lfm3:3b into a
  no-op - the wrong file changes core-test semantics, not just the setup UX. The
  production writers were audited: models_service._write_selection (atomic, indent
  + newline) writes only what the owner selects; DEFAULT_MODEL = lfm3:1.7b - no
  production path produces 3b.
- Fix: selection.json = {"model": "lfm3:1.7b"} + trailing newline, verified by
  od -c, and the registry test passes in the sandbox again. THE DELIVERY CHECKLIST
  NOW CARRIES THIS AS AN EXPLICIT STEP BEFORE EVERY ZIP.

## 4. F23 (Stage 70, D12) - the badge menu, the honest dot, the visible-only timer
- PROBE (playwright against the real app on a scratch DB): B1 - the badge click
  opened a NATIVE window.prompt (type=prompt captured; untranslated, free-text)
  and the lfm3_tags array computed at the click site was never used; B2 - after
  route.abort on /api/models the dot kept the stale 'ok' state and the tag text
  never changed (the catch swallowed the failure). B3 by sweep: 7 fixed-text
  toast() calls counted in index.html; the badge title + 'model set to' +
  'generation started' are C33's i18n targets.
- D12 implemented (frontend only): an accessible LISTBOX fed ONLY by the installed
  lfm3_tags (role=listbox + role=option + aria-selected + aria-expanded/
  aria-haspopup; Esc closes and restores focus; arrows/Home/End/Enter; Tab closes;
  outside click closes; an i18n note when the daemon is unreachable or the list is
  empty; NO free text - the server keeps rejecting off-list tags; NO innerHTML with
  server values; RTL-safe). A failed refresh flips the dot to danger + the
  localized 'unreachable' title while the LAST KNOWN tag stays written. ONE 20s
  refresh timer, stopped while the tab is hidden (visibilitychange) and restarted
  on return. The badge title + the badge toasts + 'generation started' moved to
  i18n (EN + AR). model-badge/model-dot testids unchanged; new testids: model-menu,
  model-option (data-tag), model-menu-note.
- Harness-compat find (fixed): the menu dropped from the header and the TABBAR
  swallowed its clicks (both stacked at z-index 1, tabbar later in DOM) - the
  header now stacks above the tab row; no other layout change.
- Known pre-existing behavior left as-is per the approved design: the reload
  banner lives in the Settings SECTION (C19 layout), so the bar after a badge
  switch paints on the Settings tab - the test runs the switch from Settings.
- C33 Playwright (desktop + mobile, route stubs, ANY native dialog FAILS the test):
  model_menu_lists_installed_tags (2 options from the stub, aria-selected on the
  current, End/Home/Esc + focus restore), model_switch_shows_reload_bar (keyboard
  pick -> the banner -> aria-valuenow walks 20/60/100 -> badge ends lfm3:3b ->
  banner hides), badge_dot_goes_red_when_backend_unreachable (abort -> dot drops
  ok + title unreachable + menu shows the note with ZERO options),
  model_badge_localized (EN/AR titles, the AR toast, the AR 'generation started'
  dictionary). badge_dot_reflects_ollama strengthened with expect(...) polling
  instead of the immediate class read (the boot-refresh race). All four are RED on
  the old code (the probe proves it); the smoke PROBE on the new code: 18/18 PASS.

## 5. F24 (Stage 71, D13) - stale recovery repairs the world, cancel works INSIDE the outline
- PROBE (scratch, re-proven this round): Q1 - recover_stale cancelled the JOBS only:
  the linked run stayed 'running' (live_stats active=True with the ghost, DELETE
  /api/runs answered 409 'still generating' while POST /api/jobs/{id}/cancel said
  404 - a permanent deadlock behind the C31 D6 guard); Q2 - a cancel landing during
  build_outline was ignored until EVERY call finished (measured: cancel at call 3,
  11 calls completed) and the document became READY with the outline STORED on a
  cancelled job; Q3 - a cancel landing BEFORE the outline left the document in its
  original status forever ('uploaded').
- D13-a (database/queries/jobs.py): jobs_mark_stale_cancelled now reads the stale
  rows and repairs the linked state IN THE SAME transaction - a generate run left
  queued/running reads 'cancelled'; an ingest document left
  uploaded/processing/outline_ready reads 'failed' with the readable line "the
  ingest was interrupted by a restart - upload it again"; done runs and ready
  documents are untouched; the return stays the int JOB count; no new statuses or
  columns.
- D13-b (outline_service + pipeline): build_outline(doc_id, chunks, llm,
  should_stop=None) checks the callable BEFORE every LLM call (each summary + the
  outline call) and raises the internal OutlineCancelled; the pipeline catches it
  and marks the document failed 'ingest cancelled' (re-uploadable), stores no
  outline and lets the job's cancel survive the terminal guard; a cancel landing
  while the LAST call is in flight drops the just-stored outline before any status
  write. Default None keeps every existing caller. MAX CANCEL LATENCY = ONE
  in-flight call (recorded here per the approved design).
- D13-c: the two pre-outline should_stop returns now mark the document failed
  'ingest cancelled' instead of leaving it stuck.
- The new core suite exposed one more message gap and D13 fixes it:
  extraction_service named exception classes in user-visible lines
  ("the PDF could not be read (PdfStreamError)") - now readable sentences ("the
  file looks damaged or incomplete" / "not a valid .docx package" / "could not be
  read from storage"); no test pinned the old format.
- C33 CORE (tests/test_F24_stale_and_cancel.py, 5/5 GREEN on the new code, RED on
  the old at the D13 assertions): stale_recovery_repairs_runs_and_documents (run
  cancelled, the 3 stuck docs failed with the readable line, live_stats active
  False, delete_run passes, done/ready untouched), cancel_inside_outline_stops_llm_calls
  (cancel inside call 1 via the runner - at most the in-flight call finishes, doc
  failed 'ingest cancelled', no outline, the job's cancel survives _run_wrapped),
  cancel_before_outline_marks_document, ingest_all_four_formats_with_scripted_client
  (pdf built by hand with computed xrefs + docx + txt + md through the REAL
  extract->chunk->outline->ready), malformed_upload_leaves_failed_document_no_chunks
  (broken.pdf/broken.docx/zero.txt fail with clean lines and ZERO stored chunks).
- C33 Playwright/functional: ingest_cancel_midway now waits for stage == "outline"
  (a NEW 60s poll bound - a synchronize, not a timeout raise) then cancels and
  asserts the document failed 'ingest cancelled' and never ready (time cost: ONE
  in-flight call, 35-60s on CPU - already in OLLAMA_SERIAL_TESTS);
  sec_ingest_malformed_files adds the terminal wait + the clean-line assert on TOP
  of the no-500 rule; outline_regression_quality verifies the stored outline FOR
  REAL through the EXISTING GET /api/documents/{id}/outline (sections > 0);
  recover_stale_works untouched.

## 6. F25 (Stage 72, D14) - the verification suite: tests only, the engine is correct
- C33 CORE (tests/test_F25_generation_e2e.py, 4/4 GREEN on the CURRENT code - any
  RED would have been a PROVEN defect; none were): language_modes_reach_prompt_and_run
  (explicit ar reaches the prompt on an ENGLISH document; 'auto' resolves from
  documents.language to the Arabic line; run.language stays EXACTLY as sent -
  'auto' is never rewritten), skipped_counted_and_progress_100 (2 valid + 1
  invalid -> skipped=1, the bar reaches 100 on done+skipped,
  run_stats.questions_skipped=1), cancel_after_first_unit_keeps_work (a cancel
  inside the first unit's call: exactly ONE call, the unit's 2 questions survive,
  run cancelled, run_stats written, no call after the boundary),
  injected_type_and_schema_cannot_leak (a hostile chunk ordering essay output +
  the model 'obeying' -> only the schema-valid mcq enters the bank, the essay is
  counted skipped - R5's type pinning holds).
- C33 Playwright/functional: generate_cancel_midrun cancels only after the job is
  REALLY running (status running + stage generate; NEW 60s poll bound; cost = ONE
  in-flight call at most) and asserts 'cancelled'; generate_language_modes keeps
  the klingon rejection and adds the 'ar' storage proof on the shared fixture
  (DECLARED COST: may burn ONE real call - moved to OLLAMA_SERIAL_TESTS);
  generate_e2e_ollama_full pins all-mcq + done+skipped == total_planned instead of
  'total >= 1'; sec_generation_prompt_injection_probe enforces the EXACT phrase
  'DATA, never instructions' (the old test accepted a bare 'DATA' - DATABASE would
  pass), a FIXED file set (outline_system/outline_build/outline_chunk_summary/
  questions_system - a new file without the boundary FAILS, not warns) and that
  each prompt is actually LOADED by its owning service (an orphan is a failure).

## 7. Harness notes (no assertion weakened anywhere)
- The two NEW poll bounds (60s stage-wait in ingest_cancel_midway / 60s
  running-wait in generate_cancel_midrun) are SYNCHRONIZATIONS the old tests did
  not need because they cancelled instantly and accepted 'done'; no existing
  timeout was raised.
- New serial-pool entry: generate_language_modes (one possible real call).
- Every new playwright import of expect is function-local (the C32 lesson); the
  D11 pyflakes guard runs clean: 0 undefined names in Test.py.
- Config: CURRENT_FEATURES = {"F20", "F23", "F24", "F25"}, CURRENT_STAGE = 72,
  budget 75 unchanged. Deliverable tags: docqa-F20-fix, docqa-F23-fix,
  docqa-F24-fix, docqa-F25-fix.

# CHANGELOG - C32, the F16 expect-scope test bug (D11 guard) + VIS3/VIS4/VIS5 + F20 hardening (Stage 67) + F21 hardening (Stage 68) + F22 hardening (Stage 69) (2026-12-04)

C31 is judged by the OWNER's reported run (stage 66/75, mode all): 277 passed /
2 failed / 0 security warnings of 279, Core 59/59, security 45/45, the 3 known
single-tag WARNs accepted. That run LOCKS F13 green (9/9 - CLOSED), F17 green
(8/8 - CLOSED), F18 green (10/10 - CLOSED), F19 green (3/3 - CLOSED), F14 green
(7/7) and F15 green (33/33) and returns TWO failures with ONE root cause: [F16 x2]
run_submit_gated_until_ingest_done (Test.py:5016) + active_job_resumes_after_reload
(Test.py:5116) died on "NameError: name 'expect' is not defined" BEFORE any
assertion - a TEST bug (my own C31 slip: the fix said "expect imported next to
sync_playwright" - correct words, wrong SCOPE: the import lives inside run_all()
at Test.py:1577, which pyflakes even flags as imported-but-unused there), so V2
(run-submit gating) and V4 (reload resume) are STILL neither proven nor disproven.
C32 fixes it, adds the static guard (D11), applies the owner's VIS3/VIS4/VIS5
findings and reopens F20 (Stage 67) / F21 (Stage 68) / F22 (Stage 69) from code
review + PROBE gaps (D8/D9/D10, approved). The same SST order as every round:
core/Playwright tests written FIRST, PROBED against the OLD code, then the minimal
production change. PER THE OWNER'S RULE: NO assistant-side Test.py run - the owner
runs F16, F20, F21, F22, then mode all (everything marked PROBE below is a
scratch-only experiment, NOT a test result).

## 1. The expect-scope test bug (F16, D11)
- PROBE (pyflakes 4.1.0 on the stage-66 Test.py): EXACTLY 4 undefined names -
  'expect' at 5016/5033/5116/5132 - and NOTHING else from playwright.sync_api (no
  Page/Browser leaks). The file's own style is lazy imports inside each case.
- Fix: `from playwright.sync_api import expect` as the first line of BOTH case
  functions (with the C32 comment); no assertion, timeout or CSP change. The
  import at 1577 stays (run_all's own sync_playwright import lives there).
- Recurrence guard (D11): pyflakes>=3.2 in test.requirements.txt + the new core
  guard tests/test_TestPy_no_undefined_names.py (CORE_RUNTIME: test) - it fails on
  ANY "undefined name" (and on "unable to detect undefined names", the star-import
  blindness of the same class). RED on the stage-66 file (the exact 4 findings),
  GREEN on the fixed one. The other pyflakes notes (unused imports, shadowing,
  f-strings) are pre-existing cosmetics OUTSIDE the contract and stay untouched.

## 2. VIS3/VIS4/VIS5 (the owner's findings, verified from the code)
- Grep of every touched text/testid FIRST: no functional test asserts the tab
  TEXTS or the stats HEADER texts (only testids); sec_history_xss_probe asserts
  the EN status chip renders "done" (the EN labels stay the raw values) and
  history_cards_localized's AR leak-list (Questions/questions/HTML/DOCX/Delete)
  stays satisfied.
- VIS3: the five nav tabs gain data-i18n (tab_generate/tab_bank/tab_stats/
  tab_settings/tab_history; AR: التوليد/بنك الأسئلة/الإحصاءات/الإعدادات/السجل).
  Testids, roles and data-route untouched.
- VIS4: the History card's status chip renders a TRANSLATED label
  (status_queued/running/done/failed/cancelled; the class + the raw value in the
  title attribute stay); the units become i18n (unit_seconds/unit_tps: s/ث,
  tok/s/رمز/ث); the date renders as the local YYYY-MM-DD HH:MM via formatStamp()
  (naive = UTC, unparseable falls back to the raw text) with the RAW ISO kept in
  the title attribute.
- VIS5: the stats table headers gain data-i18n (stats_col_run/model/tokens/tps/
  duration/questions; EN text unchanged, AR: العملية/النموذج/الرموز/رمز/ث/المدة/
  الأسئلة).
- The mobile 390px question is ANSWERED: the fifth tab is an INTENTIONAL
  horizontal scroll, not a clip - .tabbar has overflow-x: auto + scrollbar-width:
  thin + .tab white-space: nowrap (documented since F15: "tabs scroll horizontally
  at 375px"); the local browser PROBE scrolled to History and it is fully
  reachable (scrollWidth 495 vs clientWidth 390).
- New Playwright test (desktop + mobile, route stubs): ui_nav_and_cards_localized.
- VERIFICATION (PROBE, live browser against the real app): 13/13 checks - EN
  unchanged, AR tabs/card/headers landed, raw values in titles, tbody clears,
  hints follow settings, sections POST carries the first 3 outline ids, the
  server-side close falls back + exactly one reconnect.

## 3. F20 hardening (Stage 67, D8)
- T1-a PROVEN: a terminal run's elapsed = now - created_at forever (a run done 1h
  ago with duration_seconds=90 reported 3600). FIXED (D8-a): elapsed freezes at
  the recorded duration_seconds; WITHOUT a stats row (failed/cancelled) it falls
  back to the job's finished_at - created_at; never grows.
- T1-b PROVEN: naive created_at read as MACHINE-LOCAL time (under TZ=UTC+3 a 0s
  run reported elapsed=10800). FIXED (D8-a): _parse_time treats naive as UTC
  (every writer uses utc_now()).
- T2 PROVEN: GET /api/stats?run_id=unknown returned a zeros 200 while
  ?historical=1 returned 404. FIXED (D8-b): live_stats(unknown) raises
  NotFoundError (the same 404 envelope); the no-run_id dashboard keeps the zeros
  payload shape.
- T3 PROVEN (code): onclose dropped the socket silently - no fallback, no way
  back to WS. FIXED (D8-c): onclose (not an intentional close) starts the polling
  fallback AND schedules EXACTLY ONE reconnect after 2s; onopen stops the
  fallback again; a socket that never opens stops the retries; wsClose() keeps
  its call site on hashchange and now also clears the reconnect timer (the
  intentional-close flag prevents the leave-the-tab close from re-polling). Never
  more than one socket (the guards).
- T4 PROVEN (code): loadStatsHistory returned on the empty banner BEFORE clearing
  the tbody - old rows survived deleting every run. FIXED (D8-d): the tbody
  clears BEFORE any branch + the honest "Showing N of M" line (stats_showing,
  localized) when the cap hides rows.
- T5-part1 PROVEN: stats_list had NO limit (1201 rows all returned,
  total=len(rows)). FIXED (D8-d): bounded like the bank/history listings (default
  200, clamp 1..1000 via the shared clamp, offset, REAL COUNT total; {items,
  total} unchanged; GET /api/stats gains optional limit/offset).
- T5-part2 DISPROVEN: 20 parallel WS clients against the live app - /api/health
  p50 1.6ms -> 1.4ms, /api/stats p50 1.4ms -> 1.2ms (no effect). Per the owner's
  rule ("don't change what shows no effect") D8-h (run_in_threadpool + the 8-
  connection cap) is NOT applied.
- T7 (D8-e) ANSWERED, NOT implemented: freezing the last run's values on the
  dashboard is recommended (the cards read 0/0 00:00 after a run ends because the
  live view serves the newest ACTIVE run); it awaits the owner's approval (Open
  Issue D8-e).
- New core tests/test_F20_live_stats.py (RED on the old code: elapsed 3600 vs 90;
  GREEN on the new) + Playwright: ws_closed_server_side_falls_back_to_polling
  (a page-side FakeWebSocket - open, ONE frame, close - route_web_socket is
  deliberately avoided there: a SECOND intercepted connection wedges some driver
  versions, PROBE-proven in the sandbox; the reconnect is counted by a
  page-side wrapper: exactly 2 attempts), websocket_frames_render_in_cards
  (12.3 / 3/7 / 00:42 via route_web_socket, kept open), stats_history_clears_on_empty,
  stats_history_localized. The existing F20 tests are untouched.

## 4. F21 hardening (Stage 68, D9)
- X1 PROVEN: the DOCX table carried no w:tblStyle (borderless in Word), no bold,
  no repeating header. FIXED (D9-a): table.style = "Table Grid", header cells
  bold, w:tblHeader on the first row, column widths 4050/2430 twips.
- X2 PROVEN: MCQ options were glued into the question cell ("What is 2+2?  4  5
  6" double-spaced) while the HTML export has a separate Options column. FIXED
  (D9-b): the question alone in its paragraph, then each option on its own
  lettered line (A. / B. / C.) INSIDE the question cell - display only (the DB
  and the HTML column stay untouched; the two-column Question/Answer contract
  stays).
- X3 PROVEN: the HTML export was always <html lang="en"> with no dir and the
  DOCX never carried w:bidi/w:rtl (an Arabic question laid out LTR). FIXED
  (D9-c): an ar run gets <html lang="ar" dir="rtl"> + dir="auto" on cells that
  carry Arabic; the DOCX gets w:bidi + w:rtl on every Arabic-bearing paragraph;
  an EN run with no Arabic text is byte-for-byte unchanged.
- X4 PROVEN: the header Date line was a raw ISO stamp. FIXED (D9-d): both formats
  render "YYYY-MM-DD HH:MM UTC" (naive = UTC; unparseable falls back to the raw
  text).
- X5 PROVEN (a GOOD gap to pin): questions_list_for_run has NO LIMIT - a
  1200-question run exports 1200 rows; the new core test GUARDS this against a
  future accidental default limit. The hostile-content behaviour (escaped in
  HTML, control-chars cleaned in the DOCX) is pinned too, plus the filename and
  media-type contracts.
- D9-e ANSWERED, NOT implemented: exporting a still-running run yields a partial
  file with no marker; a "partial export (run still running)" header line is
  recommended and awaits the owner's approval (Open Issue D9-e).
- New core tests/test_F21_export_format.py (RED on the old code: no w:tblStyle;
  GREEN on the new). The existing export tests are untouched.

## 5. F22 hardening (Stage 69, D10)
- L1 CONFIRMED from the code: startRun posted sections: [] ALWAYS - the
  run-sections field (id run-sections, default 5, max 10) was never read. FIXED
  (D10-a): the UI fetches the document's stored outline (GET /api/documents/{id}/
  outline) and posts the FIRST N ids (N = the field value, clamped 1..max); an
  outline that is not available yet keeps [] and the server caps (D10-b).
- L2 PROVEN: sections [] expanded to EVERY stored outline section (a 40-section
  outline produced total_planned=40; the probe also showed validate_limits
  passing len=0 before the expansion). FIXED (D10-b): the server caps empty
  sections to the first min(len(outline), max_sections) - the e2e contract stays
  an accepted 200 - and the truncation is recorded in the JOB'S OWN MESSAGE
  (the existing error column carries the note while the job is active;
  _question_label surfaces it; NO new API field; a failed job's error keeps its
  meaning).
- L3 + L3b PROVEN: validate_limits read the MAX_SECTIONS/MAX_PER_SECTION/
  DEFAULT_PER_SECTION CONSTANTS - with generation.max_sections=3 five explicit
  sections passed, per_section=3 passed with max_per_section=2, and an absent
  per_section resolved to the constant instead of the setting. FIXED (D10-c):
  limits read settings_service at CALL time (the constants stay the absolute
  caps; a corrupt row falls back to them); an explicit per_section passes through
  UNCHANGED so the range check rejects it BY NAME; an absent per_section resolves
  to generation.per_section_default.
- L4 PROVEN: duplicate sections/types survived and multiplied total_planned (3x2
  planned units for 2 real sections). FIXED (D10-d): order-preserving dedupe on
  both lists before the count (no 400).
- L5 PROVEN: the user-facing messages carried "(FR-14)" and quoted the CONSTANTS.
  FIXED (D10-h): no requirement tag anywhere in a user message; the sections
  message names the REAL effective limit ("at most 7 sections per run" when the
  setting says 7); the UI hints (Default/max) read GET /api/settings at render
  time (refreshRunLimits: i18n templates + dynamic numbers + the field max
  attributes clamp to the settings).
- sec_limits_bypass_probe WIDENED (not weakened): the three doc_fake cases stay;
  new real-document cases seed a document + a stored 40-section outline straight
  into the test DB: 12 explicit sections -> 400 on a real document, and the
  empty-sections contract -> 200 with the run row capped to the first 10 (the
  spawned job is cancelled and the run deleted immediately; while the one-job
  worker is busy the case reports INFO and defers to the core proof - no flake).
- New core tests/test_F22_generation_limits.py (RED on the old code: ImportError
  on effective_per_section, then the wrong-constant behaviour; GREEN on the new)
  + Playwright: run_sections_field_is_sent, run_limit_hints_follow_settings.
  The existing F22 tests are untouched (limits_enforced_server_side keeps its
  400 on 11 sections; the registry caps are unchanged).

## 6. Housekeeping
- Test.py config: CURRENT_FEATURES = {"F16", "F20", "F21", "F22"},
  CURRENT_STAGE = 69 (the budget stays 75). Stages 67/68/69 added to the Stage
  Plan. Registry rows F16/F20/F21/F22 updated. Last Run Analyzed carries the
  stage-66 row (the attached Test_result.zip was the STALE stage-54/75 bundle for
  the THIRD consecutive round - the same C26/C27-boundary file, generated
  2026-12-03T20:48:34, 245/246, no screenshots; the stage-66 numbers and the two
  owner-inspected screenshots come from the owner's message, so the remaining 15
  of the 17-screenshot gallery could not be inspected - VIS3/VIS4/VIS5 were
  verified from the code instead, and the next run re-galleries F16/F20/F21/F22).
- Open Issues: G2/G3 unchanged; D8-e (T7) and D9-e (X5-b) added as the owner's
  pending decisions. test.requirements.txt gains pyflakes>=3.2 (D11).
- Local verification only (PROBE-labeled): the four new/changed core files run
  RED on the stage-66 code and GREEN on the C32 code; the full core suite
  (52 files) passes with the SAME 11 sandbox-environment failures the pristine
  baseline shows (the 'ollama' module is absent in the sandbox - F00/F01/F04,
  identical on the old code); the live browser probe runs 13/13 checks against
  the real app. The OFFICIAL numbers are the owner's run alone.

# CHANGELOG - C31, the two F16 test-bug fixes + the F13 app-gap fix (D4) + F17 hardening (Stage 64) + F18 hardening (Stage 65) + F19 hardening (Stage 66) + VIS1/VIS2 (2026-12-04)

C30 is judged by the OWNER's reported run (stage 63/75, mode all): 268 passed /
3 failed / 0 security warnings of 271, Core 56/56, the 3 known single-tag WARNs
accepted. That run LOCKS F14 green (7/7) and F15 green (33/33) and returns THREE
failures with two different root causes: [F16 x2] run_submit_gated_until_ingest_done
(Test.py ~5020) and active_job_resumes_after_reload (~5103) died on "EvalError:
Evaluating a string as JavaScript violates the CSP directive 'unsafe-eval'" INSIDE
wait_for_function string predicates - a TEST bug (the app's CSP is correct and stays
untouched; the predicate never ran, so V2/V4 are neither proven nor disproven);
[F13 x1] sec_outline_prompt_injection_probe executed END-TO-END for the first time
after the C30 test fix and PROVED a real app gap: the injected section id 'pwned'
REACHED the stored outline. C31 fixes the two test bugs, fixes the F13 gap (D4,
approved), reopens F17 (Stage 64) / F18 (Stage 65) / F19 (Stage 66) from code review
+ PROBE gaps (D5/D6/D7, approved) and applies the owner's VIS1/VIS2 visual findings.
The same SST order as every round: core/Playwright tests written FIRST, PROBED against
the OLD code, then the minimal production change. PER THE OWNER'S RULE: NO
assistant-side Test.py run - the owner runs F13, F16, F17, F18, F19, then mode all
(everything marked PROBE below is a scratch-only experiment, NOT a test result).

## Gate 0 - what actually arrived with this round
- The CODE works from the last confirmed tree: docqa-F16-fix.zip (the C30 delivery) -
  CURRENT_STAGE = 63, tests/test_F16_upload_bounded.py + test_F14_validation_edges.py +
  test_F13_outline_sanitize.py all present - Gate 0 PASSES on the code side.
- The attached Test_result.zip is STALE A THIRD TIME: the SAME stage-54/75 bundle
  (245/1/246, generated 2026-12-03T20:48:34) that arrived with C29 and C30 - byte-for-
  byte the C26/C27-boundary file, with NO screenshots inside. The stage-63 numbers
  (271/268/3, Core 56/56, the per-feature table, the failure messages, the
  slowest-tests list) come from the OWNER'S MESSAGE and are treated as the official
  input; ToDo's Last Run Analyzed records the mismatch.
- Consequence stated explicitly per the owner's rule: the 21-screenshot gallery
  (F15 x13, F16 x6, FAIL x2) could NOT be inspected this round. VIS1/VIS2 are verified
  from the CODE instead (the duplicated data-testid='progress-label', the idle
  'Question 0 of 0' hint, the untranslated fixed strings and the '(FR-14)' leaks all
  CONFIRMED in frontend/index.html before any edit); the next owner run must bring the
  real gallery for the visual re-check.

## The three failures of the owner's run - root cause -> fix
- run_submit_gated_until_ingest_done + active_job_resumes_after_reload (F16, TEST
  bugs): wait_for_function("... === false") polls a STRING inside the page through
  eval(), and the app's CSP (script-src 'self' 'unsafe-inline' - correct, untouched)
  forbids it. The two neighbors that did NOT fire (the 'disabled === true' wait at
  ~5003 and the sessionStorage wait) resolve on their FIRST synchronous check or
  never ran - same trap, proven by the failing line positions. Fix: locator
  expectations poll from OUTSIDE the page (expect(...).to_be_disabled / to_be_enabled /
  not_to_be_empty / to_be_hidden); the sessionStorage wait (no DOM locator exists)
  became an outside-the-page poll loop on plain page.evaluate with the SAME 5s budget
  and the SAME assertion message. expect is imported next to sync_playwright. The
  whole Test.py was swept: exactly FIVE string-eval waits existed (5003/5020/5103/
  5108/5112), all converted, ZERO remain; no page.evaluate was touched (plain
  Runtime.evaluate never evals in-page - the passing tests prove it); no assertion
  weakened, no CSP change, no unsafe-eval anywhere.
- sec_outline_prompt_injection_probe (F13, APP gap, D4): the sanitizer accepted the
  model-chosen id (char-cleaned only) and stored an id-only empty section. PROBE on
  scratch (old code): _sanitize_sections({"sections":[{"id":"pwned"}]}) returned
  {"id":"pwned","title":"Section 1","summary":""}; "sec_1; DROP" -> "sec_1__DROP",
  "../x" -> "x", 5 -> "5" all stored verbatim. Fix (D4-أ): a model id survives ONLY
  in server shape ^sec_[0-9]{1,3}$ after strip - everything else becomes the SERVER's
  sec_{index} (the C29 dedup contract sec_1/sec_1_2/sec_1_3 is untouched); D4-ب: a
  section with no textual title AND no textual summary is dropped, and an outline
  where nothing survives is a ValidationError - the existing retry/salvage loop then
  answers and the job ends FAILED with a readable message ('data, never a crash').
  Timing note: on the hostile document the fix costs up to OUTLINE_RETRIES+1 = 3
  outline attempts (+ the salvage) instead of 1 - roughly +10-20s on the CPU LFM3 for
  the 31.7s probe, no timeout raised.

## F17 (Stage 64) - Q1/Q2/Q3 PROBE-PROVEN on the old code, Q4 half-disproven
- Q1 PROVEN: search built f"%{search}%" with NO ESCAPE clause - "%" and "_" matched
  EVERY row and "100%" matched "100x" (a MEANING bug; the parameterization - the SQL
  injection safety - was always fine and stays). Fix (D5-أ): \ then % then _ escaped,
  LIKE ? ESCAPE '\\' on question and answer.
- Q2 PROVEN: 1200 rows all came back with total = len(rows). Fix (D5-ب): optional
  limit (default 500, clamp 1..1000) + offset (>= 0), total = a REAL COUNT over the
  same WHERE, ORDER BY q.id DESC untouched; the response shape {items, total} is
  unchanged. runs_list gets the same optional limit/offset (default 200). The bank UI
  shows a 'Showing N of M' i18n line only when the cap hides rows.
- Q3 PROVEN: qtype='poem' returned [] silently; a 900-char search was accepted. Fix
  (D5-ج): an unknown qtype is a ValidationError naming the five QUESTION_TYPES (the
  400 envelope); the search truncates at FTS_QUERY_MAX_CHARS (500, the F05 contract:
  truncate, never error).
- Q4 half-DISPROVEN by code read: the 300ms debounce ALREADY existed
  (bank-filter-search input -> debounce(loadBank, 300)); the stale-response race is
  REAL though (async loadBank had no sequencing - a slow older response can overwrite
  a fresher DOM). Fix (D5-د): a request sequence counter - a stale response (or a
  stale failure) returns before painting; the debounce stays at 300ms.
- Existing tests verified untouched: bank_filters_combined probes (status < 500),
  sec_bank_search_injection, sec_bank_xss_probe, bank_renders_question_types.

## F18 (Stage 65) - R1/R2 PROBE-PROVEN through the real spawn -> pipeline path
- R1 PROVEN: runs_delete under a LIVE generate thread deleted the run row AND the job
  row (FK cascade), the thread then died on a raw IntegrityError ('FOREIGN KEY
  constraint failed') with no readable failure anywhere - worse than the predicted
  'failed with a confusing message'. Fix (D6-أ): delete_run refuses queued/running
  runs with ConflictError 409 'the run is still generating - cancel it first' (the
  standard envelope, a NEW error case only); done/failed/cancelled keep the exact
  delete + cascade behavior (the core test pins all three terminal statuses).
- R2 PROVEN and left OPEN (no decision given): deleting a DOCUMENT whose generate job
  still runs kills the same way (IntegrityError + the rows vanish). NOT fixed - it
  needs its own decision; recorded in the stage-65 row.
- R4/VIS2: the History card texts are i18n keys now - 'N/M questions', Questions,
  HTML, DOCX, Delete, the confirm-dialog yes label (was a hardcoded 'Delete' even
  though confirmDialog already takes a label) and the 'run deleted' toast. AR labels:
  سؤال / الأسئلة / صفحة ويب / مستند وورد / حذف (the Latin format names do not survive
  into AR - flagged for the owner to veto). hrefs and data-testids untouched.
- UI (D6-ب): the delete button on queued/running cards is disabled + aria-disabled
  with an i18n title hint, same data-testid; the onclick also guards.
- Existing tests verified untouched: run_delete_confirm_cascades (unknown id -> 404),
  sec_run_delete_id_validation (hostile ids -> the same non-500 error envelope),
  history_click_filters_bank (GET /api/runs shape unchanged).

## F19 (Stage 66) - S1 PROBE-PROVEN through the real pipeline
- S1 PROVEN: _avg_rate divided the CALLS' rate sum by the QUESTIONS count. PROBE on
  scratch (old code): one call serving 5 questions at 25 tok/s stored 5.0; two calls
  (10 tok/s x 100 tokens, 30 tok/s x 300 tokens) stored 20.0 instead of 25.0; an
  all-skipped run that burned 80 tokens stored 0.0; test_F19_run_stats never covers
  the math (it writes the values itself).
- Checked BEFORE the change (as agreed): test_F06_job_finalize passes
  tokens_weighted=2.5 WITHOUT asserting tokens_per_sec_avg - it does NOT pin the old
  equation; the test_F14_generation unpackers bind rate_sum and never read it;
  test_F04_unreachable_error binds _rate (unused). NO old assertion was touched.
- Fix (D7): generate_section_questions' 4th tuple value changes MEANING from
  SUM(rates) to the weighted numerator SUM(rate_i x tokens_i) over the successful
  calls; _avg_rate(weighted_num, tokens_total) divides by the TOTAL tokens - zero
  tokens stays a clean 0.0 (never a ZeroDivision), an all-skipped run reports the rate
  of the tokens it burned. run_stats columns + the API shape unchanged.

## VIS1/VIS2 (F16 visual, owner's screenshots -> verified in code)
- VIS1 confirmed in code: #progress-idle carried data-testid='progress-label' AND the
  live run-progress label carries the SAME testid (a duplicate), and the idle text
  'Question 0 of 0' sat visible on an idle form. Fix: the phantom idle line is REMOVED
  (no JS referenced #progress-idle), leaving exactly ONE live element, hidden until a
  run starts. progress_labels_visible was rebuilt for the new behavior - the old
  version asserted the very bug VIS1 removes (flagged to the owner in the Plan; it is
  an expectation UPDATE, not a weakening: count == 1 + hidden + the phantom gone).
- VIS2 confirmed in code: Choose file, the two Default hints with the INTERNAL
  '(FR-14)', the raw type names, the raw 'auto' option, the 'search questions'
  placeholder and the History card texts had no i18n. Fix: every listed string moved
  to I18N (en + ar) via data-i18n / a new data-i18n-placeholder (applyI18n sets the
  attribute); '(FR-14)' removed from user-visible hints (the limits stay enforced in
  the backend); type names and 'auto' translate as DISPLAY labels only - values,
  data-testids and ids are untouched; the bank filter options got the same treatment
  (no test asserts their texts - verified). NEW Playwright test
  ui_generate_tab_fully_localized (desktop + mobile, route stubs): no (FR-14) in
  either language, no leaked English in AR across the upload card + run form +
  placeholder, the machine contract asserted, AR labels landed, no overflow.
- Flagged as REMAINING debt (out of the owner's listed scope, untouched this round):
  the run-progress 'Cancel' button, the 'generation started' / 'cancel requested'
  toasts - same i18n class, no probe/no test covers them yet.

## Harness compatibility note (no assertion weakened)
- The C31 core tests ran RED on the old code and GREEN on the new: test_F13_outline_
  sanitize (3 new cases), test_F17_bank_filters, test_F18_run_delete_guard,
  test_F19_avg_rate. A full scratch sweep of ALL 54 core test files passes on the new
  tree (PROBE - sandbox only; the official numbers stay the owner's).
- Config: CURRENT_FEATURES = {F13, F16, F17, F18, F19}, CURRENT_STAGE = 66, budget 75
  unchanged. ToDo: F14/F15 locked green, F17/F18/F19 green-in-history + reopened on
  the PROVEN points, F13/F16 Act (fixing) - C31, Stage Plan rows 64/65/66 added, the
  Test Registry and Last Run Analyzed updated, Open Issues G2/G3 untouched.

# CHANGELOG - C30, the F13 test-bug fix + F14 hardening (Stage 61) + F15 hardening (Stage 62) + F16 hardening (Stage 63) (2026-12-04)

C29 is judged by the OWNER's reported run (stage 60/75, mode all): 260 passed /
1 failed / 0 security warnings of 261, the 3 known single-tag WARNs accepted. That
run LOCKS F09 green (7/7), F11 green (6/6) and F12 green (6/6). The ONE failure is
a TEST bug, not an app bug: [F13 security desktop] sec_outline_prompt_injection_probe
raised "TypeError: the JSON object must be str, bytes or bytearray, not dict" at
Test.py ~4429 - api_json already returns a PARSED dict (Test.py ~1983) and the
C29-strengthened body re-ran json.loads on it, so the pwned assertion never executed:
the test proved nothing so far, neither about the app nor against it. C30 fixes the
test, then reopens F14 (Stage 61), F15 (Stage 62) and F16 (Stage 63) from the code
review + PROBE gaps - the same SST order as every round: core/Playwright tests written
FIRST, PROBED against the OLD code, then the minimal production fix. PER THE OWNER'S
RULE: NO assistant-side Test.py run - the owner runs F13, F14, F15, F16, then mode all
(everything marked PROBE below is a scratch-only experiment, NOT a test result).

## Gate 0 - what actually arrived with this round
- The CODE works from the last confirmed tree: docqa-F13-fix.zip (the C29 delivery) -
  stage 60/75 config, tests/test_F12_selection_migrate.py +
  tests/test_F13_outline_sanitize.py + tests/test_F14_generation.py all present -
  Gate 0 PASSES on the code side.
- The attached Test_result.zip is STALE AGAIN: it reports stage 54/75 (245 passed /
  1 failed of 246, the F06 core finalize failure, generated 2026-12-03T20:48:34) -
  the SAME C26/C27-boundary bundle that arrived with C29. The stage-60 numbers
  (261/260/1, the F13 failure message, the slowest-tests list) come from the OWNER'S
  MESSAGE and are treated as the official input; ToDo's Last Run Analyzed records the
  mismatch.
- The stale bundle carries NO screenshots, so no visual claim is made (and none is
  possible) - stated explicitly per the owner's rule.

## D3 (F14) - agreed AS-IS (all letters a-h), with the numbers the owner asked for
- (b) three-slice: ZERO extra LLM calls - a pure string operation inside the SAME
  4000-char prompt window.
- (e) top-up: the call count NEVER exceeds the existing retry_count + 1 budget; the
  fully-valid green path costs the identical 1 call, only a GAPPED batch spends the
  next attempt (asking count - valid). The suite's e2e runs (per_section 1-2) are
  unaffected in the common case; the worst case equals today's garbage-retry worst
  case. No budget change requested.

## The one failure of the owner's run - root cause -> fix
- [TEST BUG, F13 security] sec_outline_prompt_injection_probe died on
  json.loads(outline_body) where outline_body is the ALREADY-PARSED api_json dict -
  fixed EXACTLY as the owner supplied (isinstance-guarded .get("data")/.get("sections"),
  a 200-without-a-sections-list now answers an explicit FAILED finding instead of
  passing silently, the pwned assertion unchanged). SWEEP: every json.loads( in Test.py
  audited - exactly ONE position misused api_json's dict (line 4429); all other sites
  parse strings from ctx.api_request/upload_multipart/http_request or files (PROBE:
  the old line reproduced the TypeError verbatim; the new block handles the dict, the
  no-sections 200 -> FAILED, the pwned detection intact, garbage list items filtered).

## F14 (Stage 61) - all nine points PROBE-PROVEN on the old code, then fixed
- P1: a mid-run LLMUnavailableError (through the REAL jobs_service.spawn path) left
  the RUN 'running' forever while only the job went failed -> run_generate_job now
  wraps the steps and marks the run failed (guarded: a cancelled run keeps cancelled)
  before re-raising (D3-z).
- P2: _attach_section_text skipped ANY section carrying a model summary - questions
  were built from a one-line summary -> the REAL chunk text is the source now, the
  summary is only the fallback when no chunks cover the range (D3-a).
- P3: a long section was head-cut twice (8000 at attach, 4000 at wrap) -> a
  head+middle+tail THREE-SLICE joined with '[...]' inside the SAME 4000-char window,
  zero extra LLM calls (D3-b).
- P4: the run form's language was received and thrown away -> the pipeline resolves
  auto -> the document's detected language, and the prompt carries 'Write the
  questions in Arabic.'/'in English.' with true_false pinned to exactly True/False
  (D3-w).
- P5: a hostile </section>/</SECTION > in the text OR the title doubled the closing
  delimiter -> _wrap_section defuses both (the F13 H3 twin, D3-h).
- P6: mcq answers 'A'/'A)'/'A.'/'b.'/unprefixed option text normalize to the FULL
  option ('E'/'nope' stay rejected); duplicate/empty options rejected (prefix-strip
  dedupe key); fill_blank without '____' rejected; duplicates drop within the batch
  AND across types per section with skipped counting them (D3-c/d).
- P7: a partial batch broke the loop -> the next attempt asks (count - valid) within
  the SAME retry_count budget; the budget is never exceeded (D3-e).
- P8: progress counted done only (the bar froze below 100% whenever answers were
  skipped) -> done+skipped; a generic Exception under the LLM call propagated nowhere
  (it was swallowed as a retry) -> it raises now (P8a/P8b).
- P9: the doubled docstring cleaned with the first edit of the function.
- C30 CORE (all red on the old code, green on the new, scratch): test_F14_section_source
  (generation_uses_real_chunk_text), test_F14_validation_edges (question_validation_edges),
  test_F14_run_failure (failed_job_marks_run_failed), test_F14_prompt_boundary
  (section_prompt_boundary_and_language).

## F15 (Stage 62) - all three points PROBE-PROVEN (Playwright, route stubs, no daemon)
- U1: stateBanner built innerHTML from server-derived text - a 500 envelope's message
  carrying an <img onerror> payload EXECUTED (window.__xss=1, one injected img) ->
  the banner is built with the DOM API (textContent), same classes.
- U2: the History run card interpolated run.status/run.id (and the numbers) raw into
  innerHTML AND the data-testids/href - the card is rebuilt with the DOM API: the id
  whitelisted (^[A-Za-z0-9_-]+$; a hostile id renders NO card), the status whitelisted
  against RUN_STATUSES, numbers coerced with Number() - same data-testids, same
  classes; the bank rows now escape q.qtype and the stats rows coerce their numbers
  (same bug class, fixed in the same sweep).
- U3: ui.language/ui.theme read from localStorage without a whitelist - theme='evil'
  poisoned data-theme and emptied the theme select, lang='zz' leaked into <html lang>
  -> storedLanguage() + applyTheme() whitelist ('en'/'ar', 'light'/'dark') with the
  shipped defaults.
- C30 (Playwright, desktop, route stubs): ui_server_text_never_html (security) +
  ui_storage_tamper_safe_defaults (functional) - red on the old frontend, green on the
  new. NOTE: F15 returns to CURRENT_FEATURES, so the next bundle carries screenshots -
  they MUST be inspected (3 viewports x both themes) even when green.

## F16 (Stage 63) - all four points PROBE-PROVEN
- V1: upload_document read the WHOLE body before validating (a 21 MB upload pulled all
  20,971,521 bytes into RAM) -> an early declared Content-Length check (1 MB multipart
  slack) + a bounded read of MAX_UPLOAD_BYTES+1 + the SAME unified ValidationError; the
  20 MB value stays in shared/constants.py (FR-34). CORE: test_F16_upload_bounded
  (upload_read_is_bounded - declared-size rejection with ZERO bytes read, <= MAX+1
  bytes pulled on a real 21 MB body, a valid 1 KB file walking the happy path).
- V2: run-submit stayed enabled during ingest (confusing 409/no-outline) -> disabled +
  aria-disabled + an i18n hint until the job lands 'done'; a failed ingest keeps it
  locked with the error toast; the duplicate-upload path (job_id null) stays enabled.
- V3: ONE failed poll silently killed the poll timer (the progress froze) -> three
  CONSECUTIVE failures stop the timer WITH an error toast; one failure keeps polling.
- V4: activeJobId was memory-only (a reload lost the bar + cancel) -> the job identity
  lives in sessionStorage ({job_id, kind}, regex-validated, cleared on terminal), the
  boot re-attaches the poll when GET /api/jobs/{id} answers queued/running. No new API.
- C30 (Playwright, desktop, route stubs): run_submit_gated_until_ingest_done,
  poll_survives_transient_error, active_job_resumes_after_reload - red on the old
  frontend, green on the new.

## Harness compatibility note (no assertion weakened)
- pipeline._finalize grew the total_planned parameter (the P8a progress write) with a
  default of None so the existing C26 F06 unit tests keep their exact calls; the F06
  suite was re-run on the new code (scratch) - green.
- The C17 F14 functional test (test_F14_generation) was re-run on the new code -
  green (the strict BAD table still passes: a letter with no option behind it stays
  rejected).

# CHANGELOG - C29, the test-isolation fix (F09/F11 core) + F12 hardening (Stage 59) + F13 hardening (Stage 60) (2026-12-03)

C28 is judged by the OWNER's run (stage 58/75, mode all): 254 passed / 2 failed /
0 security warnings of 256, the 3 known single-tag WARNs accepted. That run LOCKS
F10 green (5/5) and F08 green (0 failed in the Per-feature breakdown). The TWO
failures are the SAME root cause: a TEST bug - Test.py's core-env build streams the
owner's real .env into the core tests, the Launcher counts DOCQA_HOST/DOCQA_PORT as
EXPLICIT at import time (_REAL_ENV = set(os.environ), the C28 D2 decision) and skips
the questions / ignores the saved values; the app is CORRECT. C29 fixes the
isolation first, then reopens F12 (Stage 59) and F13 (Stage 60) from the code review
+ PROBE findings - the same SST order as every round: core tests written FIRST,
PROBED against the OLD code, then the minimal production fix. PER THE OWNER'S RULE:
NO assistant-side Test.py run - the owner runs F09, F11, F12, F13, then mode all
(everything marked PROBE below is a scratch-only experiment, NOT a test result).

## Gate 0 - what actually arrived with this round
- The CODE works from the last confirmed tree: docqa-F11-fix.zip (the C28 delivery)
  - stage 58/75, tests/test_F11_precedence.py + tests/test_F10_consent.py present -
  Gate 0 PASSES on the code side. No new code zip was attached this round.
- The attached Test_result.zip is STALE: it reports stage 54/75 (245 passed /
  1 failed of 246, the F06 core finalize failure, current_features F06/F07,
  generated 2026-12-03T20:48:34) - that is the C26/C27-boundary bundle, NOT the
  stage-58 run described in the message. The stage-58 numbers (256/254/2, the two
  failure messages) come from the OWNER'S MESSAGE and are treated as the official
  input; ToDo's Last Run Analyzed records the mismatch.
- The stale bundle carries NO screenshots, so no visual claim is made (and none is
  possible) - stated explicitly per the owner's rule.

## The two failures of the owner's run - root cause -> fix
- [TEST BUG, F09 core test_F09_selection_write.py:169 + F11 core
  test_F11_precedence.py:192] Both died on the SAME leak: Test.py ~1085 builds the
  core env as {**os.environ, **load_env_file(), ...} - the owner's saved
  DOCQA_HOST=127.0.0.1 / DOCQA_PORT=8080 (their real .env, saved by an earlier
  interactive run) enter the test process as real env vars; at Launcher import time
  _REAL_ENV = set(os.environ) counts them EXPLICIT (the D2 precedence), so
  preflight SKIPS the host/port questions (the interactive battery's answers then
  misalign -> port stayed '8080') and --auto prefers the "explicit" tier over the
  env-file tier ('127.0.0.1':'8080' instead of '10.9.9.9':'8200'). The Launcher is
  behaving exactly as designed - the TEST environment was not hermetic.
  Fix (the owner's patch, applied verbatim): (3.1) Test.py pops DOCQA_HOST,
  DOCQA_PORT, DOCQA_MODEL from the core env right after building it - the owner's
  saved bind answers / model are USER state, never test input. (3.2) Belt-and-braces:
  every one of the 13 core files that exec_module's Launcher.py pops the same three
  keys BEFORE exec_module (because _REAL_ENV is computed at import time) - a file
  run standalone can never inherit the leak either. NO assertion changed, NO D2
  behavior changed, test_F07_launcher_env_specs.py additionally gained the missing
  `import os` (it never touched os.environ before).
  PROBE (scratch, NOT a test result): both files pass with DOCQA_HOST=127.0.0.1
  DOCQA_PORT=8080 exported AND with a clean environment (all four runs exit 0).
  Re-run command: python Test.py --mode all --only-feature F09 / --only-feature F11.

## F12 (Stage 59) - code review + PROBE findings -> the hardened read + the real migration
- [APP BUG E1, PROVE-proven] load_selected_model on a hostile ROOT
  ([] / null / "lfm3" / 5) raised AttributeError ('list'/'NoneType'/'str'/'int'
  object has no attribute 'get') - the old except (OSError, ValueError) never
  caught it; it surfaced through clients.py (the factory), models_service and
  settings_service. Fix: the read returns DEFAULT_MODEL for any non-dict root.
- [APP BUG E2, PROVE-proven] the read returned ANY non-empty string verbatim
  ("qwen:7b", "   ", "lfm3 --insecure", "lfm3;x", a 200-char text) - the LFM3 guard
  lived ONLY in the factory; the Launcher rejected the same strings, so the two
  readers of the SAME file disagreed. Fix: ONE regex (shared.constants
  LFM3_TAG_PATTERN) shared by core/config._valid_tag and
  clients.validate_lfm3_tag (no import cycle: core/config -> shared/constants
  only); the read passes ONLY a valid tag. The C29 parity test caught a NEW
  launcher-side bug on the way: docqa_saved_model itself raised TypeError /
  AttributeError on the hostile table (int 5 / a non-dict root) - fixed to the
  SAME "" verdict, nothing else in the Launcher changed.
- [APP GAP E3, PROVE-proven] the backend had NO migration at all: a legacy
  {"backend":"gguf","model":"lfm3:3b"} file read fine and KEPT its backend key
  (FR-11 wants model-only after any migration); config.migrate_selection_file did
  not exist. Fix (D1): migrate_selection_file() in core/config.py - called ONCE at
  backend startup inside try/except (any failure = a logged warning, the server
  continues); collapses ANY content to the canonical {"model": <tag>} shape
  (json.dumps(indent=2) + newline, the exact _write_selection bytes) KEEPING a
  valid saved tag, defaulting everything else; a MISSING file is never created; an
  INTACT canonical file is never rewritten (bytes + mtime stable); the write is
  ATOMIC (temp in the same folder + os.replace, the temp cleaned on failure and
  the error re-raised for startup to swallow). The READ itself still never writes.
- New core tests (backend runtime, scratch): tests/test_F12_selection_read.py
  (the hostile-root x hostile-model table - 31 payloads, Launcher parity,
  read-never-writes, truncated/missing/directory) and
  tests/test_F12_selection_migrate.py (valid kept / hostile -> default / intact
  untouched / missing not created / a failing os.replace leaves the previous bytes
  and NO .tmp). The functional cases got REAL behavior: selection_json_migration_old_file
  now runs migrate_selection_file on a SCRATCH file (the old case only read the
  owner's real file IF it existed - it tested nothing otherwise);
  selection_json_has_no_backend adds the AST pass proving the ONLY backend
  selection.json writers are _write_selection and migrate_selection_file;
  sec_selection_json_path_safe now BEHAVES: apply_model("../../x") and
  ("lfm3/../x") are rejected with ModelRejectedError BEFORE any write (PROBE-proven),
  the real file stays byte-identical, no torn temp, plus the AST proof that no
  writer assembles a path from a constant carrying separators (the tag can never
  join a path).
  Re-run command: python Test.py --mode all --only-feature F12.

## F13 (Stage 60) - code review + PROBE findings -> chunking / extraction / outline
- [APP BUG G1, PROVE-proven] a PDF-like wall (900 lines joined by ONE newline, no
  blank line - the pypdf shape) produced ONE 62,889-char chunk: chunk_size (1200)
  never applied to a single oversized paragraph. Fix: HEADING_LINE_ISOLATE inserts
  blank lines around every heading line BEFORE the paragraph split, and every
  oversized paragraph splits at line boundaries -> sentence boundaries (.!؟?) ->
  a hard cut as the last resort; the buffer budget counts the "\n\n" join
  separators so a chunk NEVER exceeds chunk_size (the overlap only survives when
  it fits with the piece it precedes).
- [APP BUG G2, PROVE-proven] a DOCX-like stream with 6 single-newline headings
  produced ONE chunk titled by the FIRST heading (HEADING_PATTERN.match only ever
  claimed a paragraph STARTING with #). Fixed by the same isolation above - the
  new core test proves 6 titled chunks, each body under its own heading.
- [APP BUG G3, PROVE-proven] the outline prompt saw 6,057 of 62,889 chars
  (chunks <= 3 went straight to one 6,000-char-capped call). Fixed by G1/G2: the
  wall now chunks into dozens, the >3-chunk path summarizes a distributed sample
  (10 chunks, first+last always included) and the outline prompt's [part N]
  markers cover the first, a middle AND the last chunk - PROVEN in the new core
  test with a prompt spy.
- [APP BUG G4, NOT crash-proven on the fresh schema] a NULL {"value": None} row is
  blocked by app_state.value TEXT NOT NULL and int(b"1200") (a BLOB of digits)
  converts fine - the TypeError could not be reproduced on a fresh initialize()
  database; the owner's older database may lack the constraint. The ordered guard
  is applied anyway per the owner's order: _int catches TypeError too and the
  returned settings are clamped (chunk_size > 0, 0 <= overlap < size,
  min_chunk_chars > 0).
- [APP BUG G5, PROVE-proven] a password-protected PDF raised a RAW
  FileNotDecryptedError (len(reader.pages) sat OUTSIDE the try) -> a 500 on the
  upload. Fix: reader.is_encrypted -> decrypt("") (an empty owner password unlocks
  silently) -> otherwise ValidationError naming the password; len(pages) moved
  INSIDE the try; a >PDF_MAX_PAGES truncation logs a warning.
- [APP GAP G6, PROVE-proven] extract_docx walked document.paragraphs only - every
  table cell was lost. Fix (D2-أ): the body is walked in DOCUMENT order (Paragraph
  and Table elements); a row becomes ONE line of tab-joined cells.
- [APP GAP G7, PROVE-proven] extract_plaintext kept a leading \ufeff (the first
  "# " heading stayed unrecognized) and turned an Arabic cp1256 file into silent
  replacement chars. Fix (D2-ب): utf-8-sig first, cp1256 second, errors="replace"
  ONLY as the documented last resort.
- [APP BUG H1, PROVE-proven] model sections given as strings / with null entries
  AttributeError'd ('str'/'NoneType' has no attribute 'setdefault') in
  _with_chunk_range/_validate_outline - no retry, no salvage. Fix: _sanitize_sections
  runs INSIDE _parse_outline so the retry/salvage loop sees clean ValidationErrors;
  strings become {"title": s}, non-dict entries drop, an empty survivor list is a
  ValidationError.
- [APP BUG H2, PROVE-proven] duplicate ids (sec_1, sec_1) stayed duplicate (generation
  addresses sections BY id), 300 sections stored uncapped, title=7 (int),
  summary=["x"] (list), chunk_range="all" stored verbatim. Fix (D2-ج): ids made
  UNIQUE (sec_1, sec_1_2, sec_1_3), a 50-section cap, title <= 200 / summary <= 2000
  as truncated strings, and a garbage chunk_range is replaced by the document span
  [first, last] in _with_chunk_range (an in-bounds valid pair is kept).
- [APP BUG H3, PROVE-proven] a document containing "</document>" closed the
  prompt-injection boundary itself (the WORKFLOW section 10 delimiter). Fix:
  _wrap_document defuses the text with
  re.sub(r"(?i)<(/?)\s*document", r"‹\1document", text) - the ONLY opening/closing
  delimiters in the prompt are ours; the content itself is preserved (it is DATA).
- [APP GAP H4, from the code] _summarize_chunks had NO retry - one timeout failed
  the whole job while the outline call retried. Fix: _summary_call_with_retries
  mirrors _outline_call_with_retries (retryable errors retry per OUTLINE_RETRIES,
  a missing model / a dead daemon fail fast).
- New core tests (backend runtime, scratch + MockClient/spy):
  tests/test_F13_chunk_shapes.py (the PDF wall / DOCX headings / BOM / a 100k
  no-space monster / Arabic sentence bounds / hostile chunk_settings / contiguous
  seq / chunk_text("") == []), tests/test_F13_extraction_edges.py (locked PDF names
  the password / empty-password unlock / DOCX table order / BOM / cp1256 / utf-8
  unchanged / random bytes -> ValidationError only / a VALID zip DECLARING
  > 200 MB written streaming in 1 MB blocks and rejected by the guard BEFORE any
  library reads it), tests/test_F13_outline_sanitize.py (strings/nulls/ids/types/
  ranges/cap/garbage-with-attempt-counter/summary-retry/wrap-delimiters + the
  [part N] whole-document coverage). The functional sec_outline_prompt_injection_probe
  is strengthened: with the daemon up it waits for the job and reads the REAL
  structure endpoint (GET /api/documents/{id}/outline in backend/api/documents.py)
  asserting NO section carries the injected "pwned" id; sec_extract_zip_bomb_probe
  stays as-is (the big declared-size proof lives in the core test - the functional
  upload path caps at 20 MB).
- Performance note (announced in the Plan): after G1/G2 a REAL long document now
  takes the summaries path - up to 10 LLM summary calls + 1 outline call instead of
  ONE capped call. The functional fixtures stay small (make_fixture_txt = 2
  headings, < 3 chunks -> the fast path), so the suite budget does not move;
  outline_regression_quality shares the same small fixture and is unaffected.
  Re-run command: python Test.py --mode all --only-feature F13, then
  python Test.py --mode all.

## What C29 did NOT change
- No API shape, no data-testid, no JOB_STATUSES, no table schema, no extract_text
  shape (still (text, pages)), no stored outline shape (id/title/summary/chunk_range),
  no Chunk dataclass fields, no CSP/security header, no assertion weakened - the
  strongest tests only got stronger.

# CHANGELOG - C28, the owner's-run failure fixes (F08 app + F09 test) + F10/F11 hardening (2026-12-03)

C27 is judged by the OWNER's run (stage 56/75, mode all): 249 passed / 2 failed /
0 security warnings of 251, the 3 known single-tag WARNs accepted. That run LOCKS F06
green (6/6) and F07 green (6/6). The two failures: one small F08 APP bug and one F09
TEST bug. C28 fixes those first (the owner's own patch applied verbatim), then opens
F10 (Stage 57) and F11 (Stage 58) from the code review + PROBE findings - the same SST
order as every round: core tests written FIRST, PROBED against the OLD code, then the
minimal production fix. PER THE OWNER'S RULE: NO assistant-side Test.py run - the owner
runs F08, F09, F10, F11, then mode all (the numbers below are the owner's run; everything
marked PROBE is a scratch-only experiment, NOT a test result).

## Gate 0 - what actually arrived with this round
- The two UPLOADED files are STALE and the round works from the last confirmed tree
  instead: docqa-F07.zip is the C26 state (Test.py CURRENT_FEATURES = {"F06","F07"},
  CURRENT_STAGE = 54, tests/ carries NO test_F08_daemon_probe.py / test_F09_selection_write.py),
  and the uploaded Test_result.zip reports stage 54/75 (245/246, the F06 core failure) -
  that is the C26-boundary bundle, NOT the stage-56 run described in the message.
- The last confirmed tree = docqa-F09-fix.zip (the C27 delivery, still in the assistant's
  download folder): CURRENT_FEATURES {"F06","F08","F09"}, CURRENT_STAGE 56, both F08/F09
  core tests present, and BOTH failure sites reproduce its code exactly (the empty-host
  fallback at docqa_daemon_get and the bare redirect_stdout at Test.py ~3728). C28
  works from that tree; the stage-56 Test_result bundle was not re-attached, so the
  failure detail comes from the owner's message + the code (both confirmed).
- Stage-56 bundle note (from the owner's message): the FAIL screenshot of
  selection_json_contains_model_only is a blank about:blank page because the case never
  opens a browser - expected for a browser-less functional case, NOT a visual defect.
  No other screenshots were attached, so no visual claims are made beyond that.

## The two failures of the owner's run - root cause -> fix
- [APP BUG, F08 core "daemon_probe_hostile_hosts_never_raise", test_F08_daemon_probe.py
  line 138] OLLAMA_HOST="http://" returned (200, 'Ollama is running') instead of (0, "").
  Root cause: docqa_daemon_get parsed host = parts.hostname or "127.0.0.1" - ANY host
  that parses EMPTY ("http://", ":11434", "http:///x", and a whitespace-only value after
  the probe's own strip("") re-prefix) silently fell back to loopback and reached any
  daemon on the machine (the owner's PROBE with a fake daemon on 11434 + "   " proved
  both). _validate_host rejects an empty host; the Launcher now AGREES. Fix (the owner's
  own patch, applied verbatim): docqa_ollama_host returns
  (os.environ.get("OLLAMA_HOST") or "").strip() or "127.0.0.1:11434" (whitespace-only =
  UNSET = the default), and docqa_daemon_get keeps host = parts.hostname (no fallback)
  and answers (0, "") when it is falsy - a malformed host NEVER connects. Test hardening
  (stronger, nothing removed): the hostile battery grows ":11434", "http://:11434",
  "http:///x", "   " and monkeypatches http.client's connection classes with a RECORDER
  that records every (host, port) construction and refuses with OSError - the malformed
  shapes must prove ZERO connection attempts, "   " exactly ONE attempt at the DEFAULT
  address (its documented C28 grouping - the owner's 3.2 defines whitespace-only as
  unset), and the valid-but-dead targets exactly their one honest attempt. The
  (0, "") assertions are unchanged; the battery is now fully offline.
- [TEST BUG, F09 functional "selection_json_contains_model_only", Test.py ~3728]
  NameError: redirect_stdout - the case called the bare name with NO import in scope
  (every other case imports it locally; this one lost the import at some point), so the
  whole functional case died BEFORE its atomic/D1 assertions ran (the core
  test_F09_selection_write stayed green, which is why the write path was never in doubt).
  The FAIL screenshot was a blank about:blank page - the case has no browser, expected.
  Fix: the call becomes contextlib.redirect_stdout(...) (contextlib is imported at the
  top of Test.py, line 92 - it was already there). Post-edit AST check: every
  redirect_stdout( call in Test.py resolves to an import in scope - CLEAN, no other
  bare uses.

## F10 - Stage 57: root causes -> fixes (production, minimal)
- [APP BUG, C1 - PROBE-PROVEN] the retry loop `while docqa_daemon_get("/")[0] != 200:
  if not ask_yes_no("Retry...", default=True)` NEVER terminates when stdin cannot
  answer: a non-tty stdin makes ask_yes_no return default=True without reading, and an
  EOF returns default=True too - the owner's PROBE counted 51 probes without exit, this
  round's PROBE hit the 10-probe guard twice (EOF case + non-tty case). Fix: the loop
  probes FIRST then asks (3 probes for y,y,n - the daemon_ok check reuses the LAST
  status, no 4th probe), breaks on _auto() with the same warn line, and the question
  passes on_eof=False (EOF = NO). The give-up message is unchanged.
- [APP BUG, C2 - PROBE-PROVEN] ask_yes_no accepted ANY "y"-prefixed word as consent:
  "yolo", "ya", "yes please", "y n" all pulled lfm3 on the old code (PROBE output
  recorded). A download consent needs y/yes only. Fix: two keyword-only parameters -
  strict=True accepts exactly "y"/"yes" (case-insensitive after strip), on_eof=None
  overrides what EOF returns. EVERY existing question keeps its exact old behavior
  (startswith), per the owner's constraint.
- [APP BUG, C3 - PROBE-PROVEN] the consent question doubled the hint:
  "Download lfm3:1.7b through Ollama now? [y/N] [y/N] " (the text carried [y/N] AND
  ask_yes_no added its own). Fix: the question becomes
  f"Download {model} through Ollama at {docqa_ollama_host()} now?" - it now names the
  tag AND the daemon address (the pull inherits OLLAMA_HOST and may target a remote
  machine) and ask_yes_no adds exactly one [y/N].
- [APP GAP, C4 - PROBE-PROVEN] with a dead daemon the old flow still asked
  "Download now?" for a model check that could not even reach the daemon - the pull
  would talk to the same dead daemon. Fix: daemon_ok = (the loop's last status == 200);
  when false the interactive flow prints "Cannot check installed models while the daemon
  is unreachable - nothing was downloaded." and skips the question entirely.
- [APP GAP, C5 - PROBE-PROVEN SAFE] run_step(["ollama","pull",...]) with a missing CLI
  does NOT raise on the old code: run_quiet catches OSError and returns 127 with
  "could not start" (PROBE output recorded) - the existing fail() line already handles
  it. The owner's ordered explicit OSError guard was still added around the pull call
  (fail "Ollama CLI not found - install it or run: ollama pull <model>", no crash) as a
  safety net for exotic OSErrors; the C5 core test proves BOTH layers (real run_step ->
  127 + "could not start"; a raising run_step -> the explicit line, flow continues).
- [TEST C6/C7/C8] consent_gate_blocks_silent_pull is now BEHAVIORAL on a scratch root
  with the fake daemon (the old case never reached the gate - the model was installed on
  the owner's machine - and it wrote the REAL selection.json/.env; the run_step patch
  also leaked outside finally); consent_default_n proves Enter->False and EOF->False by
  BEHAVIOR instead of grepping "default=False" out of the source; sec_consent_gate
  returns explicit findings ALWAYS (the old elif returned an empty list in the normal
  path) + the AST proof that the literal "pull" lives in exactly ONE ollama command list
  guarded by the strict ask. Test.py's _patch_input now RECORDS every prompt (additive).

## F11 - Stage 58: root causes -> fixes (production, minimal)
- [APP BUG, D1/D2 - PROBE-PROVEN] DOCQA_HOST/DOCQA_PORT (env or .env, or --host/--port)
  were WIPED: preflight hard-coded asked = 127.0.0.1/8000 in --auto and overwrote
  os.environ + .env (the owner's PROBE: DOCQA_HOST=0.0.0.0 + DOCQA_PORT=9001 -> wiped,
  so `python Launcher.py --auto --port 9001` ignored --port), and the interactive host
  question accepted ANY space-free text ("http://x", "a/b" both landed in the env and
  .env - PROBE output recorded). Fix: docqa_valid_bind_host(text) - hostname shape =
  _validate_host ([A-Za-z0-9._-]{1,253}), dotted-quad-looking strings must parse as a
  REAL IPv4 (DECISION, documented: 999.1.1.1 is REJECTED for BIND despite the OLLAMA_HOST
  shape keeping it - an unbindable target would only die inside uvicorn's restart loop),
  or a bracketed/bare IPv6 literal; the D2 precedence explicit > saved-if-valid > literal
  in --auto, and the interactive questions are SKIPPED for explicit values (invalid
  explicit values are treated like none - ask). The FR-10 literals (Enter = 127.0.0.1 /
  Enter = 8000) and the question texts are unchanged.
- [APP BUG, D3 - PROBE-PROVEN] port_busy used a fixed AF_INET socket: "::1", "[::1]" and
  unresolvable names raised socket.gaierror - a traceback right after the user answered.
  Fix: socket.create_connection((target, p), timeout=0.5) inside try/except (OSError,
  ValueError) -> False when the check is impossible, True when a connection succeeds;
  the same wildcard mapping, brackets stripped for the connect target.
- [APP GAP, D4 - PROBE-PROVEN] host 0.0.0.0 produced "http://0.0.0.0:8000/" in the
  RUNNING box, in webbrowser.open and in the health check (browsers cannot open it on
  Windows; "::" needs [::1]). Fix: docqa_url_host() maps ""/0.0.0.0 -> 127.0.0.1 and
  "::" -> [::1] and brackets any bare IPv6; make_vars exposes it as {url_host};
  CFG["urls"] and the service health switch to {url_host} while the uvicorn command
  KEEPS the raw {host}. Test.py wait_ready reads the URLs from launcher.state.json
  (the expanded health) - unaffected, verified.
- [APP BUG, D6 - PROBE-PROVEN] envfile_save_key wrote .env with a plain write_text: a
  simulated mid-write failure left a TORN file ("...DOCQA_MO" - PROBE output recorded),
  the same pattern B4 fixed for selection.json in C27. Fix: same-directory temp +
  os.replace + chmod 600 on the temp BEFORE the replace, the temp unlinked on failure
  and the OSError re-raised; the file shape, line order and the C26 byte-exact
  roundtrip are unchanged (test_F07_launcher_envfile re-probed green on the new code).
- [APP GAP, D5] a non-loopback bind exposed the no-login tool silently. Fix: the D5
  decision implemented as proposed - interactive: a warning line + a strict confirm
  (default N, EOF = N; N re-asks the host, y continues; the confirm fires for explicit
  values too), --auto: the warning line only.
- [TEST D7] host_port_prompt_enter_default is now REAL interactive behavior on a scratch
  root (the old case called preflight(True) - auto pinned the values, no question ever
  ran - and it wrote the REAL .env); server_binds_entered_values proves the ENTERED
  values reach the TRANSFORMED uvicorn command + the D4 mapping (the old case compared
  CFG literal text only); sec_host_binding_probe returns explicit findings ALWAYS and
  adds the LAN-IP refusal probe (UDP connect trick - no packets sent; "no LAN IP to
  probe" is an informational PASSED) while the health assertion stays.
- test_F09_selection_write section 4 adapted to the new flow (the C4 fix removes the
  download question on an unreachable daemon): the answer sequence drops one item and
  the host literal is now asserted too - STRONGER, not weaker. The broken_replace
  simulation in section 2 targets the selection.json replace only (the .env writes are
  atomic now and would trip a blanket patch first).

## Harness notes
- Test.py: _patch_input records every prompt (additive); the F10/F11 cases force the
  interactive branch via launcher._auto (never depend on isatty) and restore it;
  CURRENT_FEATURES = {"F08","F09","F10","F11"}, CURRENT_STAGE = 58, CURRENT_BUDGET 75.
- Launcher: `import ipaddress` added (stdlib; the zero-dependency rule holds); the
  expand hint lists url_host. No API, data-testid, JOB_STATUSES, schema, security
  setting, "DocQA v3.0 - LFM3 Engine" or FR-08/FR-10 question text changed.
- PROBE scripts of this round (scratch-only, labeled PROBE): scripts/probe_c28_old_code.py,
  scripts/probe_c28_testpy_cases.py + the five new core files run against the OLD tree
  before any production edit (C1/C2/C3/C4, D1/D2/D3/D4/D5/D6 all failed there as
  designed; C5 came back already-safe and is reported as such).
- The farewell RUN SUMMARY box still shows the raw host() for its UI/Export links
  (sibling of D4, NOT part of this round's proven scope) - flag it for a future round
  if the owner wants {url_host} there too.

## Re-run commands (the OWNER's machine)
```
python Test.py --mode all --only-feature F08
python Test.py --mode all --only-feature F09
python Test.py --mode all --only-feature F10
python Test.py --mode all --only-feature F11
python Test.py --mode all
```

# CHANGELOG - C27, F06 test-bug close + harness fix + F08 + F09 hardening (2026-12-03)

C26 is judged by the OWNER's run (stage 54/75, mode all): 245 passed / 1 failed /
0 security warnings of 246, the 3 known single-tag WARNs accepted. That run LOCKS
F07 green (6/6) and proves the one failure was an F06 TEST bug - the app guard did
exactly the right thing. C27 = F06 close FIRST (test bug + a harness reconciliation
fix), then F08 (Stage 55), then F09 (Stage 56) - the same SST order as C23/C24/C26:
core tests written FIRST, PROBED against the OLD code, then the minimal production
fix. PER THE OWNER'S RULE: NO assistant-side Test.py run - the owner runs F06, F08,
F09, then mode all (the numbers below are the owner's run; everything marked PROBE is
a scratch-only experiment, NOT a test result).

## Gate 0 - what actually arrived with this round
- docqa-F07.zip matches the C26 delivery (stage 54/75, tests/test_F07_launcher_*.py +
  tests/test_F06_job_finalize.py present). Test_result.zip reports stage 54/75,
  246 results (166 functional + 44 security + 36 core), current_features F06+F07,
  CaseResult rows carry the kind attribute the harness fix needs. Nothing stale; the
  whole round works from this tree.

## The one failure of the owner's run - root cause -> fix
- [TEST BUG, F06 core "finalize respects cancel, progress clamp + terminal guards",
  test_F06_job_finalize.py line 79] Section 3 wrote progress=-5 -> clamped to 0, then
  marked the job done, then asserted progress==100 after the REJECTED write - but the
  last value actually stored was 0, so the assertion failed while the terminal guard
  behaved correctly (the traceback row: progress 0, stage extract, done_units 0 - no
  generate/50/2 ever entered the finished job). Fix (the owner's own solution, applied
  verbatim in shape): write a KNOWN value (80 / extract / 4 of 5) while the job is
  still live, take a snapshot, mark done, assert the snapshot held, then send the
  rejected write and compare stage/progress/done_units/total_units one by one against
  the snapshot - a STRONGER test than the original (every frozen column is the pass
  condition), not a weaker one.
- [HARNESS BUG, FAIL screenshot reconciliation] A core failure raised "1 failed tests
  have no FAIL screenshot: FAIL-...-core.png" in build_bundle AND stage-report - core
  tests have no browser, so they can NEVER produce a FAIL-*.png; the warning would
  fire on every core failure forever. Fix: both fail_expected (Test.py ~1242) and
  failed_this_run (~1767) exclude r.kind == KIND_CORE. Functional/security failures
  still reconcile exactly as before.

## F08 - Stage 55: root causes -> fixes (production, minimal)
- [TEST GAP, A1 - PROBE-PROVEN] docqa_banner_text() returned banner.py's art with NO
  width check (the only guard was the width()>=40 fallback branch, and width() floors
  at 78, so it never fired). PROBE: a 200-column banner.py art came back unchanged
  at width 79. Fix: after choosing the art (banner.py first, DOCQA_BANNER fallback),
  the LONGEST VISIBLE LINE (engine _w, ANSI-stripped) must be <= width()-2, else the
  art degrades to "" and the version line remains the only output. banner.py itself is
  untouched. Core test test_F08_banner_width proves: widths 80/60/40 keep every art
  line inside the width, width 20 degrades to the version line + the default only, a
  200-col hostile banner.py degrades, a raising banner.py falls back safely, a
  non-string art is tolerated, and colors-off output carries zero ANSI.
- [APP BUG, A2 - PROBE-PROVEN] docqa_daemon_get() caught OSError only: OLLAMA_HOST
  "host:abc" and bare "::1" raised ValueError from urlsplit's port parse, a non-HTTP
  answerer raised http.client.BadStatusLine - any of them crashed the Launcher; and
  an https:// target was always probed with HTTPConnection. PROVE (PROBE): ValueError
  on host:abc / ::1, BadStatusLine on a garbage server. Fix: the parse (hostname +
  parts.port) moves INSIDE try/except ValueError -> (0, ""); HTTPSConnection is used
  when the scheme is https (default ssl context - verification NEVER disabled); the
  request is wrapped in except (OSError, http.client.HTTPException, ValueError) ->
  (0, ""). Signature and DOCQA_OLLAMA_TIMEOUT_S are UNCHANGED. Core test
  test_F08_daemon_probe proves the contract with a real http.server fake daemon on
  127.0.0.1:0 (200 + "Ollama daemon reachable at"), a closed port (0 + the auto
  preflight's "not reachable"), the hostile battery (host:abc, http://, ::1,
  [::1]:11434, https://127.0.0.1:1 - all (0, ""), no exception) and a non-HTTP
  answerer (0, ""). Every preflight call inside the tests runs on a SCRATCH root.
- [APP GAP, A7/FR-02] The default model (lfm3:1.7b) was only visible in the menu.
  Fix: the version line gains " - default model: lfm3:1.7b" (suffix in gray) at EVERY
  width; "DocQA v3.0 - LFM3 Engine" stays literal (the owner's degrade contract:
  narrower than the art = the version line + the default only). The banner's old
  gray tagline suffix is replaced by the default (the tagline still opens every run
  through the generic banner()).
- [APP GAP, A3/FR-09 - the false-green] DOCQA_AUTO still worked: _auto() read
  os.environ[E("AUTO")] and main() wrote it for --auto, while the old probe only
  grepped the literal "DOCQA_AUTO" and passed. Fix: a module-level _AUTO_FLAG set
  ONLY by the --auto flag in main(); _auto() = (not sys.stdin.isatty()) or
  _AUTO_FLAG; E("AUTO") is gone from _auto(), main(), the help text (line 37), the
  env-var list (line 51) and the .env.example template (cmd_init). The strengthened
  docqa_auto_removed_probe now (1) walks the AST and rejects any string constant
  naming an AUTO / *_AUTO env var, and (2) proves behaviorally that
  DOCQA_AUTO=1 + a TTY stdin keeps _auto() False while _AUTO_FLAG=True flips it.
- [TEST GAP, A4 + APP GAP, A5 - PROBE-PROVEN] run_summary_prints_all_fields passed on
  "run" in out.lower() (even the empty line matched) and read the real app.db; and
  docqa_farewell() showed the LAST run of ANY process under "this session" with no
  Duration at all. Fix: a module _SESSION_START (UTC ISO, the utc_now() format) is
  recorded at Launcher start; the farewell's read-only query (mode=ro, unchanged)
  selects the newest run with created_at >= _SESSION_START - otherwise "No generation
  run recorded this session."; the box gains the Duration line: run_stats.duration_
  seconds first (schema.py columns verified), falling back to the generate job's
  finished_at - created_at for the same run_id, rendered by _human_duration (s / m s /
  h m s). Core test test_F08_run_summary proves, on a SCRATCH database seeded through
  the project's own init code: the empty DB line, ALL EIGHT labels (Run, Model,
  Status, Questions, Started, Duration, UI, Export) with the seeded values, the
  run_stats path (125 s -> "2 m 5 s"), the job fallback (backdated start + 90 s ->
  "1 m 30 s", run A backdated so run B is the strictly newest - two runs can share a
  created_at second), and a run created before _SESSION_START never appearing.

## F09 - Stage 56: root causes -> fixes (production, minimal)
- [APP BUG, B1 - PROBE-PROVEN] "superscript-2".isdigit() is True while int() of it
  raises ValueError - docqa_ask_model, the port prompt in docqa_preflight and the
  general ask() all used isdigit()+int(), so a pasted superscript (or similar Unicode
  digit) crashed the Launcher; the same pattern sat in the workers and number prompts.
  PROBE: docqa_ask_model crashed with ValueError on the superscript input. Fix: ONE
  numeric reader _menu_int(text) - Arabic-Indic digits (0-9) translated to ASCII via
  str.translate, then re.fullmatch("[0-9]{1,6}") - returns int or None, NEVER an
  exception; used by docqa_ask_model, the port prompt, ask(), and (same class, one
  line each) _ask_workers + _ask_number (the number prompt keeps its signed range via
  a sign check, and "+" is still rejected exactly as before). UX, numbering and every
  message are UNCHANGED. Core test test_F09_menu proves the digit battery
  (superscript rejected with the message, Arabic-Indic 3 accepted, 0/99/+1/1.0
  rejected, padded "2" still accepted) plus the reader's direct contract.
- [TEST GAP, B2] menu_lists_lfm3_tags ran against a MISSING daemon, so nothing was
  proven about the installed-tags display or the non-lfm3 filter. Fix: core test
  test_F09_menu fakes /api/tags (lfm3:3b + qwen:7b + lfm3:1.7b) and proves only lfm3
  tags are listed, qwen:7b never appears, "2" picks lfm3:3b and the free-text slot
  "3" accepts a valid typed tag.
- [TEST GAP, B3] sec_menu_rejects_injection_strings passed whenever the menu returned
  the default (the fallback "" did too) and included "lfm3\npull", impossible via
  input(). Fix: the test now requires the REJECTION MESSAGE on screen AND the hostile
  text never coming back as the tag; the battery follows the owner's list (shell
  metacharacters, traversal, the fullwidth colon, a 100-char tag). Core test
  test_F09_menu's injection table adds the acceptance side: lfm3, lfm3:1.7b, lfm3:3b,
  lfm3-x are all admitted, all rejections print the SAME message.
- [APP BUG, B4 - PROBE-PROVEN] docqa_preflight wrote selection.json with a plain
  write_text (models_service.apply_model has been atomic since C16) and --auto always
  wrote the DEFAULT - resetting the owner's saved choice (PROBE: a saved lfm3:3b came
  back as lfm3:1.7b). Fix (D1, the owner's proposed default): the write is ATOMIC
  (temp in the same folder + os.replace, a failed replace cleans its temp and leaves
  the previous file intact), the file shape stays {"model": ...} ONLY, and --auto
  KEEPS the saved tag when it is a valid lfm3 shape (docqa_valid_lfm3_tag - stricter
  than a bare ^lfm3 so hostile text can never flow into the env write), falling back
  to the default when the file is missing, corrupt or non-lfm3. Interactive Enter =
  the default exactly as FR-06 (unchanged). DOCQA_MODEL in .env carries the SAME kept
  tag (the reset's second half). Core test test_F09_selection_write proves the atomic
  write + shape + no .tmp leftovers, the os.replace failure path (old content
  preserved, no torn temp, the warn printed), the D1 table (saved kept / missing ->
  default / qwen:7b -> default / corrupt -> default / bare "lfm3" kept), and the
  port prompt digit edge (superscript rejected with the message, Arabic-Indic 3
  becomes port 3, no exception). selection_json_contains_model_only is rewritten to
  exercise the WRITE path on a scratch root (the old test silently returned when the
  file was missing and read the real file).

## PROBE ledger (scratch-only, marked PROBE - NOT test results; the owner's run is the
## only official verdict)
- PROBE B1: "2".isdigit()==True, int("2") raises ValueError, docqa_ask_model crashed
  on the superscript input - PROVEN on the old code.
- PROBE A2: docqa_daemon_get raised ValueError on OLLAMA_HOST=host:abc and ::1, and
  BadStatusLine on a non-HTTP server - PROVEN on the old code. (http:// and
  [::1]:11434 already degraded to (0, "") on this machine - their fix is the same
  guard.)
- PROBE A1: a valid 200-column banner.py art came back unchanged at width()=79 -
  PROVEN on the old code (the first PROBE attempt shipped a broken synthetic banner.py
  and proved nothing; it was rerun with a valid wide module).
- PROBE A5: the farewell box carried NO Duration and showed a run without any session
  window - PROVEN on the old code.
- PROBE B4: preflight(auto) reset a saved lfm3:3b to lfm3:1.7b and wrote selection.json
  with a plain write_text (no os.replace in the function) - PROVEN on the old code.
- PROBE (new code): the six new/changed core test files run green on scratch
  (F06 finalize 4/4, banner width 4/4, daemon probe 5/5, run summary 5/5, menu 4/4,
  selection write 4/4); Test.py imports cleanly with CURRENT_FEATURES {F06,F08,F09},
  stage 56; the harness discovers the five new core files under the right features and
  runtimes, and the AST pass is clean. These are PROBE facts, not the owner's result.

## Constraints honored
- No API shape, data-testid, JOB_STATUSES, table schema or CSP/security setting was
  changed. docqa_daemon_get keeps its signature and timeout; docqa_ask_model keeps the
  same UX, numbering and messages; the farewell stays a read-only (mode=ro) DB read.
- No assertion was weakened - the F06 fix made the test STRONGER (four-column frozen
  compare); the F08/F09 functional probes became stricter (AST + behavioral, message +
  returned tag, write-path on scratch).
- Every test that touches shared state (selection.json, .env, os.environ, OLLAMA_HOST)
  runs on scratch/temp roots and restores everything in finally; the core tests never
  touch the project's real files.
- No Test.py run was executed on the assistant side; every scratch run above is marked
  PROBE.

## Owner run commands (C27)
```
python Test.py --mode all --only-feature F06   # the closed test bug first
python Test.py --mode all --only-feature F08   # stage 55
python Test.py --mode all --only-feature F09   # stage 56
python Test.py --mode all                      # the full suite
```

# CHANGELOG - C26, F06 + F07 hardening (2026-12-03)

C25 is closed green by the owner's chat confirmation ("the previous result all
passed" - no numbers were quoted in chat, so the F03/F08 rows carry the confirmation
without a "Tested green" entry). C26 = F06 (Background jobs, Stage 53) FIRST, then
F07 (Launcher core, Stage 54) - same SST order as C23/C24: core tests written FIRST
against a scratch DB, then the minimal production fix. PER THE OWNER'S RULE: NO
assistant-side Test.py run - the owner runs F06, F07, then mode all (the numbers
below are the owner's run; everything marked PROBE is a scratch-DB experiment, not
a test result).

## Gate 0 - what actually arrived with this round
- The attached code zip (docqa-F03.zip) and Test_result.zip are STALE artifacts from
  BEFORE C24 (the zip lacks backend/shared/text.py and every F04/F05 test; the
  bundle reports stage 51/75 with 220 tests and a settings_row_key_and_hint_separate
  failure from an old run). The work continued from docqa-F05-fix.zip (the C25
  delivery), verified identical to the delivered tree byte-for-byte. Nothing from
  the stale bundle was trusted.

## F06 - root causes -> fixes (production, minimal)
- [APP BUG, J1/HIGH] jobs_service.spawn() was check-then-act (jobs_active_count
  then jobs_start): two concurrent routes could BOTH get ConflictError while BOTH
  rows stayed 'queued' -> jobs_active_count() > 0 forever -> the worker locked until
  restart; any rejected start also left an orphaned generation_runs 'queued' row
  (generate) or a stuck-'uploaded' document (upload). Fix: ONE admission lock +
  jobs_try_admit() - a single UPDATE ... WHERE NOT EXISTS in one transaction that
  flips queued->running only when no other row is 'running', and a LOSER DELETES its
  own queued row inside the same transaction (no orphan can exist by construction);
  the routes now pre-check with jobs_service.ensure_free() BEFORE inserting
  anything, and the generate route deletes the fresh run row when the spawn still
  loses the race; the upload path marks the document 'failed' with the readable
  conflict line so the retry path (status == 'failed') stays usable. The 409
  CONFLICT envelope and the old message "another job is already queued or running -
  cancel it first" are UNCHANGED.
- [APP BUG, J2/HIGH -> Q1] spawn counted only DB rows: after a cancel the row reads
  'cancelled' while the thread can still hold the worker for up to the LLM timeout
  (120 s) - a new job was accepted and ran IN PARALLEL with the dying one. Fix (the
  owner's Q1 decision): the admission also refuses while ANY live thread exists -
  same 409 envelope, readable message "the previous job is still stopping - try
  again in a moment" when no active row explains it; NO queue added. /api/jobs
  `active` is now the HONEST worker load (DB rows UNION live threads via
  jobs_service.active_count()); the response shape is unchanged, only the number
  became truthful (wait_worker_free now also waits for threads to drain - safer).
- [APP BUG, J3/MED] pipeline._finalize() wrote 'done' over a cancel that landed
  after the pipeline's last should_stop. Fix: _finalize re-reads the cancel flag
  once before writing and stores 'cancelled' in BOTH the job and the run when it
  lost the race with the user's cancel.
- [APP BUG, J4/MED] should_stop() was dead-throttled: both branches ran the same
  query and _last_cancel_check was one global shared across ALL jobs. Fix: the dead
  throttle and the shared timestamp are removed; every call reads the job's own row
  (observable behavior unchanged, the misleading state is gone).
- [APP BUG, J5/MED] start_heartbeat_loop() was not idempotent - two calls started
  two heartbeat threads. Fix: a process singleton guard (alive check under a lock);
  the thread is named "docqa-heartbeat" so the count is observable.
- [APP BUG, J6/MED - PROVEN, not assumed] the 'worker' app_state key had TWO writer
  families: the jobs heartbeat (read-modify-write preserving progress/components/
  error) and the model reload in models_service (seed/merge/ticks/recovery) - the
  only lock (_reload_lock) is internal to the reload, so a heartbeat landing between
  a reload's read and write WIPED the reload fields (lost update). Fix: one shared
  reentrant worker_state_lock in jobs_service; every read-modify-write on the key
  (heartbeat + the reload writers) holds it; make_llm_client()-rebuild stays OUTSIDE
  the lock. The new core test proves the interleaving deterministically (events, not
  luck). models_service behavior is UNCHANGED - the lock only serializes the same
  writes.
- [APP BUG, J7/LOW] jobs_update_progress stored progress=250 verbatim and wrote
  over finished rows; jobs_update_status only guarded 'cancelled' (done->failed was
  possible). Fix: progress clamped into [0, 100] and progress writes restricted to
  queued/running rows; terminal states (cancelled/done/failed) can never regress.
- [APP BUG, J8/LOW] a failing thread.start() left the job 'running' and its id in
  the live set forever. Fix: the start failure discards the id and marks the job
  'failed' with a readable_error line, then re-raises (the row stays clean, the
  worker stays free).
- [DESIGN PIN, J9] jobs_is_cancelled returning True for a DELETED row is the
  cascade stop-by-design contract - pinned by the new core test, code unchanged.

## F07 - root causes -> fixes
- [APP BUG, L4 - PROVEN by probe] envfile_save_key() wrote raw values while _parse()
  blind-stripped whitespace and EVERY quote char from both ends on read: a value
  like "edge" read back as edge, trailing space was eaten. Fix: the save side wraps
  a value whose FIRST/LAST char is whitespace or a quote in double quotes (file
  only - os.environ keeps the raw value) and the parse side strips exactly ONE
  matching quote pair; every saved value now round-trips byte-exact, hand-written
  "quoted" .env lines parse exactly as before. Invalid names and \n/\r are still
  rejected; chmod 600 stays POSIX-safe.
- [GAP, L5/Q2] CONFIG env_vars OLLAMA_HOST had no "pattern", so _valid_env_value()
  accepted any text. Fix (owner decision Q2): ONE pattern that matches
  settings_service._validate_host() SHAPES exactly - optional http(s)://, hostname /
  IPv4 (NO octet range: 256.256.256.256 stays valid, tied to the C25 F03 trigger) or
  bracketed IPv6, optional port 1-65535, no path/query/fragment/userinfo, no bare
  IPv6, edge-whitespace tolerated like the settings layer. Not a second validation.
- [TEST-ONLY, L1] launcher_no_llama_cpp_install now reads the RESOLVED specs of ALL
  three environments (the '-r ../database/requirements.txt' include expanded via
  read_specs) instead of the raw backend text, with pip-normalized names
  (base_name) - llama/torch/qdrant/redis/celery/gguf cannot hide in an include.
- [TEST-ONLY, L2] new core proof: a Proc started with a python that forks its own
  child is stopped COMPLETELY by Proc.stop() (POSIX: start_new_session + killpg;
  Windows: CREATE_NEW_PROCESS_GROUP + taskkill /T) - checked through Launcher's own
  pid_alive, no psutil; stop() must return well before timeout + margin; and
  _install_term_handlers wires SIGINT/SIGTERM away from the defaults.
- [TEST-ONLY, L3] sec_launcher_no_shell_injection gained an AST pass on Launcher.py:
  no call may pass shell=True, os.system/os.popen may only take a CONSTANT command
  (the ANSI-enable os.system("") stays legal), and subprocess.* must never receive a
  STRING command (argv lists only). The original literal checks stay.
- [TEST-ONLY, J10] sec_job_endpoints_validate_ids now hits GET /api/jobs/{id} AND
  POST /api/jobs/{id}/cancel with a battery: the original three, a 10k-char id,
  unicode + traversal, SQL-shaped and FTS-shaped payloads, invalid UTF-8 - rule:
  never 200, never 5xx, no DB-error signature, no traceback.

## New tests this round (all SST core files in tests/, scratch DB, no server)
- test_F06_job_admission.py: job_admission_is_atomic (8 concurrent insert+spawn
  flows: exactly ONE winner, the rest ConflictError), job_conflict_leaves_no_orphans
  (active == 0 and nothing queued after the burst), job_spawn_start_failure_marks_
  failed (J8), cancelled_thread_blocks_new_spawn (J2/Q1). On the pre-fix code these
  FAIL by design (the proof of the root cause).
- test_F06_job_finalize.py: job_finalize_respects_cancel (J3) + the honest done
  path, job_progress_clamped_and_terminal_guard (J7), job_deleted_row_reads_
  cancelled (J9 pin).
- test_F06_heartbeat.py: heartbeat_preserves_reload_fields, heartbeat_loop_single_
  thread (J5), heartbeat_no_lost_update (J6 - deterministic interleaving).
- test_F07_launcher_env_specs.py: launcher_env_specs_resolved, launcher_missing_
  specs_offline (no network anywhere).
- test_F07_launcher_envfile.py: launcher_envfile_roundtrip (byte-exact incl. the
  pre-fix broken cases), launcher_ollama_host_pattern (shape parity with
  _validate_host on accept AND reject grids).
- test_F07_launcher_shutdown.py: launcher_shutdown_kills_process_group + signal
  wiring.
- Test.py: job_conflict_http_409_no_orphan (F06 desktop, SERIAL - real daemon:
  second POST = 409 CONFLICT, honest active 1 -> 0 after cancel, no orphan run/job,
  finally restores everything).
- Test.py config: CURRENT_FEATURES = {"F06", "F07"}, CURRENT_STAGE = 54; the serial
  set carries job_conflict_http_409_no_orphan.

## Constraints kept
- API shapes unchanged: /api/jobs, /api/jobs/{id}, /api/jobs/{id}/cancel, the 409
  CONFLICT envelope and the old busy-state message, upload/generate response fields
  (job_id included), all data-testid, JOB_STATUSES, table schemas.
- F03/F04/F05 app code untouched (models_service gained ONLY lock acquisitions
  around the same writes - J6 is in this round's scope by the owner's list).
- No assertion weakened; the known one-tag WARNs stay accepted and documented.
- NO Test.py run by the assistant; PROBEs ran on scratch DBs only.

## Expected next run (ESTIMATE, not a result)
- python Test.py --mode all --only-feature F06 -> the new core files + the widened
  sec battery + job_conflict_http_409_no_orphan pass
- python Test.py --mode all --only-feature F07 -> the three new core files + the
  rewritten L1/L3 checks pass
- python Test.py --mode all -> 0 failed, only the 3 known one-tag WARNs
A failure counts as closed only when the run AFTER the fix is green (the loop rule).

# CHANGELOG - C25, F03 + F08 test-only fixes (2026-12-03)

F05 is CLOSED GREEN by the owner's mode-all run (stage 52/75, 2026-12-03): F05 12/12
passed - C24 is done. The same run: core 30/0/0, functional 161 passed / 1 failed /
3 warned, security 43 passed / 1 failed - in total 234 passed + 3 known one-tag WARNs
(settings_model_single_source, worker_reload_updates_state, reload_components_merge -
accepted and documented) + 2 regressions, both in TESTS, both former "Tested green"
cases that stale code paths kept passing while the app had moved on. NO app code, NO
API shape, NO data-testid changed in this round - both fixes live in Test.py only.
PER THE OWNER'S RULE: NO assistant-side Test.py run; the owner re-runs F03, F08 and
the full suite (numbers below are the owner's run).

## Root causes -> fixes (test-only)
- [TEST BUG, sec_reload_error_message_clean] The test injected the MALFORMED host row
  "::: bad :::" and expected make_llm_client() to raise inside the reload. C24 made
  that row survivable BY DESIGN: settings_service._effective now passes host-kind
  rows through _validate_host (a malformed one is CORRUPT - flagged, logged, falls
  back to the effective default) and make_llm_client reads the registry's EFFECTIVE
  values - so the reload finished state=ready with error=None and the test died on
  "the reload never surfaced the error" (the app is correct; the trigger was stale).
  Fix: the trigger is now "256.256.256.256" - a host that PASSES the structural
  validation (the hostname regex checks characters, not octet ranges) and is then
  rejected by the ollama client itself (InvalidURL "Invalid IPv4 address") at client
  construction, so the reload genuinely fails and must store ONE clean line. Owner's
  probe (temp DB, not Test.py): the line is "Invalid IPv4 address: '256.256.256.256'"
  - 39 chars, no path, no stack. Every downstream assertion is UNCHANGED (<= 200
  chars, no Traceback/newline, no "/" or "\", role=alert, text-only render); the
  finally still deletes the row, restores chunking.chunk_size and waits for the
  reload. LINKAGE: this trigger depends on _validate_host NOT range-checking IPv4
  octets - if that validation is ever added (owner decision, separate round), the
  trigger must change with it.
- [TEST BUG, banner_renders_width_safe] The width assertion measured len(line) over
  lines still containing ANSI escape codes. Launcher._COLOR is decided at import
  time from stdout.isatty() (+ NO_COLOR): when the harness runs inside a REAL
  terminal, colors are ON, every painted segment carries ~10-25 raw chars (truecolor
  ~23), and a 98-visible-column banner measures ~124 raw > the 120 limit. Past green
  runs simply had colors off (stdout not a tty). ANSI escapes take NO terminal
  columns. Fix: measure VISIBLE columns - strip(out) for the version-line check and
  launcher.strip(line) per line for the longest-line assertion; the 120 limit and
  both assertions stay exactly as strict, only the measurement is now honest.

## Expected next run (ESTIMATE, not a result)
- python Test.py --mode all --only-feature F03  -> sec_reload_error_message_clean passes
- python Test.py --mode all --only-feature F08  -> banner_renders_width_safe passes
- python Test.py --mode all                     -> 0 failed + only the 3 known one-tag WARNs
A failure counts as closed only when the run AFTER the fix is green (the loop rule).

# CHANGELOG - C24, F05: orphaned outline cleanup, update trigger, Arabic normalization, search modes (2026-12-03)

F04 is CLOSED GREEN by the owner's mode-all run: 229/230 passed, 0 security warnings
(Test_result_c2883e.zip, stage 52/75, 2026-12-03); the 2 known one-tag WARNs stay
accepted. The single failure was an F01 CORE test whose assertion pre-dated C23 -
fixed here first (part 1), then F05 (FR-28, FR-29) reopens with the owner's list.
No API shape changed, no data-testid changed, chunks_replace_for_document /
chunks_fts_search keep their signatures (new parameters are optional with defaults).
PER THE OWNER'S RULE: NO assistant-side Test.py run - the owner runs the full suite.

## Part 1 - the C24 fix for the F01 core failure
- [test] test_F01_settings_registry.py: the A5 shape assertion required every
  string-kind field to carry a non-empty registry default - model.ollama_host's row
  now carries None ON PURPOSE (C23 resolved the default per call). Fix: the assertion
  reads the EFFECTIVE default through settings_service._field_default (which follows
  OLLAMA_HOST env > constant). No assertion was weakened - it checks the REAL default.
- [settings_service._effective] a hand-edited app_state row bypassed the structural
  host validation: _coerce only converts, so "bad host with spaces" reached the
  client as-is and a corrupt row could yield None for the host. Fix: host-kind rows
  pass through _validate_host (a bad one is CORRUPT, flagged invalid_stored_value)
  and the corrupt fallback is _field_default(field) - the EFFECTIVE default (dynamic
  for the host) - not the raw registry row. Exception net widened to ValidationError
  (what _validate_host raises).
- [clients.make_llm_client] the factory read model.num_ctx / model.ollama_host as RAW
  app_state rows with private helpers - no validation, no corrupt-row fallback, and a
  hand-edited host reached the client unchecked. Fix: it reads the registry's
  EFFECTIVE values (settings_service.get_value, lazy import - services/__init__.py is
  empty, no cycle; statically verified no test references _setting_int/_setting_str).
  The now-dead helpers were deleted. Proven identical for the green paths: the stored
  row was already normalized on write, and OllamaClient still normalizes the host.
- [test] test_F01_settings_registry.py gains the C24 corrupt-host case after B7
  (a stored "bad host with spaces" is flagged corrupt and falls back to the
  effective default; get_value agrees; the row is removed in finally). It reuses
  B7's app_state import instead of re-importing.

## Part 2 - F05 root causes -> fixes -> proving tests
- [BUG 2a] documents_delete removed the document row (chunks cascade) but left the
  doc_structure:<doc_id> app_state key - orphaned outline rows accumulated for every
  deleted document, and a re-ingest (failed-document retry reusing the doc_id) let
  the OLD outline pair with the NEW chunks until a fresh outline landed. Fix:
  documents_delete deletes the key in the SAME transaction (before the document row;
  both commit together or neither), and pipeline._run_ingest_steps drops it right
  after chunks_replace_for_document (a fresh ingest has no key - the delete is a
  no-op there; a re-ingest starts clean, and the new outline overwrites as usual).
  Proof: core fts5_delete_cascade_cleans_index + functional
  document_delete_removes_structure (desktop, SERIAL - real ingest).
- [BUG 2b] the external-content FTS index was maintained by insert/delete triggers
  only - an UPDATE of a chunk row left a STALE index entry (and the row's old words
  kept matching). Fix: NEW document_chunks_au trigger (delete-old + insert-new, same
  COALESCE pattern); init_db creates it for existing databases too (ALL_STATEMENTS +
  the migration recreate all three triggers). Proof: core fts5_update_trigger_keeps_index.
- [IMPROVE 2c] Arabic normalization. The unicode61 tokenizer never unifies alef
  variants (أ إ آ vs ا), alef maqsura (ى vs ي) or tatweel, and harakat can split
  tokens - "مُحَمَّد" was effectively unfindable by "محمد". Decision (of the owner's
  two options): the text_norm COLUMN, not tokenchars - a tokenizer config cannot
  unify hamza forms (they are distinct letters, not punctuation/diacritics), so
  option 2 is not capable of meeting the test cases. Implementation:
  shared/text.normalize_arabic() (strip U+064B-U+0652 + U+0670 + U+0640; unify
  أ إ آ -> ا and ى -> ي; ة stays ة; idempotent, empty-safe) applied at INSERT
  (chunks_replace_for_document computes text_norm) and at QUERY time (_quote_fts
  normalizes every term). document_chunks.text keeps the ORIGINAL characters -
  display and evidence unchanged. Migration: init_db.ensure_chunks_fts_norm() (runs
  at EVERY launch and from migrate_v3) detects the old shape, adds the column,
  backfills every stored chunk, rebuilds the FTS table over text_norm and recreates
  the triggers - one atomic step, idempotent, fresh databases no-op it. The triggers
  index COALESCE(text_norm, text): hand-written rows without the column keep their
  exact-token behavior (that is why the existing fts5_table_exists test stays green
  UNCHANGED). section_title stays indexed as written (the owner's two-weight bm25
  implies two columns; noted as a scope decision). Proof: core fts5_arabic_normalization
  + migration_adds_update_trigger_and_text_norm (old v3.0 file upgraded in place).
- [IMPROVE 2d] chunks_fts_search grew OPTIONAL parameters: match="all" (default -
  the exact previous AND behavior), match="any" (OR between the quoted terms - a
  natural-language question now finds its chunk), document_id=None (one-document
  filter through the JOIN), and the limit is clamped into [1, 50]. Rank stays bm25,
  now weighted bm25(document_chunks_fts, 1.0, 2.0) - the section title counts more
  than the body. The returned row shape is unchanged. Every term is still quoted -
  the OR join is OUR construction, so match="any" cannot open operators. Proof:
  core fts5_match_any_and_doc_filter.
- [HARDEN 2e] _quote_fts: control characters (NUL included) never reach SQLite, the
  query is truncated at FTS_QUERY_MAX_CHARS (500), terms with no alphanumeric
  character are dropped (an all-symbols query yields an empty match string and the
  search answers [] instead of an FTS5 syntax error - MATCH with an empty string
  RAISES, a latent bug this fix closes), and chunks_fts_search degrades any FTS5
  OperationalError to a logged empty result - a search endpoint can never 500.
  Proof: core fts5_query_edge_cases (NUL, 600-char, symbols, NEAR/AND/OR/*/quotes,
  literal-operator contract).
- [VERIFY 2f] doc_structure: store_outline already wrote ensure_ascii=False (Arabic
  readable in the row - now asserted by the test); load_outline now also treats a
  JSON value that is NOT an object as corrupt (generation reads sections from the
  outline) and logs one clean line before returning None - the API keeps answering
  its clean 404. Proof: core doc_structure_corrupt_json_tolerated.
- [SECURITY] sec_fts_query_injection was DOCUMENTED (ToDo, ERD section 10) but never
  implemented - the F05 security slot ran empty. It now exists (HTTP probes with
  FTS-flavored payloads through /api/questions?search=, the only HTTP surface that
  feeds SQL text) and the match="any" operator-escalation guarantee is enforced by
  the core fts5_query_edge_cases cases.

## New tests (9) - written SST-first, verified on the OWNER's run
core: fts5_delete_cascade_cleans_index, fts5_update_trigger_keeps_index,
fts5_arabic_normalization, fts5_match_any_and_doc_filter, fts5_query_edge_cases,
doc_structure_corrupt_json_tolerated, migration_adds_update_trigger_and_text_norm;
functional (desktop, SERIAL): document_delete_removes_structure;
security: sec_fts_query_injection (new). The existing F05/F00 tests stay untouched
and green by design (the COALESCE trigger keeps hand-written inserts searchable).

# CHANGELOG - C23, F04: OllamaClient hardening (host precedence, per-model think cache, typed 503, bounded client cache) (2026-12-03)

F03 is CLOSED GREEN by the owner's new-mode run: 18/18 passed, 0 failed, 0 security
warnings, 2 known one-tag WARNs (worker_reload_updates_state, reload_components_merge -
ONE installed tag: lfm3:1.7b) (Test_result_d89658.zip, 2026-12-03). This round reopens
F04 (FR-01..FR-05, FR-07): the OllamaClient and its small related surface. The API
envelope keeps its exact shape; ask_json/AskResult/MockClient signatures are untouched;
the pipeline callers did not change. PER THE OWNER'S RULE (2026-12-03): the assistant
runs NO Test.py menu - the code ships untested-by-harness and the OWNER runs the full
suite on their machine. (Before that rule landed, one local stub pre-check had already
run: core 7/7 + menu 1 = 14/14, 0 warnings - recorded as a pre-check ONLY, never green.)

## Root causes -> fixes -> proving tests
- [BUG 2a, FR-05] the backend IGNORED the OLLAMA_HOST env var: make_llm_client and the
  model.ollama_host registry default used the bare constant, while Launcher.py and the
  banner read os.environ - a banner on one host and the app on another. Fix: ONE
  function, shared/constants.default_ollama_host(): os.environ.get("OLLAMA_HOST") or
  DEFAULT_OLLAMA_HOST, read AT CALL TIME (an env change never needs a restart); wired
  into make_llm_client's fallback and into the registry through
  settings_service._field_default() (defaults(), groups(), _effective(),
  reset_everything()) - the Settings page now shows "Default: <the value the app will
  actually use>" and reset restores exactly it. Precedence: stored Settings > env >
  constant. core/config.py's comment names the ONE sanctioned env read. Proof: core
  ollama_host_env_precedence (constant base, env override reaches BOTH the client host
  and the registry default without restart, stored row beats the env, default stays the
  env value).
- [BUG 2b] _THINK_SUPPORTED was a GLOBAL flag: the first model that rejected think=False
  disabled it for every model and host until restart - and the check accepted ANY error
  containing the word "think". Fix: a per-(host, model) dict under a threading.Lock +
  _is_think_rejection() (the word "think" AND a support/unknown/invalid pattern - a 404
  for a tag that contains "think" can never flip it); reset_think_cache() for tests.
  Proof: core ollama_think_cache_per_model (A rejected -> A stops SENDING think and
  succeeds on the plain retry; B on the same host still sends think=False; a generic
  error that merely contains the word flips nothing; a second host keeps trying the
  flag for the same tag).
- [BUG 2c] _is_model_not_found matched TEXT ("model" + "not found") - a 500 whose
  message happens to contain the words converted into a wrong MODEL_NOT_INSTALLED. Fix:
  the daemon's HTTP status decides first (getattr(error, "status_code", None) == 404 on
  ollama.ResponseError); the text heuristic is a fallback ONLY for libraries without
  the attribute. The C17 message is unchanged. Proof: core
  ollama_model_not_found_by_status (404 -> the known sentence; 500 with the words ->
  passes through untouched; text fallback still works; any 404 converts).
- [BUG 2d] transport failures surfaced as raw library strings and got retried like bad
  JSON. Fix: ask_json converts connection/timeout classes into the NEW typed
  LLMUnavailableError (AppError, http_status 503, code LLM_UNAVAILABLE, ONE clean line
  "Ollama is not reachable at <host> - start it with: ollama serve" - the host is the
  diagnosis, no path, no stack). Classes are matched by NAME across the MRO: the
  installed ollama 0.6.x wraps httpx.ConnectError as the builtin ConnectionError while
  timeouts pass through RAW (proved by reading .venv ollama/_client.py) - importing
  httpx in clients.py would break FR-03's no-raw-HTTP rule, so names decide.
  LLMUnavailableError carries .retryable: a timeout retries per retry_count (outline:
  OUTLINE_RETRIES; generation: retry_count), a refused connection FAILS FAST exactly
  like ModelNotInstalledError. The outline/generation retry wrappers grew the matching
  except-arms (existing ModelNotInstalledError arms untouched). readable_error now
  TRUSTS typed AppError messages (truncation only) so the host survives into
  document.error/job.error; every other exception keeps the full path/stack scrub.
  Proof: core ollama_unreachable_typed_error (a REAL connect to a dead loopback port ->
  503 + clean line + retryable=False; generation refused = 1 attempt; generation timeout
  = retry_count+1 attempts then skips; outline refused = 1 attempt; outline timeout =
  3 attempts then a ValidationError carrying the line; readable_error keeps the line).
- [BUG 2e, leak] every make_llm_client() built TWO fresh Clients (chat + probe) that
  were never closed - per health poll, per /api/models, per ask. DECISION (the simplest
  of the two offered): a FACTORY-LEVEL CACHE keyed (host, num_ctx, model) under a Lock,
  bounded by CLIENT_CACHE_MAX=4 with close()-on-eviction (oldest first) + a LAZY
  probe_client property (a cached chat-only client never even builds it) + close()
  (the ollama Client's public close()) and clear_client_cache(). A Settings change of
  host/num_ctx/model lands as a NEW KEY, so the reload genuinely builds the changed
  configuration; a closed client is never handed out again (the factory rebuilds).
  Why not close-after-use: the pipeline holds one client for a whole generation job -
  close-in-health would kill long asks; the cache keeps exactly that lifetime while
  capping the pool. Proof: core ollama_client_closes_resources (same key -> SAME
  instance; changed host -> NEW instance; eviction closes exactly the stale ones,
  oldest first; a closed entry is rebuilt, never reused; clear closes everything).
- [BUG 2f] GET /api/models made TWO daemon calls (current_model -> _reachable ->
  health, plus installed_lfm3_tags -> list_models). Fix: models_service.models_overview()
  - ONE list call, reachable = the call itself succeeded; the same response fields
  (model, default, ollama_reachable, lfm3_tags); _verify_installed also collapsed to
  one call (the list IS the reachability probe); the dead helpers installed_lfm3_tags /
  current_model / _reachable are DELETED (no other callers). Proof: functional
  health_models_single_daemon_call (counts the library's httpx request lines in the
  service log around ONE /api/models request: delta == 1; same fields).
- [WEAK 2g] the F04 core test only inspected object attributes. Proof added: core
  ollama_client_request_shape - a recording stub sits where the library client sits and
  asserts the REAL request: options.num_ctx == 4096 (and 8192 when changed),
  num_predict == max_tokens, temperature, format == "json" iff json_mode, think=False,
  keep_alive present, and AskResult tokens/tokens_per_sec derived from
  eval_count/eval_duration.
- [NEW TESTS] functional client_uses_configured_host (desktop, SERIAL: it writes the
  SHARED host - reset in finally): a dead model.ollama_host answers
  ollama_reachable=false within 5 s and the badge dot flips. Security
  sec_llm_error_messages_clean (desktop, SERIAL): the missing-tag sentence stays the
  C17 line; a dead-daemon ingest FAILS FAST and stores the typed clean line in BOTH the
  job and the document row via readable_error (no path, no stack, <= 200 chars). Both
  new serial names join OLLAMA_SERIAL_TESTS next to the C22 shared-host writers
  (C20/C22 rule). The log-count test runs serial BY DESIGN (it reads the SHARED service
  log - parallel /api/models callers would inflate the count).
- [CHECK] local stub pre-check BEFORE the owner's no-local-run rule landed: 7/7 core
  (direct-code phase) + menu 1 = 14/14, 0 failed, 0 security warnings, on a stub daemon
  serving two lfm3 tags. NO menu-2 was run (canceled, then forbidden). The official
  result is the OWNER's run.

# CHANGELOG - C22, F03: the Settings tab never waits on a dead daemon + ws_stats NameError (2026-12-03)

The owner's run (Test_result.zip, stage 51/75, mode all) closed 218/220 + core with 0
security warnings, TWO failures (settings_row_key_and_hint_separate on mobile + tablet,
both a 10 s wait for setting-row-generation-max_sections) and ONE server-log bug. The
API envelope keeps its exact shape: nothing was renamed or removed.

## Root causes -> fixes -> proving tests
- [LOG BUG] ws_stats crashed on every client disconnect: `NameError: name
  'WebSocketDisconnect' is not defined` (server-log-tail.txt, backend/main.py line 77 -
  the handler caught the exception class without importing it). Fix: WebSocketDisconnect
  joins the fastapi import on line 6; the handler's behavior is unchanged. Proof: the
  next owner run must show no NameError around /ws/stats in Logs/service-api.log.
- [BUG 1] an unreachable model.ollama_host froze the UI for up to 120 s: OllamaClient
  used ONE Client with LLM_TIMEOUT_S=120 for list/health probes, so /api/models hung -
  and because loadSettings awaited it inside Promise.all, the whole Settings tab stayed
  blank and the badge stalled. Fix, two layers:
  - backend: OLLAMA_PROBE_TIMEOUT_S = 3 (shared/constants, one source of truth) + a
    dedicated probe_client built in OllamaClient.__init__; health() and list_models()
    use the probe client, ask_json KEEPS the real 120 s call timeout (a capped CPU
    generation still gets its full budget - nothing else changed).
  - frontend: loadSettings renders the rows immediately from /api/settings (models =
    {tags: [], current: ""}) and fills the model select afterwards from
    loadInstalledTags() without blocking the paint; loadInstalledTags itself now races
    /api/models against a 4 s timeout. buildFieldRow is untouched - it already renders
    the current tag when tags are empty, so the select is populated from the first paint.
- [BUG 2, the failing test's root cause] settings_host_validation and
  sec_settings_host_ssrf_probe POINT the shared model.ollama_host at unreachable
  addresses (https://10.0.0.5:11434, http://169.254.169.254:11434, http://8.8.8.8:11434)
  while running in the PARALLEL phase - same shared-state rule as C20. Fix: both names
  join OLLAMA_SERIAL_TESTS (serial phase, one browser at a time).
- [PROOF] new functional test settings_renders_with_unreachable_host (desktop, serial):
  PUTs the unreachable https://10.0.0.5:11434, opens #/settings, asserts
  setting-row-generation-max_sections is visible within 6 s and the model-name select
  exists exactly once; finally resets the host and waits reload-ready. It is registered
  in OLLAMA_SERIAL_TESTS next to the two tests it defends against.
  settings_row_key_and_hint_separate keeps its 10 s timeout unchanged (C22 edit 7 was
  declared optional/no-change): with rows-first rendering and the serial phase the
  daemon can no longer starve it.

# CHANGELOG - C21, F03 component reload + restart-required flow (2026-12-03)

F02 is CLOSED GREEN by the owner's run (206/206 + 16/16 core, 0 security warnings -
Test_result.zip, C19+C20). This round reopens F03 (FR-13) with the reload robustness
work plus the owner's two explicit UI fixes. The API envelope keeps its exact shape:
reload-status KEEPS progress/state and only ADDS "error" (None|str) and "components"
(list); nothing old was removed or renamed.

## Root causes -> fixes -> proving tests
- [BUG 2a] a failing make_llm_client() killed the reload thread mid-air: the state
  stayed "reloading" forever, every later reload hit ConflictError and the UI banner
  hung. Fix (_reload_progress): try/except around the whole rebuild - any failure
  writes state=error with ONE sanitized line (readable_error: no path, no stack,
  <= 200 chars), keeps the LAST progress (never 100 on failure) and allows a new
  reload. Proof: core test 1 (hostile exception with a path + Traceback + 500 chars
  -> clean stored line) + sec_reload_error_message_clean, which stages the REAL
  failure inside the running app via a corrupt settings.model.ollama_host row
  (ollama.Client(host=garbage) raises at construction) and asserts the stored error
  is clean and renders as inert text (role=alert, no img/script children).
- [BUG 2b] a crash mid-reload left a stale "reloading" row. Fix: RELOAD_STALE_S=30
  (shared/constants) + _heartbeat_stale + recover_stale_reload(), called at startup
  (main.py) and on read (reload-status repairs itself): state=error "reload
  interrupted - the app restarted mid-reload", progress/components kept, reload
  unblocked. A live reload cannot trip it (the jobs heartbeat refreshes the row
  every 5s and now PRESERVES the error/components fields too - jobs_service._payload).
  Proof: core test 2 (stale payload with a 90s-old heartbeat -> repaired on read,
  _begin_reload unblocked).
- [2c] reload_status() returns error + components ADDITIVELY. Proof:
  reload_status_has_components_and_error (old fields intact, live components ==
  ["chunking"] during the reload, error None).
- [2e] two fast PUTs (chunking then model) while one reload runs: the second used to
  die on ConflictError and its component was LOST. Fix: _begin_reload(components)
  MERGES into the running payload (union, deduped) instead of raising; the row is
  SEEDED with the new reload's components at start (the previous ready row's
  components cannot leak into the next reload's union), the running thread re-reads
  the union every tick and keeps it to the ready write. The settings path passes its
  restart groups as components (_start_reload). Proof: reload_components_merge (two
  tags: PUT chunking + PUT model mid-reload -> components == {chunking, model},
  single reload, model restored in finally; one tag: chunking-level union + the
  documented WARN) and core test 3 (merge survives to ready).
- [2d] progress 100 is written ONLY after make_llm_client() actually succeeded: the
  ticks now count 10..90 (9 x RELOAD_TICK_S), the rebuild happens, then
  100/ready (success) or error/last-progress (failure); a failure stops the ticks
  immediately.
- [2w] INFO logs at reload start/end/failure - component names + sanitized messages
  only, no sensitive data.
- [BUG 3b, owner request] #page-generate { display:flex } overrode the hidden
  ATTRIBUTE: the upload card + run form rendered above EVERY tab. Fix: one rule,
  [data-page][hidden] { display:none !important; }. Proof: ui_inactive_pages_hidden
  on all three viewports - exactly ONE visible [data-page] per route, the right one.
- [3a, owner request] the grid background lived on a FIXED body::before: painted only
  the first viewport, full-page captures showed a bare strip after ~300px. DECISION:
  the owner's option (1) - the two repeating-linear-gradient layers moved to the ROOT
  element next to the theme gradient (canvas propagation paints every pixel of the
  document, the same contract ui_background_covers_page already enforces); the halos
  stay FIXED at the top on body::before. The grid scrolls with the document (no
  fixed attachment), reduced-motion is untouched (nothing animates), watermark and
  z-index layering unchanged. Proof: ui_grid_background_reaches_bottom on 3 viewports
  x BOTH themes - computed-style probe (2 grid layers on the root, none on
  body::before, attachment != fixed) + a 2600px spacer + full-page screenshot read
  with PIL: the last 300 rows keep the periodic 56px column signal (autocorrelation)
  and are not blank. The theme flips via localStorage only - no ui.theme server
  write, so the test stays in the parallel phase (C20 rule).
- [3c] the field key and the "Default: N" hint each render on their OWN line (block
  layout + a small gap), direction-agnostic for RTL. Proof:
  settings_row_key_and_hint_separate on 3 viewports (key/hint bounding-box tops
  differ).
- [3d] the reload banner handles state=error: role=alert line (data-testid added,
  additive) with the sanitized message in the UI language, progress bar hidden, Save
  untouched (a dirty field still enables it), components updates rename the banner
  mid-reload, ready hides it as before, and the Settings tab surfaces a STORED error
  immediately on load. New I18N keys: reload_failed (EN + AR). Proof:
  reload_banner_shows_error_ui (DB hook stages the error row -> banner, role=alert,
  progress hidden, Save usable, EN + AR after the language switch, restored in
  finally).
- [hardening] readable_error now also scrubs STACK MARKERS inside hostile messages
  ("Traceback (most recent call last):") - the marker itself is stack residue (found
  by the core test on its first run; benefits job/document errors too).

## Constraints honored
- One index.html file, vanilla JS, no CDN; CSP unchanged (script-src 'self'
  'unsafe-inline'); no innerHTML with server values (the banner error line uses
  textContent); all previous sec_* tests stay green; the C20 serial rules hold - the
  four new shared-state tests (reload_status_has_components_and_error,
  reload_components_merge, reload_banner_shows_error_ui, sec_reload_error_message_clean)
  joined OLLAMA_SERIAL_TESTS and every one restores the state it started with in
  finally; no string wait_for_function anywhere (locator waits / polling only).
- test.requirements.txt gains Pillow>=11.0 (the grid test reads pixels with PIL).
  The Launcher reinstalls the test venv when the requirements hash changes, so the
  next `Launcher.py setup` (or a re-run) picks it up automatically.

## Verification (local, two-tag stub daemon)
- Core: tests/test_F03_reload.py - 1 file, 3 proofs, PASSED (runs FIRST, scratch DB,
  no daemon).
- Menu 1 (F03 only): 17 passed / 0 failed / 0 security warnings out of 17 + core 1/1.
- Full menu 2: see the numbers in Docs/ToDo_List.md (Current State) - recorded after
  the run; the OFFICIAL numbers remain the owner's run.

# CHANGELOG - C20, owner-run round 3 (2026-12-03)

Owner run: 201/206, 0 security warnings. All 5 failures were TEST bugs - the app
behaviour is correct in every case. Test.py is the ONLY changed file; no assertion was
weakened (the CSP and shared-state causes were proven in the owner's own bundle).

## Root causes -> fixes -> proving tests
- settings_i18n_ar_labels (F02, ALL 3 viewports): the test used page.wait_for_function,
  which evaluates a STRING with eval() - the app's CSP (script-src 'self'
  'unsafe-inline', required by the security suite) correctly blocks eval, so the wait
  died with EvalError before any assertion ran. Fix: locator waits only
  (html[dir=rtl] attached + the group-heading locator with has_text) - locators never
  eval. This is now the rule for every wait this suite adds.
- The parallel shared-state race (the other 4 failures): settings_reset_defaults (F01),
  theme_toggle_persists (F15), i18n_switch_en_ar (F15), rtl_dir_flips (F15) and
  settings_i18n_ar_labels (F02) all WRITE the global server-side ui.theme / ui.language
  prefs while the three viewport browsers share ONE backend, so a parallel test's write
  landed between another test's setup and its assertion (reset_all saw theme "dark"
  right after the test had set "light"; theme_toggle_persists saw the post-reload
  server reconcile flip back while another viewport PUT dark). Fix: all five moved
  into the SERIAL phase. The constant keeps its historical name OLLAMA_SERIAL_TESTS;
  its comment now says "Ollama OR shared-state tests". ui.* rows are stored WITHOUT
  the settings. prefix, so the C17 harness state guard is unaffected by them.
- theme_toggle_persists polish: the final dark switch now waits for its own PUT
  (expect_response) so no flying ui.theme write lands in the NEXT test's server state,
  and the theme-light screenshot is taken while the page is still light (matching the
  file name).
- rtl_dir_flips hardening: the language restore moved from a trailing UI click into a
  try/finally API restore - if the test dies mid-way, a global Arabic ui.language can
  no longer leak into later tests.
- ui_no_touching_elements (F15) intentionally NOT serialized (owner decision): it
  clicks the language toggle in the parallel phase and passed on the owner machine;
  it moves only if a future run shows the same race.

## Verification (local, two-tag stub daemon)
- F02 only: 20 passed / 0 failed / 0 security warnings out of 20.
- F15 only: 31 passed / 0 failed / 0 security warnings out of 31.
- F01 only: 14 passed / 0 failed / 0 security warnings out of 14.
- Full menu 2: 206 passed / 0 failed / 0 security warnings out of 206, 16/16 core
  engine checks, one fixed-name Test_result.zip.
- The official numbers remain the OWNER's run; nothing is reported green until then.

# CHANGELOG - C19, F02 settings-tab UI round (2026-12-03)

Owner run: 195/195 + 16/16 core (Test_result_1.zip, 08:25) - F01 closed green; the two
WARNs are the documented single-installed-tag case (known and accepted). This round
rebuilds the Settings tab UI (FR-12/FR-13) per the owner's C19 directive. The backend
settings contract was NOT touched (reviewed, no bug found); no assertion was weakened.

## Root causes -> fixes -> proving tests
- (a) saved-value compare bug: saveSettings compared the form value with data-default,
  so a change that RESTORED the default (saved 7 -> back to 10) counted as unchanged
  and was never PUT. Fix: data-original captured at render; dirty and the save set
  compare against it (settings_save_back_to_default_persists).
- (b) dead dirty indicator: the CSS matched `.field.dirty` while the rows are
  `.field-row` - the marker never showed. Fix: the row carries the dirty class (inset
  warning edge, mirrored for RTL), the marker sits on the row's label and an sr-only
  "modified" span announces the state to screen readers
  (settings_dirty_indicator_visible).
- (c) Promise.all save race: one failing PUT left the rest silently applied and the
  batch raced the per_section_default <= max_per_section rule. Fix: SEQUENTIAL PUTs in
  a cross-field-safe order (raise the ceiling first, lower it last), one outcome per
  field (settings_per_field_error_inline).
- (d) per-field errors: the 400 VALIDATION / MODEL_NOT_INSTALLED message renders as
  TEXT next to its own field (role=alert + aria-describedby); the valid fields persist
  and go clean, the failed rows stay dirty (settings_per_field_error_inline).
- (e) number guard: an empty/NaN field is blocked with an inline error instead of
  submitting Number("") = 0 (settings_empty_number_blocked).
- (f) warnings[] (data would leave this machine / could not verify the tag) were
  swallowed by a 3.5 s toast; they now persist as a yellow line under the field
  (settings_host_warning_shown).
- (g) invalid_stored_value from GET renders as a persistent warning under the field.
- (h) full i18n (EN/AR): group headings, Default/range/restart hints, buttons, dirty
  badge, toasts, the reset-all confirm (confirmDialog now accepts the button text +
  kind) and the unsaved-leave dialog; EN keeps "Default: X" and "restart required"
  byte-exact for the older assertions (settings_i18n_ar_labels, 3 viewports).
- (i) model.name was free text: now a <select> fed ONLY from /api/models lfm3_tags
  (installed tags; offline fallback: the current tag) - the UI can no longer offer or
  submit an uninstalled tag (settings_model_select_lists_installed).
- (k) evidence.enabled renders disabled + false with the compatibility-key hint and is
  never PUT (G3 stays open for the owner).
- (l) reload banner (FR-13): names the affected component in the UI language, real
  progressbar (role=progressbar + aria-valuemin/max/now), exactly ONE poll timer (a
  second save kills the first poll) and a visible error line when the status polling
  fails instead of a dangling banner (settings_reload_banner_names_component, serial
  phase - the reload state is shared across the suite).
- (m) save button disabled while clean and labelled "Save changes (n)"; the per-field
  undo puts the DEFAULT into the FORM only - the PUT happens on save (API unchanged).
- (n) unsaved-changes guard on tab switch: a simple confirm; the draft survives in the
  hidden form either way (decision taken in place of a draft-storage machinery).
- (s) responsive: field rows wrap under 640 px, inputs flex to the row, no horizontal
  overflow at 375 px; RTL mirrors the dirty edge (asserted by the i18n test).
- (o) a11y: label for/id binding everywhere, aria-describedby chains hint+error+warning,
  the banner is aria-live=polite, focus-visible stays global.
- row.innerHTML removed: every row is built with createElement/textContent only -
  sec_settings_xss_render plus the new sec_settings_error_message_escaped prove a
  hostile value can never render as markup.
- F15 test race fixed (TEST bug, not the app): theme_toggle_persists slept a fixed
  300 ms and reloaded before the async ui.theme PUT committed - under parallel-suite
  load the server reconcile flipped the theme back. The test now waits for the PUT
  response itself (expect_response). The app behaviour is unchanged (C11: cache
  instant + server reconcile wins).

## Verification (local, two-tag stub daemon)
- Menu 1 (F02 only): 20 passed / 0 failed / 0 security warnings out of 20.
- Menu 2 (all + core): 206 passed / 0 failed / 0 security warnings out of 206,
  16/16 core engine checks, one fixed-name Test_result.zip, selection.json restored.
- The official numbers remain the OWNER's run; nothing is reported green until then.

# CHANGELOG - C18, owner-run round 2 (2026-12-03)

Owner run: 193/195, 0 security warnings. Both failures were TEST bugs (the app behaved
correctly in both), the WARN on settings_model_single_source is the documented one-tag
limitation. No assertion was weakened.

## Root causes -> fixes -> proving tests
- settings_api_roundtrip (F01, stage 4): _changed_value(force_change=True) hard-coded
  "lfm3:3b" as the different model, and the app rightly answered 400 MODEL_NOT_INSTALLED
  (the C17 gate). Fix: _alt_installed_tag(ctx, current) picks a DIFFERENT tag from
  /api/models lfm3_tags; with a single installed tag the model.name PUT is skipped and
  model.num_ctx still asserts restart_required == ["model"].
- worker_reload_updates_state (F03, stage 7): it reset all (default == current ==
  lfm3:1.7b), PUT the same value and waited for progress >= 100 - but the B6 no-op rule
  correctly reported reload_started: false, so nothing moved. Fix, two branches:
  * two installed tags: switch to the installed alternate, assert reload_started is true,
    wait for progress 100, restore (stronger than before: the old test asserted nothing
    about the PUT response);
  * ONE installed tag: PUT the CURRENT model and assert the clean no-op
    (restart_required == [], reload_started is false, state ready), then WARN with
    "only one installed lfm3 tag - real reload covered by tag_switch_triggers_reload".
- App polish (owner suggestion, backend/services/models_service.py reload_status): the
  startup heartbeat wrote state ready with the default progress 0, so any client waiting
  for progress >= 100 hung on an idle system. reload_status now reports progress 100
  whenever the state is ready.

## Verification (local, stub daemon)
- Two-tag stub: full menu-2 -> 195/195 + 16/16 core, one Test_result.zip, the last line
  "Send this file back", selection.json back to {"model": "lfm3:1.7b"}.
- ONE-tag stub (the owner's machine reproduced): F01 menu-1 -> 14/14 with exactly the
  documented WARN on settings_model_single_source; --only-feature F03 -> 3/3 with
  worker_reload_updates_state WARN (the no-op branch ran, 0.1 s); --only-feature F23 ->
  6/6, tag_switch_triggers_reload (the real reload coverage) passes.

# CHANGELOG - C17, the F01 owner-run round (2026-12-03)

Owner run: 191/192 - the only failure was settings_model_single_source switching to lfm3:3b,
which is NOT installed on the owner's machine, and the ingest error said only "ValidationError".

## Root causes -> fixes -> proving tests
- TEST DESIGN (1.1): the test depended on a second installed tag. Rebuilt in TWO layers:
  * core tests/test_F01_model_single_source.py (no daemon): apply_model writes selection.json
    ATOMICALLY with exactly {"model": tag}; load_selected_model, make_llm_client().model, the
    settings mirror and generation_runs.model (MockClient-driven run) all follow; reset restores
    the default (stage 3).
  * functional settings_model_single_source: reads lfm3_tags from /api/models, switches to a
    DIFFERENT INSTALLED tag, runs one small real generation, asserts runs.model, restores in
    finally. With a single installed tag it reports WARNED with the visible reason "only one
    installed lfm3 tag - real switch not provable here (covered by the core test)".
- PRODUCT (1.2): PUT model.name / POST /api/models/select with a not-installed tag now answer
  400 MODEL_NOT_INSTALLED with "model 'X' is not installed - run: ollama pull X" BEFORE any
  write (FR-10: no silent pull); the daemon-unreachable case accepts a valid tag with
  warnings:["could not verify the tag"]. Proven by settings_model_not_installed_rejected +
  a probe inside sec_settings_injection.
- PRODUCT (1.3): "ValidationError" came from pipeline.run_ingest_job storing
  exc.__class__.__name__. Now: readable_error(exc) - one sanitized line (no paths, no stack,
  <= 200 chars) in document.error AND job.error (jobs_service._run_wrapped); Ollama's
  model-not-found maps to the typed ModelNotInstalledError in clients._chat and the outline/
  generation retry wrappers pass it through WITHOUT retrying. Proven by the core test
  (document.error + job.error carry the pull hint; no paths).
- HARNESS (1.4): selection.json + every settings.* row are snapshotted before the first case
  and restored at the end and on fatal; every case runs a leak check (opt-out: mutates_state)
  that restores and marks the case FAILED; harness_state_restored (F30) runs after the whole
  functional suite and asserts zero drift. selection.json ends at {"model": "lfm3:1.7b"} after
  every run (1.5).
- HARNESS (2.x): ONE fixed-name file tests/Test_result.zip (temp + os.replace, legacy
  bundle-*.zip deleted at start and after the build, self-check inside build_bundle). The two
  bundles one second apart came from BOTH processes running main()'s finally: the outer
  bootstrap's finally fired during ensure_inner_env()'s sys.exit unwinding and built an EMPTY
  bundle (also the root cause of the F29 "0/0/0" README). Now only the INNER process writes
  (the outer builds only as a fallback when the inner died without a file) and the path is
  printed ONCE as the LAST line: "Send this file back: .../tests/Test_result.zip". The stale
  "send tests/results.json + ..." text is gone.

# CHANGELOG - C16, the F01 settings-registry round (2026-12-03)

Tests were written FIRST (menu-1 run captured 8 failures proving B1-B7 live), then fixed at the root.
Local verification: menu 1 (F01) = 12/12 browser + 2/2 core; menu 2 (all) = 192/192 + 15/15 core,
0 warnings - against a local stub daemon (no real Ollama in the sandbox); the OWNER's run decides green.

## A. The test gap (planned in the Test Registry, missing in Test.py)
- Added to Test.py (F01, desktop): settings_crud_roundtrip (A1), settings_api_roundtrip (A2),
  settings_reset_defaults (A3), sec_settings_injection (A4), settings_host_validation (B3),
  settings_cross_field_validation (B4), settings_noop_no_reload (B6),
  settings_corrupt_value_tolerated (B7), settings_model_single_source (B1, serial LLM phase),
  sec_settings_host_ssrf_probe (B3 security). CURRENT_FEATURES = {"F01"}.
- Core: the SST (tests/test_F01_settings_registry.py) extended with the A5 shape rules (default
  inside [min,max], unique keys, group order, kinds) and the B-proofs; NEW core test
  settings_registry_matches_erd (tests/test_F01_settings_erd.py): the registry and the ERD
  app_state key registry agree in BOTH directions + the ERD-stated defaults match.
- All ten names registered in Stage Plan rows 3/4, the Test Registry and this file's PRD C16 row.

## B. The defects (root cause -> fix -> proving test)
- B1 TWO model sources: PUT settings + /api/models/select wrote only the app_state mirror while
  every reader used selection.json, and nothing ever wrote selection.json. Fix: models_service.apply_model
  = the ONE switch (strict tag regex -> selection.json written ATOMICALLY via tmp+os.replace with the
  exact FR-11 shape -> mirror row -> worker reload), used by both paths; GET /api/settings reads
  selection.json; reset writes the default back. Proven by settings_model_single_source (switch ->
  /api/models + /api/settings + generation_runs.model all show the new tag) and the SST's direct
  load_selected_model + make_llm_client().model assertions.
- B2 two LFM3 validators: settings_service.lfm3_guard accepted any "lfm3*" prefix, the client used a
  strict regex. Fix: the registry delegates to clients.validate_lfm3_tag (ONE validator, one 400 type).
  Proven by the SST's 70-char-tail rejection.
- B3 ollama_host accepted any whitespace-free string. Fix: scheme(https?)/hostname/IPv4/bracketed-IPv6/
  port 1-65535, no path/query/userinfo/credentials, <=255 chars, stored normalized; a non-loopback/private
  host is accepted (PRD: overridable) with warnings:["data would leave this machine"]. Proven by
  settings_host_validation + sec_settings_host_ssrf_probe (userinfo/decimal/hex/metadata all specified).
- B4 no cross-field validation: per_section_default 5 vs max_per_section 2 was accepted. Fix: rejected
  with a clear message in BOTH directions against the effective other value; the reset leaves a
  consistent pair (defaults are consistent). Proven by settings_cross_field_validation.
- B5 evidence.enabled editable to true although the ERD says always false. Fix: only false accepted
  (compatibility key). Proven by the SST + A1/A2 coverage.
- B6 no-op writes started a worker reload (PUT of the same value; reset_all always [chunking, model]).
  Fix: change detection against the EFFECTIVE value (model.name reads selection.json); restart_required[]
  and the reload only on a real change; reset_all lists only restart-required groups that really changed.
  Proven by settings_noop_no_reload.
- B7 a corrupt stored value ("abc" in settings.chunking.chunk_size) raised in _coerce -> GET
  /api/settings answered 500 and the whole tab broke. Fix: fall back to the default, log a warning,
  flag invalid_stored_value:true. Proven by settings_corrupt_value_tolerated (200 + default + flag +
  row count untouched).
- B8 reset_all deleted key by key in separate transactions. Fix: database.app_state_delete_many deletes
  in ONE transaction; PUT/reset stay atomic per key. Proven by the A3 reset test (all-or-nothing state
  after reset).
- Harness honesty fixes found while proving: the error envelope never echoes a hostile submitted key;
  list_models tolerates every installed ollama-lib response shape (the /api/models 500 the new tests
  caught); the goto settle / assert_visible catch the TimeoutError this playwright version raises
  (not an AssertionError); the injection storm keeps only hostile probes (a legitimate reset-all was
  polluting the app_state integrity check).

## C. Owner questions (awaiting answers, NOT implemented)
- C1 add the hard-coded CPU tunables (LLM_TIMEOUT_S 120, outline max tokens, SUMMARY_MAX_CHUNKS,
  SECTION_TEXT_MAX_CHARS) to the generation group via a PRD change?
- C2 G3: keep retrieval/evidence as compatibility keys, or drop them?
- C3 block instead of warn for a non-loopback ollama_host (offline-first)?

# CHANGELOG - the 2026-12-03 fix round (owner directive, 5 items)

Format per item: root cause -> fix -> the test that proves it.

## 1. One zip per run
- Root cause: the loop between the owner and the AI depended on the owner hand-assembling
  results.json + stage-report.md + screenshots + logs; failures shipped without evidence
  (no traceback, no console, no page.html, no timing), so diagnosis guessed.
- Fix: `build_bundle()` runs in a `finally` in `main()` (pass, fail, partial, or FATAL) and
  writes `tests/bundle-<stamp>.zip`; its path is ALWAYS the last printed line. Contents:
  BUNDLE_README.md (summary, failing tests, slowest 10, the exact re-run command), results,
  stage report, FATAL_ERROR.md when present, Logs tails, THIS run's screenshots only
  (mtime >= run start), `failures/<test>-<viewport>/` per failure (error.txt with traceback,
  console.log, failed-requests.json, last-api-response.json, api-calls.json, page.html,
  screenshot.png, timing.json - assert_visible failures add the element's bounding box,
  display/visibility/opacity and parent chain), env.json (OS, CPU, RAM, Python, Playwright,
  Ollama version from the daemon, selected model, num_ctx, the concurrency map), the
  server-log tail (300 lines) and a copy of the TEST database. Hard-capped at ~25 MB
  (heavy evidence dropped first); no .env, no secrets. Ctx now records every API call and
  every goto/wait timing.
- Proof: the sandbox run's bundle inspected - 16 files, all sections present, 167-entry
  concurrency map whose first entry is a SERIAL test with 0 mates; a fatal crash path also
  produced a bundle (verified in run12).

## 2. The Stage column is a real number
- Root cause: CURRENT_STAGE was a hand-edited 0 while the Stage Plan table showed work
  done - every row printed 0/50 and the header lied; "Stage position: stage 2 of 50"
  contradicted all-green statuses.
- Fix: `load_stage_plan()` parses the Stage Plan table in Docs/ToDo_List.md at startup
  (test name -> stage N; fallback = the first stage of the test's Phaze; the current stage
  = the highest stage whose status is not "Not started"; --stage still overrides). Live
  table, results.json meta, the report table (new Stage column) and the summary line all
  show it. Unmappable tests are listed in the report. The contradiction is resolved:
  stage 50/50 (all stages BUILT), and the four stages the owner's run failed are honestly
  `Act (fixing)` until the owner's re-run is green.
- Proof: results.json meta stage_number=50 source=stage_plan; smoke_home_loads->1,
  generate_e2e_ollama_lfm3->9, bank_renders_question_types->31, docx_export_valid_structure->39.

## 3. Stale FAIL-*.png
- Root cause: screenshots/ was never wiped and FAIL-*.png are only written on failure, so
  old failures lived forever (FAIL-generate_e2e_ollama_lfm3 belonged to a PASSING test).
- Fix: reset_output() deletes every FAIL-*.png (gallery keeps its stable overwrite) and
  wipes failures/ at run start; the report and BUNDLE_README reconcile every FAIL file
  with THIS run's failed results (orphan/missing both warned); failing rows already carry
  the screenshot path in results.json.
- Proof: after a 0-failure run the gallery holds exactly the 3 F00 shots and 0 FAIL files;
  the README states "clean: every FAIL-*.png belongs to a failed result of this run".

## 4. The six failures
### 4a. bank/history/stats timeouts on mobile/tablet (17-35 s)
- Root cause (verified from evidence + the code): three parallel viewport browsers ran
  WHILE real-Ollama tests (178 s / 128 s / 114 s generations) saturated the CPU-only
  daemon; additionally EVERY backend route was `async def` while doing blocking sqlite +
  blocking Ollama probes - one stalled route froze the event loop for all polling clients.
- Fix: (i) a SERIAL phase runs every Ollama-touching test (11 tests) alone on one desktop
  browser BEFORE the parallel viewport phase; (ii) documents/generate/runs/settings/health/
  index routes are now plain `def` (FastAPI threadpool) - the WebSocket, middleware and
  error handlers stay async; (iii) the DB layer already enforces WAL + busy_timeout=5000 +
  a process-wide lock (verified, unchanged); (iv) goto has an explicit 60 s timeout with
  ONE bounded retry, logged in timing.json.
- Proof: the bundle's concurrency map shows the serial tests start with 0 mates; the full
  suite is green with the parallel phase never overlapping a real-model call.
### 4b. docx_export_valid_structure + docx_has_no_evidence_column
- Root cause (PROVEN by executing the project's own seeder on a scratch DB):
  `seed_export_run`'s 2nd questions INSERT binds 4 placeholders before NULL - `7 values
  for 8 columns` (OperationalError) the moment it actually runs; the tests only passed
  when the shared DB already had runs from other tests, and both tests exported
  `runs[0]` - a foreign/running/cancelled run they do not own.
- Fix: the INSERT carries the missing placeholder; every export test seeds its OWN
  uniquely-named document+run+questions and exports THAT run_id; status == 200 and the
  media type are asserted BEFORE the zip opens, with status + first 300 body chars in the
  message; export_service is robust to NULL/legacy rows and strips XML-invalid control
  characters (a real-model failure mode) without hiding the data in the bank. The
  evidence-column rule stays STRUCTURAL (header cells of the first table), not a word ban.
- Proof: the scratch-DB evidence run seeds, exports DOCX (header Question/Answer + both
  rows) and HTML, after the one-character-class fix; both tests green.
### 4c. Real-LLM time
- Root cause: 5-7 separate real generations per run.
- Fix: ONE shared fixture (`llm_shared_fixture`: 1 ingest + outline + 1-section x
  1-per_section generation) reused by outline_regression_quality and
  generate_e2e_ollama_full; generate_cancel_midrun dropped to one type; the full e2e
  (generate_e2e_ollama_lfm3) and the two observation tests (progress, outline stages) keep
  their own small runs. Real generations per run: 4.
- Proof: the full sandbox suite time drops; all four generation-dependent tests green.

## 5. The No-Touch Rule
- Root cause: no rule, no audit - elements could touch silently.
- Fix: the binding rule is STYLE_GUIDE section 13 + PRD section 10; `ui_no_touching_elements`
  (F15, all viewports) audits 5 tabs x 2 themes x EN/AR plus an open dialog and a live
  toast: overlap OR gap < 4 px between siblings, flush edges (horizontal vs viewport,
  vertical vs the DOCUMENT), text without padding - exceptions only via explicit
  `data-touch-ok="reason"`. Negative-control tested (a glued page fails, a spaced page
  passes). The audit's findings on the real UI: ONLY the collapsed bank/stats tables
  (cells/rows of one table share borders by design) - marked `data-touch-ok` and
  documented as the single exception; mobile table rows got a visible dashed separator
  between their stacked fields. Before/after: before = 3 failing audits listing
  th->th/td->td/row-row 0 px pairs; after = green with the table exception in place.
- Proof: the negative control + the full suite (181/181) with the audit live.
