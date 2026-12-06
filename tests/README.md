# tests/ - The Direct-Code Engine Checks (Core-Testing)

> This folder holds the CORE tests of the project: small standalone scripts that prove each
> ENGINE piece works BY DIRECT CODE, before it is ever judged through the UI. The SST files
> (`test_Fxx_*.py`) live directly here - there is no `core/` subfolder and NO other subfolder: Test.py writes its result files
> (`results.json`, `stage-report.md`, `FATAL_ERROR.md`) directly here every run. The F01 core
> tests are test_F01_settings_registry.py (sst_settings_registry - the registry contract,
> extended C16 with the shape rules + the single-model-source proofs) and
> test_F01_settings_erd.py (settings_registry_matches_erd - the registry and the ERD key
> registry must agree in both directions) and test_F01_model_single_source.py (the model
> has ONE source of truth + human-readable failures; no daemon needed). Every run produces
> ONE file: tests/Test_result.zip (fixed name, atomic overwrite) - send that back.
>
> EVERY run produces **ONE** file: **`tests/Test_result.zip`** - a FIXED name that each run
> overwrites atomically (temp file + os.replace, so an interrupted run never leaves a half
> file). Legacy `bundle-<stamp>.zip` files are deleted at run start. Its path is the LAST
> line of the output: `Send this file back: .../tests/Test_result.zip` - it already contains
> results.json, stage-report.md, the screenshots, the failure evidence, env.json, the logs
> tail and the test database, so nothing else needs sending.


## The rule this folder enforces

**Never trust code that "looks right".** A module can import cleanly, a model can load
perfectly, and the ENGINE that runs it can still be wrong - and the bug then hides behind
the whole stack (UI -> API -> service -> engine) and eats hours. A core test runs the piece
directly, on a KNOWN input, and asserts the KNOWN expected result:

```
import it  ->  load it  ->  RUN it on a known input  ->  assert the known output class
```

## The file contract

| Rule | Value |
|---|---|
| Name | `test_Fxx_<what>.py` (the Fxx ties the file to its feature) |
| Runs with | a PROJECT venv (`# CORE_RUNTIME: backend` default; also `database`, `test`, `system`) |
| Needs | NO server, NO browser, NO other test - fully standalone |
| Data | creates its own scratch data; DB-touching tests build their own scratch DB via the project's own init code |
| Pass | exit code 0. Anything else (or a timeout) = failed |
| Header markers | optional, parsed by Test.py: |

```python
# CORE_FEATURE: F03          # override the feature (else parsed from the file name)
# CORE_RUNTIME: backend      # which project venv executes this file (default backend)
# CORE_TIMEOUT: 600          # seconds; a hanging engine is a failure, not a wait
# CORE_TITLE: model load + engine run   # display name in the live table and the report
```

## What gets a core test (and what does not)

Gets one: model loaders, inference/pipeline calls, PDF/report generators, email composing,
payment SDK wrappers, image/file processing, parsers (CSV/PDF/Excel), pure algorithms
(rating, matching, distance, scheduling), the query layer on a scratch DB, websocket
handshakes, data transforms (pandas/numpy).

Does NOT: plain CRUD through HTTP (covered by `@case` + `@security_case`), pure UI layout
(covered by the three viewports), anything the framework already proves.

## The sanity-assert rule (the difference between a check and a ritual)

A core test MUST assert on the result of running the engine - not just call it:

- WRONG ritual: `engine.run(x)` and exit 0 (passes while the engine returns garbage).
- RIGHT check: `result = engine.run(KNOWN_INPUT)` then assert the output shape, type,
  and value class of `result` (and `assert result is not None` FIRST - a swallowed
  exception returning `None` is the most common engine bug of all).

## What a core test proves

A green core test is the proof that the engine piece works in isolation, on a known
input, with the project's real dependencies - BEFORE the feature is judged through the
UI. The proof lives in the run itself: `tests/stage-report.md` records every
core file with its verdict, and the Phaze row in `ToDo_List.md`'s Test Registry lists
the core files next to their functional and security pairs.
