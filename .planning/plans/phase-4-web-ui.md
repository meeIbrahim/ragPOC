# Plan: Phase 4 web UI (Pucho) and compose demo

**Spec**: .planning/specs/web-ui.md (feature 7), .planning/specs/compose-demo.md (feature 8)
**Design**: .planning/design/screens/web-ui.md (binding), .planning/design/system/tokens.md, components.md
**Epic**: phase-3-query-and-ui (features 7 and 8)
**Created**: 2026-11-18
**Status**: approved (Gate 2 passed 2026-11-19, owner; build not started; amended 2026-11-19 from the `phase-4-web-ui` think session: tasks 0a and 12a added, tasks 3, 5, 8, 9, 11, 13, 16 and 17 extended; amended again 2026-11-19 from the Opus plan review round 1 (3 HIGH, 13 MEDIUM, 10 LOW): tasks 11 and 16 split, H1-H3 and M1-M13 folded in; round 2 (N1 HIGH, N2 MEDIUM, N3-N7 LOW) folded in; round 3 ACCEPT 2026-11-19, its two LOW notes folded in)
**Size**: L (3 to 5 days)

Stack:
- New: `services/web` (Vite + React + TypeScript, Vitest + Testing Library on jsdom, plain CSS Modules).
- Touched: Go center (`go test -race`), the compose e2e (`scripts/e2e.sh`), a small Python test (`uv run pytest`), the Dockerfile and compose.

**Workspace and delivery:**
- One branch, `feature/phase-4-web-ui`, in worktree `.worktrees/phase-4-web-ui` from `main` (`a6e1f68`).
- `.planning` is symlinked into the worktree; never `git add` it.
- One commit per task (or per small group of tasks). The owner chooses PR or local merge at the end.

**Conventions:**
- Tests first for logic: hooks, the API module, parsers and formatters.
- Components: write the test with or right after the component, and see it fail at least once (break the component temporarily).
- Failure messages name the invariant.
- Copy is taken verbatim from the design doc. Every style value comes from `tokens.css`.
- `deploy/*.toml` and `docker-compose.yml` hold credentials. The owner approves each hunk (task 13); show hunks only, with the credential lines redacted.
- Acceptance runs `make test`, which now includes the web suite (web-ui A11).
- Fake timers: `vi.useFakeTimers()` with `await vi.advanceTimersByTimeAsync(...)` around anything that awaits fetch or XHR (never the sync form); `userEvent.setup({ advanceTimers: vi.advanceTimersByTime })`; `document.visibilityState` redefined with `Object.defineProperty` plus a dispatched `visibilitychange`.
- Where design docs differ, screens/web-ui.md 3.2 and 5.x win over its section 7 and over `components.md`.
- No `dangerouslySetInnerHTML`; presigned URLs never logged, toasted or put in error text.
- Compose project name (plan review N1): `COMPOSE_PROJECT_NAME` defaults to the checkout folder name, lowercased (compose's own default: `ragpoc` in the main checkout, `phase-4-web-ui` in the worktree), set explicitly and printed by the Makefile and scripts. Named volumes and the bind-mounted data folders (`./ingestion_docs/data`, `./qdrant_data`, relative to the compose file) therefore always belong to the same checkout. Only one stack runs at a time (ports 8080, 9000, 50051): before starting a stack from the worktree, stop the main checkout's stack (`make down` there); its data stays untouched.
- Frontend rules from `~/.claude/rules/frontend-react/FRONTEND.md` apply where they fit: build check, camelCase domain types, null safety on responses, the server's error text. The Next.js- and axios-specific parts don't apply: we use Vite and plain `fetch`.

---

## Architecture

### `services/web` layout

```
services/web/
  package.json, package-lock.json, tsconfig.json, vite.config.ts, index.html
  .gitignore, .dockerignore, .npmrc (ignore-scripts, save-exact), .nvmrc
  src/
    main.tsx, App.tsx, App.module.css
    styles/tokens.css, styles/global.css        # every token; reduced-motion override
    limits.ts                                   # MAX_SELECTED, MAX_QUERY_CHARS, MAX_FILE_BYTES, ALLOWED_EXTENSIONS (A6)
    api/types.ts                                # wire (snake_case) and domain (camelCase) types, from… mappers
    api/http.ts                                 # createUpload, confirmUpload, listDocuments (fetch)
    api/upload.ts                               # putFile (XHR progress)
    api/sse.ts                                  # SSE line parser (pure)
    api/ask.ts                                  # askStream (fetch + ReadableStream + AbortSignal)
    lib/reasons.ts, lib/time.ts, lib/citations.ts, lib/suggestions.ts
    hooks/useDocuments.ts, hooks/useUploads.ts, hooks/useAsk.ts, hooks/useNow.ts
    components/ui/   Button, StatusBadge, Spinner, Skeleton, Toast (+ provider), InlineError, icons.tsx, LiveRegion
    components/documents/  DocumentsPanel, UploadDropzone, DocumentList, DocumentRow
    components/ask/        AskPanel, ScopeLine, QuestionForm, AnswerArea, SourceList, SourceCard, AnswerText
    test/            setup.ts, fakeFetch.ts, fakeXhr.ts, sseStream.ts, fixtures.ts
```

### Data flow

| Piece | Owns | Talks to |
|---|---|---|
| `useDocuments` | Server entries, poll state (`ok`, `reconnecting`, `stale`), `truncated` | `listDocuments`; polls every 2 s while `active` is true; pauses while the tab is hidden |
| `useUploads` | Local rows (queued, uploading with progress, processing, failed-before-confirm), the queue | `createUpload`, `putFile`, `confirmUpload`; matches local ids against entries' `upload_ids` and reports merges |
| `App` | Selection (`Set` of entry ids), toasts, the live region | Combines both lists into rows. `active` = any local row or `PROCESSING` entry |
| `useAsk` | The ask state machine: `idle`, `sending`, `sources`, `streaming`, `done`, `stopped`, `error{kind}`, `nothingRelevant` | `askStream` with an `AbortController`; Retry resends the same question and scope |

### Files to change outside `services/web`

| File | Change | Task |
|---|---|---|
| `services/center/internal/config/config.go` (+ test) | Drop `checkStaticDir` from `Validate` (compose-demo D5) | 1 |
| `services/center/internal/webui/handler.go` (+ test) | `CheckDir(dir) error` with feature 5's rules and messages | 1 |
| `services/center/cmd/api/main.go` | Call `webui.CheckDir` right after `config.Load`, before `sqlite.Open` and any worker; fail startup on error | 1 |
| `docker-compose.yml` | CORS `:8080,:5173` (owner approval) | 0a |
| `services/center/Dockerfile` | `ui-build` stage on named context `web`; runtime copies `dist` to `/srv/web`; all three base images digest-pinned | 13 |
| `docker-compose.yml` | `additional_contexts.web: ./services/web` on `center` **and** `center-migrate` (one anchor) (owner approval) | 13 |
| `deploy/config.compose.toml`, `deploy/config.e2e.toml` | `static_dir="/srv/web"` (owner approval) | 13 |
| `config.toml`, all `deploy/*.toml` | `[rag].system_prompt` plain-text line (compose-demo A9, owner approval) | 13 |
| `services/center/internal/config/config_test.go` | Deploy-config expectations per file | 13 |
| `services/center/e2e/ui_test.go`, `e2e_test.go`, `scripts/e2e.sh` | `ui_served` subtest | 14 |
| `demo/make_pdf.py`, `demo/pucho-demo.pdf`, `services/rag-service/tests/test_demo_pdf.py` | Synthetic PDF and the pypdf check | 15 |
| `scripts/demo.sh`, `scripts/demo-reset.sh`, `Makefile`, `README.md` | `make demo` with pre-flight; `make demo-reset`; explicit compose project name; `make test` runs the web suite | 16a-16c |
| `docs/demo.md` | Presenter runbook and results | 17 |

---

## Tasks

### Phase 0: workspace

| # | Task | Files |
|---|---|---|
| 0 | Worktree `.worktrees/phase-4-web-ui` on new branch `feature/phase-4-web-ui` from `main` `a6e1f68`; symlink `.planning`; `make test` baseline green. Build-time stacks run from the worktree under its own project `phase-4-web-ui` (fresh volumes and data folders); stop the main checkout's stack first. No commit. | none |
| 0a | CORS spike (compose-demo D2, think session). A throwaway `docker run --rm` of the pinned MinIO image (`RELEASE.2025-09-07T16-13-09Z`) on a spare port, default throwaway credentials, `MINIO_API_CORS_ALLOW_ORIGIN=http://localhost:8080,http://localhost:5173`. `curl -X OPTIONS` with `Origin: http://localhost:5173`, `Access-Control-Request-Method: PUT` and `Access-Control-Request-Headers: content-type` (what a browser sends for an XHR PUT of a `File`) must allow `content-type` and return that origin in `Access-Control-Allow-Origin`; the same for `:8080`; an unlisted origin must not. Remove the container. **Pass:** show the owner the compose CORS hunk, apply it once approved, commit. **Fail:** stop and ask the owner (MinIO version change or a dev-only override file). Record the result in Build notes. | `docker-compose.yml` |

### Phase 1: backend prep (compose-demo D5)

| # | Task | Files |
|---|---|---|
| 1 | Move the folder check. Tests first: `webui.CheckDir` cases (empty ok, missing, a file, no `index.html`, `index.html` a directory, valid), with the messages unchanged; `config.Load` now accepts `static_dir="/no/such/dir"` (the test asserts the old rejection is gone, so `Validate` holds string rules only). Extract `loadConfig(path) (*config.Config, error)` in `cmd/api` (`config.Load` then `webui.CheckDir`); `run()` calls it first, so by call order a bad image never opens the database, claims rows or starts workers. A `main_test` case: a bad dir makes `loadConfig` return the `go.ui.static_dir` error. | `internal/config/config.go`, `config_test.go`, `internal/webui/handler.go`, `handler_test.go`, `cmd/api/main.go` |

### Phase 2: web foundation (feature 7)

| # | Task | Files |
|---|---|---|
| 2 | Scaffold `services/web`. `.npmrc` (`ignore-scripts=true`, `save-exact=true`) and `.nvmrc` first, so no install runs lifecycle scripts. Exact pins (A1 as amended, including `@types/react`, `@types/react-dom`, `@types/node`, `@testing-library/dom`) and a committed lockfile; record each direct dependency's publish date (none under 7 days old) and the `npm audit` result. Prove the macOS lockfile installs on Linux musl: a throwaway build from a scratch Dockerfile on stdin (`docker build -f - services/web` with `FROM node:24-alpine`, `npm ci --ignore-scripts`, `npm run build`; nothing committed) passes; if optional musl binaries are missing, fix the lockfile now. Scripts `dev`, `build`, `test`, `preview`. Strict TS. Vite: the dev proxy for `/upload`, `/documents` and `/ask` to `http://localhost:8080`; Vitest on jsdom with `test/setup.ts` (jest-dom); `index.html` (Pucho, `lang`, dark `color-scheme`, inline SVG favicon). A smoke test renders `App` with "Pucho". `npm test` and `npm run build` pass. | scaffold files |
| 3 | `tokens.css` (every token in `tokens.md`, one custom property each, including the layout widths `--size-docs-panel: 360px`, `--size-answer-max: 760px`, `--size-app-min: 1280px` added to `tokens.md` by review N2) and `global.css` (fonts through `@fontsource`, base, `focus-visible`, the reduced-motion override). `limits.ts` (with `MAX_FILE_BYTES`). Tests: no hex color literal and no px value other than `1px` in `src/**/*.css` outside `tokens.css`; no `dangerouslySetInnerHTML` in `src/`; the JS toast timeout matches `--toast-timeout` in `tokens.css`; `POLL_INTERVAL_MS = 2000` lives in `limits.ts` citing design 3.5 (not a token); limits drift against `../../deploy/config.compose.toml` (a line-level read of `max_document_ids`, `max_query_chars`, `max_file_bytes` and `allowed_extensions`). | `styles/*`, `limits.ts`, tests |
| 4 | API module. Tests first.<br>**`sse.ts`**: one event; several events in one chunk; a split at every byte offset of a two-event fixture; multi-line `data:`; CRLF; an unknown event is ignored; a trailing partial event is reported as incomplete.<br>**`types.ts`**: the mappers; an absent `failure_reason` becomes `undefined`.<br>**`http.ts`**: 201 and 202 paths; a 400 keeps the plain-text body with the trailing newline trimmed; confirm's 404, 409 and 410 become a typed "not confirmable" error; a 5xx becomes a typed error; a network error is distinct.<br>**`ask.ts`** with a fake `ReadableStream`:<br>- `sources`, deltas and `done` are yielded in order;<br>- `error` events carry their code and message;<br>- a 400 before the stream keeps its text;<br>- a 5xx before the stream is an error;<br>- an end with no `done` and no `error` is "connection lost";<br>- `abort` gives "stopped", not an error.<br>**`upload.ts`** with a fake XHR: progress, 200, non-200, network error, abort. | `api/*`, `test/fakeFetch.ts`, `test/fakeXhr.ts`, `test/sseStream.ts`, tests |
| 5 | Pure helpers. Tests first.<br>**`reasons.ts`**: every code in design 3.4 with the amended `UNSUPPORTED_TYPE` and `EMPTY_TEXT` copy; unknown or missing gives "Indexing failed."<br>**`time.ts`**: elapsed ("40 s", "3 min"), clamped at 0 when negative ("0 s"); relative ("2 min ago"); the slow threshold (5 min); absolute through `Intl`. Also `formatMB` for the size error (1 MB = 1,048,576 bytes, rounded up: `MAX_FILE_BYTES + 1` gives "11 MB").<br>**`citations.ts`**: split the answer text into text and `[n]` segments; `n` above the source count stays text; `[12]` and `[1][2]` are handled. It always takes the whole accumulated text: a test feeds `"see [1"` then `"2] and [3]"` and expects the same segments as the joined string.<br>**`suggestions.ts`**: chips from the newest indexed filenames (extension dropped, `-` and `_` become spaces); the compare chip only with 2 or more. | `lib/*`, tests |

### Phase 3: documents panel

| # | Task | Files |
|---|---|---|
| 6 | UI kit: `icons.tsx`; `Button` (primary, secondary, ghost, busy); `StatusBadge` (icon plus text, never color alone); `Spinner`; `Skeleton`; `Toast` (provider, `role` status or alert, auto-hide after `toast-timeout` except errors); `InlineError` (`id` for `aria-describedby`); `LiveRegion` (one polite region with an `announce()` hook). Tests: roles, labels, toast timing with fake timers. | `components/ui/*`, tests |
| 7 | `useDocuments` and `useNow`. Tests first (fake timers, fake fetch):<br>- the initial load;<br>- a poll every 2 s only while `active`, stopping when not;<br>- one failure gives `reconnecting`, three in a row give `stale`, and a success clears it;<br>- `refresh()` fetches at once;<br>- a hidden tab pauses polling, and showing it fetches at once;<br>- a failure keeps the previous entries. | `hooks/useDocuments.ts`, `hooks/useNow.ts`, tests |
| 8 | `useUploads`. Tests first (fake XHR, fetch and timers):<br>- one upload at a time in pick order: the second is queued, showing "Waiting for 1 upload" (and "Waiting for 2 uploads" for the third);<br>- progress updates;<br>- after confirm the row is processing and `onConfirmed` triggers a refresh;<br>- a matching entry removes the local row and reports `merged` when the entry `id` differs from the upload id;<br>- **delayed merge (design 3.3 as amended)**: poll 1 lists the upload as its own `PROCESSING` entry (`id` = upload id), poll 2 lists it in an older `INDEXED` entry: `merged` fires on poll 2 with the INDEXED toast; the same with an older `FAILED` entry gives the FAILED toast; an own entry that reaches `INDEXED` stops the watch with no merge;<br>- a poll while the PUT is in flight keeps the local row (spec edge case 6); a hidden tab does not pause the PUT (edge case 8);<br>- 15 polls with no match gives `notListed`;<br>- a PUT, create or confirm failure gives `failed` with Retry (same `File`) and Dismiss;<br>- a client extension check rejects before any request, case-insensitively;<br>- a file over `MAX_FILE_BYTES` is rejected before any request with `"big.pdf" is 40 MB. The limit is 10 MB.`; exactly `MAX_FILE_BYTES` is accepted;<br>- a server 400 on create creates no row: an unsupported-extension 400 shows the client copy, any other 400 the trimmed server text;<br>- confirm 404, 409 or 410 gives `failed` with Retry and Dismiss. | `hooks/useUploads.ts`, tests |
| 9 | Documents panel: `UploadDropzone` (button plus drop target, drag-over, inline error), `DocumentList` (listbox with roving focus through `aria-activedescendant`, Up/Down/Home/End/Space), `DocumentRow` (every row state in design 3.2 with exact copy, reason text with the code in `title`, middle truncation, `dir="auto"` on the filename, relative time), empty, truncated, poll-error lines with "Retry now", initial skeleton, and the merge flash. Tests for each state, the keyboard, and the cap refusal (`MAX_SELECTED + 1` shows the message in the ask panel's scope area via an `onCapExceeded` callback). | `components/documents/*`, tests |

### Phase 4: ask panel and page

| # | Task | Files |
|---|---|---|
| 10 | `useAsk`. Tests first (a fake `askStream`):<br>- the transitions `sending`, `sources`, `streaming`, then `done` with source count and elapsed time;<br>- `sources: []` gives `nothingRelevant`;<br>- `stop()` aborts and gives `stopped` with the question kept, including Stop before `sources` (no sources shown; spec edge case 3);<br>- the length check counts code points (an emoji is 1) and treats whitespace-only as empty;<br>- an `UNAVAILABLE` event gives the unavailable kind;<br>- other codes and 5xx give the other kind, with the message;<br>- a 400 gives `invalid` with the server text and the target: selection when the text contains `upload_id` (pinned against `at most %d upload_ids may be selected` and `unknown upload_id: %q` from `ask/service.go`), otherwise question;<br>- an early stream end gives `connectionLost`;<br>- `retry()` resends the same question and scope;<br>- unmount aborts, with no state update after unmount. | `hooks/useAsk.ts`, tests |
| 11a | Ask form: `ScopeLine` with Clear and the cap or selection error; `QuestionForm`: Enter and Shift+Enter; the counter past 1800 code points, error and disabled Ask past 2000; one Ask/Stop button element; readonly while streaming; Escape stops from anywhere in the panel. Tests per state and keyboard. | `components/ask/ScopeLine*`, `QuestionForm*`, tests |
| 11b | `AnswerArea`: every state in design 5.2 with exact copy, including suggestion chips, the Done meta and Copy answer, the "Jump to latest" follow-scroll, and the focus rules after Done, Stop and errors. Removing the previous answer never waits on `transitionend`. Tests per state and focus. | `components/ask/AnswerArea*`, tests |
| 11c | `SourceList`, `SourceCard`, `AnswerText`: compact rows; the rank-1 outline; expand on click and Enter; highlight on pill hover and focus; pills are buttons labelled "Source n: file"; `white-space: pre-wrap`; markdown shown literally (`**bold**` stays text); `<img src=x onerror=…>` in an answer or snippet renders as literal text; citations computed from the accumulated text on each delta; filenames in cards and toasts carry `dir="auto"`. Tests. | `components/ask/Source*`, `AnswerText*`, tests |
| 12 | `App`: header (Pucho, subtitle, data note), two-panel layout (`--size-app-min`, `--size-docs-panel`, `--size-answer-max`, panels scroll on their own), page states (initial skeleton and disabled form with "Loading documents…"; initial failure with "Try again" in both panels), wiring of selection, toasts and live-region announcements (design 7 strings), and the motion classes. Page tests: first visit; the normal flow (upload, then indexed, then select, then ask, then done) with all fakes; status announcements. `npm run build` passes. | `App.tsx`, `App.module.css`, `main.tsx`, tests |
| 12a | **Early browser check by the owner** (think session). `GROQ_API_KEY="$GROQ" make stack` from the worktree (project `phase-4-web-ui`, fresh data; the main checkout's stack stopped first; current images, no UI baked in yet) plus `npm run dev` on `:5173` (task 0a's CORS makes the PUT work). The owner uploads `kubernetes-pods.md`, watches it reach Indexed, uploads a renamed copy (the merge toast appears after hashing), selects it, asks one fixed eval question, and tries Stop once; I watch the center and rag-server logs and confirm Stop through the `:5173` proxy cancels the gRPC call. Also note which filename the sources carry for the merged document (input for task 16a). Findings are fixed (with tests) before task 13. Record the result in Build notes. | fixes only |

### Phase 5: packaging and demo (feature 8)

| # | Task | Files |
|---|---|---|
| 13 | Image and config:<br>- Dockerfile `ui-build` stage: `node:24-alpine` pinned by digest; `npm ci --ignore-scripts`; `npm run build`; named context `web`.<br>- The runtime copies `dist` to `/srv/web`, owned by root and readable.<br>- The header documents `--build-context web=../web`.<br>- `services/web/.dockerignore`.<br>- Compose: a top-level extension field `x-center-build: &center-build` (context, target `runtime`, `additional_contexts.web`) defined before `center-migrate`; both `center-migrate` and `center` use `build: *center-build` (CORS already done in task 0a). The e2e and faults override files don't touch `build:`.<br>- Digest-pin all three base images (`node:24-alpine`, `golang:1.26`, `alpine:3.20`) as `tag@sha256:…`.<br>- `static_dir="/srv/web"` in `deploy/config.compose.toml` and `deploy/config.e2e.toml`.<br>- `[rag].system_prompt` plain-text line in `config.toml` and every `deploy/*.toml` (compose-demo A9), identical wording in all five.<br>- `TestDeployConfigsLoad` expects `/srv/web` for compose and e2e, `""` for the faults configs.<br>The **owner approves** the compose and toml hunks first (prompt hunks shown on their own; credential lines never shown). Verify with `docker compose --profile app build` (every service, including `center-migrate`) and with `docker run` of the runtime image listing `/srv/web/index.html`. | `services/center/Dockerfile`, `docker-compose.yml`, two toml files, `config_test.go`, `services/web/.dockerignore` |
| 14 | e2e `ui_served`: `GET /` is 200, `text/html`, `Cache-Control: no-cache`, contains `<title>Pucho</title>`; the first `/assets/*.js` it references is 200. Register it in `TestPhase0` and `scripts/e2e.sh` (`"indexed ui_served"`). | `e2e/ui_test.go`, `e2e/e2e_test.go`, `scripts/e2e.sh` |
| 15 | `demo/make_pdf.py`: stdlib only. It builds a 1 to 2 page PDF (Helvetica, wrapped lines) from a fixed public-domain excerpt of `jekyll-and-hyde.txt`. It is deterministic: uncompressed content streams and no timestamps, so a rebuild gives the same bytes. Commit `demo/pucho-demo.pdf`. A pytest in `services/rag-service/tests/test_demo_pdf.py` checks that pypdf (the ingest parser) extracts a known sentence, and that the script, writing to `tmp_path`, reproduces the committed bytes (it never overwrites the committed file). | `demo/*`, test |
| 16a | `scripts/demo.sh` and `make demo` (compose-demo A5, A7): a pre-flight (center on `:8080`; host Ollama at `localhost:11434/api/tags` listing the embedding model; rag-server up, which also catches a missing `GROQ_API_KEY`), then steps 1 to 6 with PASS/FAIL, unique filenames per run, fixed questions from `evals/questions.jsonl`, one fixed PDF question (it must rank the PDF first with `jekyll-and-hyde.txt` also indexed), and the off-topic question from `evals/negatives.jsonl`. Source checks compare against the entry's `filename` from `GET /documents` (merges keep the stored name). A bad key stops at step 4 with a clear message. `bash -n`. | `scripts/demo.sh`, `Makefile` |
| 16b | `scripts/demo-reset.sh` and `make demo-reset` (A8): uses the checkout's compose project, prints the project name, the volumes and the absolute folder paths it deletes, refuses to run if those folders are not inside the checkout that holds `docker-compose.yml`, requires typing `reset`; then `docker compose -p "$COMPOSE_PROJECT_NAME" --profile app down -v` and `find <dir> -mindepth 1 -delete` on `./ingestion_docs/data` and `./qdrant_data`, after resolving each path, refusing symlinks and checking it is under the repo root. Checks: a wrong answer deletes nothing; `bash -n`. The real reset runs only in task 17, with the owner's go-ahead at that moment. | `scripts/demo-reset.sh`, `Makefile` |
| 16c | `Makefile`: `COMPOSE_PROJECT_NAME ?=` the checkout folder name normalized the way compose does (`basename "$(CURDIR)" | tr 'A-Z' 'a-z' | tr -cd 'a-z0-9_-' | sed 's/^[^a-z0-9]*//'`), exported to every compose target (`up`, `down`, `stack`, `demo`, `demo-reset`), so `make down` always matches the stack `make stack` started; `make test` runs the web suite, with `npm ci --ignore-scripts` only when `node_modules/.package-lock.json` is missing or older than `package-lock.json`, then `npm test && npm run build`. README: one line each for `make stack`, `make demo`, `make demo-reset` and `npm run dev`. | `Makefile`, `README.md` |
| 17 | `docs/demo.md` runbook: a pre-flight section (`make demo` about 10 minutes before the call; `make demo-reset` first if old FAILED rows would show), the fixed demo questions to type, setup (`GROQ_API_KEY="$GROQ" make stack` with Ollama up), the data-rule notice (public or synthetic documents only), the browser walk-through (the 6 demo steps plus Stop, nothing relevant, and Groq unreachable with a bad key and "Try again"), a preflight from `http://localhost:5173`, and teardown. Run it live:<br>- `make demo-reset` (owner go-ahead), then `make demo` all PASS on the fresh stack, and again on the same stack (A7);<br>- `make demo` with Ollama stopped fails at the pre-flight;<br>- the preflight from `:5173` is allowed;<br>- the **browser walk-through is done by the owner** (I can't drive a browser in this setup), with me checking the logs and API state alongside.<br>Record the results. | `docs/demo.md` |

### Phase 6: proof and delivery

| # | Task | Files |
|---|---|---|
| 18 | `make test` (Go, pytest, web), `make e2e` (13/13), `make e2e-faults` (5/5). Fix anything found. Record in Build notes. | none, or fixes |
| 19 | Review rounds (Opus `phase-reviewer`, with the frontend rules and the design doc) until PASS; one fix commit per round. | fixes |
| 20 | Update the epic table (features 7 and 8 status; 1 to 6 already done). Ask the owner about PRD notes for Phase 4 (Pucho name, `make demo`). Then the owner chooses push, PR or local merge. | `.planning/epics/...` (not committed), `docs/rag-poc-prd.md` if approved |

### Order

The tasks run in order (11a-11c and 16a-16c in letter order). Task 0a goes first: it is the riskiest unknown and is cheap. Phase 1 is independent and goes next because it touches Go only. Task 12a gates packaging: no task 13 until the owner's early browser check is clean. Feature 7 (phases 2 to 4) comes before packaging (phase 5). Task 13 needs a built SPA, task 14 needs task 13, and task 17 needs everything.

---

## Testing plan (traced to spec)

| Layer | Tests | Spec |
|---|---|---|
| Go | `CheckDir` cases; `Validate` no longer stats; a bad dir fails before the DB opens; deploy-config expectations | compose-demo D5, Must Have 2 |
| Web unit | SSE parser, mappers, HTTP (trimmed 400s, confirm 404/409/410) and XHR clients, reasons, time (with the 0 clamp), citations (split across deltas), size message (rounded up), code-point length, suggestions, limits and timing-constant drift, hex/px and `dangerouslySetInnerHTML` lint | web-ui Must Have 2-3, A6, A7, T1-T6, Testing Criteria unit |
| Web hooks | `useDocuments`, `useUploads` (incl. delayed merge), `useAsk` state machines | web-ui edge cases 1-15, design 3.3 as amended |
| Web components | Every design state, keyboard, focus, live region, toasts | web-ui Must Have 4-6, Testing Criteria component |
| Python | The demo PDF parses with pypdf and is reproducible | compose-demo D3, A4 |
| e2e | `ui_served` | compose-demo D4 |
| Manual | Task 0a CORS spike; task 12a early browser check; `make demo-reset`, then `make demo` twice; the pre-flight with Ollama stopped; the browser walk-through | compose-demo A5-A8, D2; web-ui Manual |
| Regression | `make test`, `make e2e`, `make e2e-faults` | both specs |

## Risks

- **The browser walk-through needs the owner.** I can't drive a real browser here (no Playwright, by choice). The component tests cover behaviour; the owner does task 17's walk-through live while I watch the logs.
- **MinIO comma-separated CORS origins.** Settled first by task 0a. If the pinned release rejects a list, stop and ask the owner: a MinIO version change or a dev-only override file.
- **The model ignores the plain-text rule.** Style risk only: `pre-wrap` keeps it readable. Watch for it in task 12a and the runbook.
- **`make demo-reset` is destructive.** Typed `reset` confirmation, the checkout's own compose project and folders, resolved non-symlink paths under the repo root, and the real run only with the owner's go-ahead.
- **Lockfile portability.** A macOS lockfile can miss musl optional binaries; proven in task 2 with a throwaway `ui-build` stage build, not discovered at task 13.
- **npm lifecycle scripts on the laptop.** `.npmrc` `ignore-scripts=true` covers host installs as well as Docker.
- **jsdom gaps.** `ReadableStream`, `TextDecoder` and `scrollIntoView` may be missing or partial in jsdom: polyfill in `test/setup.ts` (Node 24 has web streams), and stub `scrollIntoView`.
- **Build context in e2e.** `scripts/e2e.sh` builds the center image through compose, so `additional_contexts` applies. A plain `docker build` needs `--build-context` (documented).
- **Bundle and npm supply chain.** Exact pins, a lockfile, `--ignore-scripts`. Run `npm audit` once at task 2 and record the result.
- **Hand-written PDF.** If pypdf can't extract it, use the standard 14-font Helvetica with WinAnsi encoding and simple `Tj` lines; the test catches a failure.

## Build notes

Build started 2026-11-19 in `.worktrees/phase-4-web-ui` (branch `feature/phase-4-web-ui` from `a6e1f68`).

- Task 0: baseline `make test` exit 0.
- Task 0a: CORS spike PASS on the pinned MinIO: `:5173` and `:8080` each get their own `Access-Control-Allow-Origin` with `content-type` allowed; an unlisted origin gets no CORS headers. Hunk approved by the owner, committed `916d76b`.
- Task 2 pins (newest releases at least 7 days old on 2026-11-19): react/react-dom 19.3.1 (2026-10-14), fontsource ibm-plex-sans/mono 5.3.0 (2026-07-19), vite 8.3.8 (2026-11-11), @vitejs/plugin-react 6.3.0 (2026-11-09), typescript 7.0.2 (2026-07-08), @types/react(-dom) 19.3.0 (2026-09-09), @types/node 24.19.2 (2026-10-09), vitest 5.1.0 (2026-11-02; 5.1.1 too new), jsdom 31.0.0 (2026-11-05), @testing-library/react 16.3.3, dom 10.4.2, user-event 14.6.10 (2026-11-12; 14.6.13 too new), jest-dom 7.0.1 (8.0.0 too new). `npm audit`: 0 vulnerabilities. Throwaway `node:24-alpine` build from the macOS lockfile: `npm ci --ignore-scripts`, build and tests pass.
- Deviations: 11c built before 11b (11b renders 11c); a new answer fades in instead of the old one fading out (no wait on animation events); the CSS lint allows `-1px` (visually-hidden helper); test setup adds a `jest` global shim (Testing Library's async wrapper otherwise hangs under Vitest fake timers); `useDocuments` also polls while any entry is PROCESSING (App can't pass that in without a hook cycle).
- Lesson: `toHaveTextContent` is a substring match; a mutation ("1 uploads") survived it. Row copy assertions now use exact accessible names.
- Task 12a (2026-11-19): owner walk-through on `:5173` against `make stack` (project `phase-4-web-ui`): no crashes or errors. Center: 8 asks, 7 `done`, 1 `client_gone` (Stop); rag-server logged `answer stream ended early: the client went away` at the same moment, so Stop through the Vite proxy cancels the gRPC call. The duplicate merged: one entry `kubernetes-pods.md` with 3 upload ids; the merged entry keeps the first upload's filename (input for 16a: sources and list show the stored name). All asks in the walk-through had `selected: 0`.
- Tasks 13-17 (2026-11-19): task 13 hunks owner-approved; UI files 755 dirs / 644 files, root-owned (`--chmod` gave files the execute bit, so modes are set in the ui-build stage). `make e2e` 13/13 with `ui_served`. The demo PDF opens with a demo-written intro so one question ranks only the PDF first (0.624 vs the book's best chunk 0.444 with `jekyll-and-hyde.txt` indexed). `make demo` PASS twice on a fresh stack; with Ollama stopped (owner-approved `pkill`, restarted with `open -a Ollama`) it fails at the pre-flight before any upload. `make demo-reset` aborts on `no`, empty and `RESET`; `reset` empties volumes and folders. Owner walk-through: steps 1, 3, 8 pass; step 2 flash too faint, fixed in `ce2a33b` (held fill and outline, 5x duration-base); the file picker hides `.png` by design, drag-and-drop shows the error (runbook fixed). Bad key: Groq 401, card "The answer service is unavailable." Gotcha: a bare `docker compose up` without GROQ_API_KEY recreates rag-server keyless.
- Task 18 (2026-11-19): `make test` green (Go, 741 pytest, 233 web), `make e2e` 13/13, `make e2e-faults` 5/5.
- Task 19 (2026-11-19): Opus phase-reviewer round 1 PASS (0 HIGH, 2 MEDIUM, 10 LOW). Fixed in one commit: null-safe mappers (score 0, created_at fallback, missing upload_url fails the upload), exact-match announcement tests plus negative error-card assertions (the "1 sources" mutant now dies), putFile settles on an already-aborted signal and removes its listener, a malformed known SSE event ends as connectionLost, the response body is always cancelled, a throwing stream ends as connectionLost, a watched upload whose entry leaves the list stops being watched, filename cut on code points, block-bodied Retry/Dismiss handlers, `demo.sh` fails loudly on an ask timeout. Kept: buttons inside `role="option"` (accepted compromise), `SseParser.end()`, the uploadsActive mirror state. `make test` (240 web tests) and `make demo` green after the fixes.
