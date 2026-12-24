# Plan: Readiness loop (PREPARING)

**Spec**: .planning/specs/eval-readiness.md
**Epic**: `rag-eval-retrieval-e2e`, feature 4
**Created**: 2026-12-24
**Status**: done
**Branch**: `feature/eval-readiness` from `rag_eval` (`9dc36f9`), worktree `.worktrees/eval-readiness`. On the owner's go, it is merged locally into `rag_eval` with `--no-ff`.

---

## Stack

Python 3.13 uv package `services/analytics`. There is no Kotlin and no Next.js, so the spartan Controller/Manager/Repository layering does not apply. The loop is a stage component in the middle layer:
- It calls the store (#1), the recipe client (#2) and the ingest driver (#3).
- #7's executor calls it.
- It never calls `Store.transition` (D4).

Run tests with `cd services/analytics && uv run pytest -W error`. Baseline: 916 tests, all green on `rag_eval` (`9dc36f9`).

## Facts checked while planning (2026-12-24)

- **`Store(path, now=...)` takes an injectable clock.** `promote_oldest` sets both `preparing_started_at` and `progress_changed_at` to `now`. `set_progress`, `record_fingerprint` and `mark_first_xadd` are all `_update_preparing`, so each returns `False` once the run has left `PREPARING`, which is the A10 signal. `set_progress` raises `ValueError` if `total` falls below the stored high-water mark.
- **`record_fingerprint` overwrites.** The loop calls it only when `run.fingerprint` is null (A2).
- **`tests/store/store_helpers.py` has `FakeClock` (`__call__`, `advance`) and `run_in(store, status)`.** `tests/store/__init__.py` exists, so `from tests.store.store_helpers import FakeClock` works if `tests` is importable. Otherwise the plan copies the 10-line class (task 2 checks which).
- **`RunConfig` today:** `k`, `max_attempts`, `progress_window_s`, `readiness_timeout_s`, `unreachable_streak`, `index_status_deadline_s`, `retrieve_deadline_s`, `io_deadline_s`. They are loaded through `_RUN_INTS` in `config.py`. A cross-check already exists: `readiness_timeout_s > progress_window_s`.
- **Config fixtures:** `tests/conftest.py` builds `RunConfig` directly (`service_config()`) and holds a `SERVICE_TOML` string. `tests/test_config.py` has a `SERVICE` dict of string values. Both break without a new required key, the same as in #3.
- **`RecipeClient.index_status(hashes)`** checks that the returned hashes match the request order, and raises `RecipeProtocolError` (a `RecipeCallError`) if not. `DocumentState.attempts`, `.reason` and `.retryable` are meaningful only when `status == "FAILED"`.
- **`IngestDriver.publish(document, attempts) -> PublishResult(hash, attempts, entry_id)`.** It raises `IngestError` (`str()` is the failure reason) or `ValueError` for bad `attempts`. It also has a `recipe_name` property.
- **The recipe returns early for duplicates.** `rag.ingest.service.process` returns `Indexed` when `registry.exists(hash, namespace)`, so a stall resend of a document that has since been indexed costs one registry read.
- **The G3 containment test** is `tests/test_generated.py::test_g3_runtime_modules_never_import_rag_service`, parametrized over `["config.py", "recipe_client.py", "ingest_driver.py"]`.

## Plan decisions

- **PD1 — Fakes live in `tests/readiness_fakes.py`, a plain module** (the #1 gotcha: not a conftest).
  - `FakeRecipeClient(name="A")` takes a script: a list where each entry is an `IndexStatusResult`, a callable `hashes -> IndexStatusResult`, or an exception instance to raise. Each `index_status(hashes)` call takes the next entry, and the last entry repeats. It records every call's `hashes`. A helper `status(fingerprint, **by_hash)` builds results from `"INDEXED"`, `("FAILED", attempts, reason, retryable)` or `"NOT_INDEXED"`.
  - `FakeDriver(recipe_name="A")` records `(hash, attempts)` per `publish`, returns `PublishResult` with ids `"1-0"`, `"2-0"`, … and can be told to raise on the n-th call.
  - `FakeStop(clock)` has `wait(timeout)`, which advances the clock by `timeout` and returns `is_set()`, plus `set()`, `is_set()` and `set_after(n)` (set on the n-th wait).
  - `docs(n)` builds `manifest.Document`s with distinct 64-hex hashes and paths `d0.md`, `d1.md`, ….
- **PD2 — One clock for the store and the loop.** Tests build `Store(tmp, now=clock)` and `ReadinessLoop(..., clock=clock)` with the same `FakeClock`, and `FakeStop` advances it. Then `preparing_started_at`, `progress_changed_at` and the loop's `now` all share one timeline, and T1/T2 set an old start with `clock.advance` before promoting.
- **PD3 — `stop` is typed as a small Protocol** (`wait(timeout: float) -> bool`, `is_set() -> bool`). `threading.Event` satisfies it and #7 passes one; tests pass `FakeStop`. G3 uses a real `threading.Event` that is already set.
- **PD4 — Module shape (`src/analytics/readiness.py`):**
  - Outcome dataclasses, `PrepareOutcome`, `REASON_LIMIT = 500`.
  - Pure reason builders, each returning a clipped string:
    - `non_retryable_reason(failed: list[tuple[path, reason]])`
    - `cap_reason(path, attempts, last)`
    - `timeout_reason(timeout_s, indexed, total)`, with minutes = `ceil(timeout_s / 60)`, so the configured timeout is reported, not the elapsed time
    - `unreachable_reason(error, during_preparing: bool)`
    - `fingerprint_reason(old, new)`
  - `ReadinessLoop.prepare` plus private `_poll`, `_send` and `_step`. Per-call state (`last_sent: dict[str, int]`, `last_stall_resend_at: datetime | None`, `streak: int`) lives in a small `_Attempt` dataclass created inside `prepare`, never on `self` (D1: nothing between calls).
- **PD5 — Poll batching (A8).** `_poll` splits the hashes into chunks of `INDEX_STATUS_MAX = 100` and joins the documents. A `RecipeUnreachable` from any chunk makes the whole poll unreachable (one streak step), and a `RecipeCallError` from any chunk fails the run. The fingerprint is taken from the first chunk. If the chunks disagree, that is `RecipeProtocolError`-like: `Failed("recipe <name> sent a malformed response: fingerprint changed between batches")`.
- **PD6 — Next-attempt arithmetic** (D1, D2, A5):
  - Retryable `FAILED` with recorded `r`: if `hash in last_sent and r < last_sent[hash]`, the document is pending (stale failure). Otherwise `next = r + 1`.
  - Stall resend of a `NOT_INDEXED` document: `next = last_sent.get(hash, 0) + 1`. A document never sent in this call counts as sent once at 0, which is exactly R7.
  - Cap: `next > max_attempts` → return `cap_reason(path, next - 1, last)`, where `last` is the recipe reason or `"no progress"`. Nothing is sent.
  - After each successful publish: `last_sent[hash] = next`.
- **PD7 — Initial send** (A3): runs once, after the first answered poll's checks 1–4 (A6) and only when the re-read run has `first_xadd_at is None`. Documents go in manifest order. `mark_first_xadd` is called after the first successful publish only. A `False` return → `Abandoned`.
- **PD8 — `prepare` re-reads the run.** `store.get_run(run.id)` at entry and after each poll's writes, for the timer columns. `None` or a status other than `PREPARING` after entry → `Abandoned`. At entry, a passed `run.status != PREPARING` → `ValueError` (G4).
- **PD9 — Logging** uses `logging.getLogger(__name__)`. There are no log assertions in tests beyond one `caplog` check in H1 that a send line names hash, attempts and cause.
- **PD10 — Config:** `readiness_poll_s` is added to `_RUN_INTS`, plus a cross-check `readiness_poll_s < progress_window_s` with the message `run.readiness_poll_s must be less than run.progress_window_s (<poll> >= <window>)`. `analytics.toml` gets `readiness_poll_s = 5`. The `max_attempts` comment changes to `# ingest retries after the first send (attempts 0..3, 4 sends); center's key of the same name counts total sends (spec D2)`.
- **PD11 — L1 is not in this build's acceptance.** It needs a reset of the compose `eval` namespace (`docker compose exec rag-consumer ... reset_index`), which wipes eval collections. It is folded into #9's acceptance run unless the owner asks for it here.

## Components

| Component | Type | Purpose |
|---|---|---|
| `RunConfig.readiness_poll_s` | Config field | A1 |
| `Ready`, `Failed`, `Stopped`, `Abandoned`, `PrepareOutcome` | Frozen dataclasses / union | D4, A9, A10 |
| Reason builders | Pure functions | A7 |
| `ReadinessLoop.prepare` | Stage component | A2–A6, D1–D3 |
| `FakeRecipeClient`, `FakeDriver`, `FakeStop`, `docs()` | Test helpers | PD1 |

## File locations (new)

| File | Location | Purpose |
|---|---|---|
| `readiness.py` | `services/analytics/src/analytics/` | Outcomes, reason builders, `ReadinessLoop` |
| `readiness_fakes.py` | `services/analytics/tests/` | PD1 fakes |
| `test_readiness.py` | `services/analytics/tests/` | H, R, F, T, G1–G5 |

## Files to change

| File | What changes | Why |
|---|---|---|
| `services/analytics/src/analytics/config.py` | `RunConfig.readiness_poll_s`, `_RUN_INTS`, cross-check | A1, PD10 |
| `services/analytics/analytics.toml` | `readiness_poll_s = 5`; `max_attempts` comment | A1, D2 |
| `services/analytics/tests/test_config.py` | `SERVICE` gains the key; C1 tests; shipped-value assert | C1 |
| `services/analytics/tests/conftest.py` | `SERVICE_TOML` and `service_config()` gain the key | Builds `RunConfig` directly |
| `services/analytics/tests/test_generated.py` | G3 parametrize gains `readiness.py` | G6 |
| `services/analytics/README.md` | Short "Readiness loop" section: outcomes, reasons, timers | Docs |

## Tasks

### Phase 0: Setup

| # | Task | Files |
|---|---|---|
| 0 | Create worktree `.worktrees/eval-readiness` on a new branch `feature/eval-readiness` from `rag_eval`. Symlink `.planning` as before (never `git add` it). Run `uv sync` and the baseline (916). No commit. | — |

### Phase 1: Config

| # | Task | Files |
|---|---|---|
| 1 | `[run].readiness_poll_s`. Write the C1 tests first: missing, `0`, a `bool`, a string, and `≥ progress_window_s`, each reported with the other problems in one `SetupError`; the shipped toml loads with 5. Then add the field, `_RUN_INTS`, the cross-check, the toml value and the `max_attempts` comment (PD10). **4 files** (deviation, as in #2 and #3: the conftest builds `RunConfig` directly). | `config.py`, `analytics.toml`, `tests/test_config.py`, `tests/conftest.py` |

### Phase 2: Loop (depends on Phase 1)

| # | Task | Files |
|---|---|---|
| 2 | Write the fakes (PD1) first, then outcomes, reason builders (PD4) and `REASON_LIMIT`. Tests: reason formats for F1/F2 (distinct sorted reasons, count, paths), cap, timeout (ceil minutes), unreachable (both forms), fingerprint; F8 (every builder clips to 500). Check whether `tests.store.store_helpers.FakeClock` is importable; otherwise copy it into the fakes. | `readiness.py`, `tests/readiness_fakes.py`, `tests/test_readiness.py` |
| 3 | `prepare` skeleton: entry checks (G4, PD8), `_poll` with batching (PD5), fingerprint record or mismatch (A2), `set_progress`, all-`INDEXED` → `Ready`, initial send (PD7), the poll/sleep loop with `stop` (A9). Tests: H1–H4, G1, G3, G4, G5. | `readiness.py`, `tests/test_readiness.py` |
| 4 | Failure paths in the A6 order: non-retryable, readiness timeout from the stored `preparing_started_at`, unreachable first call, the unreachable streak (D3), `RecipeCallError`, `IngestError`. Tests: F1–F7, T1, T3. | `readiness.py`, `tests/test_readiness.py` |
| 5 | Retries and stalls (PD6): retryable resend, stale-failure guard, stall rule with `last_stall_resend_at`, the cap. Tests: R1–R7, T2, T4. | `readiness.py`, `tests/test_readiness.py` |
| 6 | Stale writer: every guarded write's `False` → `Abandoned` (A10). Tests: G2, by moving the run to `FAILED` with `store.transition` from inside a scripted fake poll. Containment: add `readiness.py` to G3 (G6). | `readiness.py`, `tests/test_readiness.py`, `tests/test_generated.py` |

### Phase 3: Docs and acceptance (depends on Phase 2)

| # | Task | Files |
|---|---|---|
| 7 | README section. Acceptance: `uv run pytest -W error` green (916 + new), `ruff` clean if the package config runs it, and `git status` clean apart from the intended files. Build notes go into this plan. L1 is deferred to #9 (PD11) unless the owner asks for it. | `README.md` |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| — | none | Every loop task edits `readiness.py` and `test_readiness.py`, so they run one after another |

| Sequential | Depends on | Why |
|---|---|---|
| 1 | 0 | Worktree |
| 2 | 1 | The fakes build `RunConfig` with the new key |
| 3 | 2 | Uses the outcomes and fakes |
| 4 | 3 | Extends the loop's check order |
| 5 | 4 | Cap and stall sit after the failure checks |
| 6 | 5 | Guards every write site, which exist only now |
| 7 | 6 | Acceptance over everything |

## Testing plan (spec IDs → tasks)

| Spec IDs | Task | Layer |
|---|---|---|
| C1 | 1 | Config |
| F1, F2, F8 (format level) | 2 | Pure reason builders |
| H1–H4, G1, G3, G4, G5 | 3 | Loop with real Store + fakes |
| F1–F7, T1, T3 | 4 | Loop |
| R1–R7, T2, T4 | 5 | Loop |
| G2, G6 | 6 | Loop, containment |
| L1 | #9 acceptance (PD11) | Live, owner-run |

Spec edge cases → tests:

| Edge case | Test |
|---|---|
| 1 dies after XADD | R7 |
| 2 dies between publishes | R7 |
| 3 retryable `FAILED` | R1, R2, R3 |
| 4 failure without status event | R1 (`IndexStatus` only) |
| 5 late failure | R6 |
| 6 non-retryable | F1, F2 |
| 7 dead consumer | F3 |
| 8 unreachable at trigger | F4 |
| 9 server restart | F5 |
| 10 all `INDEXED` | H2 |
| 11 fingerprint changed | G1 |
| 12 stale writer | G2 |
| 13 progress dip | T4 |
| 14 timeout passed on resume | T3 |
| 15 MinIO/Redis down | F7 |

There is no data-layer work: no migration, and the store methods are already covered by #1. There are no API or UI tests: no HTTP in this feature.

## Gate 2

**Architecture**
- [x] Matches existing patterns: an injected client, driver and clock as in #2 and #3, fakes in a plain test module, and the config loaded through `_RUN_INTS`.
- [x] Layering: the loop calls the store, the client and the driver; nothing calls it except #7. No transition inside #4 (D4).
- [x] Files sit in `src/analytics/` and `tests/`, as their neighbours do.

**Task breakdown**
- [x] Every file to change is listed. Every new file is listed with its location.
- [x] Tasks are small. Task 1 touches 4 files, a deviation that is stated with its reason.
- [x] Dependencies and sequencing are marked; there is no parallel work, and the reason is stated.

**Testing**
- [x] Data layer: none needed (no schema change; the store has #1 tests).
- [x] Business logic: H, R, F, T, G.
- [x] API/integration: none in scope. Live L1 is deferred to #9 (PD11).
- [x] UI: not applicable.
- [x] Every spec edge case maps to a test (table above).

Gate 2: **passed** (2026-12-24).

## Build notes (2026-12-24)

- Branch `feature/eval-readiness`, worktree `.worktrees/eval-readiness`. Commits `9225b15` (config), `e77ac55` (loop and tests), `cce698e` (README), `a95c9e4` (review round 1), `47cfc12` (review round 2 comments). Not merged; waiting for the owner's go.
- 959 tests green under `-W error` (916 baseline + 43). Ruff is clean on the changed files. The 10 pre-existing ruff errors are in files this feature does not touch. The package does not enforce `ruff format`.
- `.planning` is tracked in git, so the worktree has its own copy and needs no symlink. Planning edits stay in the main checkout.
- **Deviation from spec A4, amended in the spec:** the initial send also restarts the stall window (`last_wave_at`). Without it, a run whose first send comes late (analytics down after the promote) would resend every document one poll later. Test T1 pins this.
- **Plan deviation, no spec change:** `INDEXED`, `FAILED` and `NOT_INDEXED` are exported from `recipe_client` (review item 7) instead of being redeclared in `readiness.py`.
- Review: round 1 NEEDS CHANGES (1 MEDIUM, 10 LOW). The MEDIUM was that T2 was vacuous, because a stop-time assertion cannot show when the resend happened. Fixed with `FakeDriver.sent_at`. Round 2 PASS, with one LOW comment regression from the rename, also fixed.
- **Gotcha:** a test that stops the loop after a fixed number of polls must assert the clock time of the action (`sent_at`), not the stop time.
- **Notes for later features:**
  - Item 9 (#7, L1): a retryable resend that is lost (consumer dead) leaves the recipe at the old `FAILED` attempt. The stale guard and the stall pass both skip it, so only the readiness timeout ends the run. This is consistent with the spec.
  - Item 10 (#8): `failure_reason` can carry gRPC or urllib3 detail such as an internal `host:port`. It is lab-only and unauthenticated per the PRD; keep it in mind when #8 exposes it.
- L1 is deferred to #9's acceptance run (PD11).
