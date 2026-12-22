# Spec: web-ui

**Created**: 2026-11-18
**Status**: draft (Gate 1 passed 2026-11-18; amended 2026-11-19 from the `phase-4-web-ui` think session, see "Think session amendments")
**Author**: Muhammad Ibrahim
**Epic**: phase-3-query-and-ui (feature 7), PRD Phase 4
**Size**: M (re-sized 2026-11-19: L together with feature 8)
**Design**: `.planning/design/screens/web-ui.md` (approved, binding), `.planning/design/system/tokens.md`, `.planning/design/system/components.md`

---

## Problem

The backend now has every API a browser needs (`POST /upload` with a browser-usable presigned URL, `GET /documents`, `GET /upload/{id}`, `POST /ask` over SSE, static serving from `[go.ui].static_dir`), but there is no UI. Demos still need `curl` and `grpcurl`. The team and clients need one screen where they upload a file, watch it index, pick documents and read a streamed answer with its sources.

## Goal

A Vite + React + TypeScript single-page app, built to static files, that implements the approved screen design (`web-ui.md` sections 1 to 7) against the existing HTTP API. `npm test` and `npm run build` pass. Served by Go from `static_dir`, it does the epic's browser flow end to end. Feature 8 packages it into compose.

## User Stories

- As a demo presenter, I drop a PDF, see it upload with progress, then process, then become `INDEXED`, without refreshing.
- As a demo presenter, I select two documents, ask a question, see the sources first, then read the answer as it streams, with `[n]` pills linked to the sources.
- As a demo presenter, when Groq is down I see a clear "unavailable" card with "Try again", not a broken page.

---

## Decisions (spec session 2026-11-18)

| # | Decision | Choice |
|---|---|---|
| D1 | Source location and image build | `services/web` with its own `package.json`. Feature 8 adds a node build stage to the center image through a compose `additional_contexts` entry. |
| D2 | Styling | Plain CSS: one `tokens.css` declaring every token as a CSS custom property, CSS Modules per component. No Tailwind and no CSS-in-JS. Reduced motion sets the duration variables to `0ms`. |
| D3 | Tests and demo | Vitest + Testing Library (jsdom) for components and for the upload, poll and SSE logic, with fake `fetch` and XHR. No Playwright. Feature 8 adds the scripted demo and a presenter runbook. |
| D4 | Dev loop | `npm run dev` (Vite on `localhost:5173`) proxies `/upload`, `/documents` and `/ask` to `localhost:8080`. Feature 8 adds `http://localhost:5173` to MinIO's CORS origins, so the presigned PUT works from the dev server. |

Agent defaults (owner may veto):

| # | Default | Reason |
|---|---|---|
| A1 | Dependencies: `react`, `react-dom`, `@fontsource/ibm-plex-sans`, `@fontsource/ibm-plex-mono`. Dev: `vite`, `@vitejs/plugin-react`, `typescript`, `@types/react`, `@types/react-dom`, `@types/node`, `vitest`, `jsdom`, `@testing-library/react`, `@testing-library/dom` (its peer), `@testing-library/user-event`, `@testing-library/jest-dom`. Nothing else: no router, state library, query library, icon library or UI kit. | Few moving parts (epic constraint). One screen, no routes. Fonts are self-hosted (tokens). |
| A2 | Exact versions in `package.json`, a committed `package-lock.json`, and installs with `npm ci`. A committed `services/web/.npmrc` sets `ignore-scripts=true` and `save-exact=true`, so host installs skip lifecycle scripts too; the Docker stage also passes `--ignore-scripts`. No direct dependency on a release under 7 days old (publish dates recorded at scaffold). `.nvmrc` and `engines` name node 24. | Reproducible builds and supply-chain hygiene (the js-security-audit guidelines). |
| A3 | State: React hooks plus a few custom hooks (`useDocuments` for polling, `useUploads` for the queue, `useAsk` for the stream). | No library for three data flows. |
| A4 | API module `src/api/`: typed functions per endpoint. Wire types stay `snake_case` and are mapped to camelCase domain types in one explicit `from…` function per type. No generic deep case converter. | The frontend rules ask for camelCase in TS. Explicit mappers keep three small payloads readable. |
| A5 | Icons are inline SVG components in one `icons.tsx` (check, cross, clock, spinner, info, chevron, error), `aria-hidden`. | The design needs about 7 icons; a library is more than that. |
| A6 | `MAX_SELECTED = 100`, `MAX_QUERY_CHARS = 2000`, `MAX_FILE_BYTES = 10485760` and the allowed extensions live in one `src/limits.ts`, with a comment naming the config keys they mirror (`[rag].max_document_ids`, `[rag].max_query_chars`, `[rag.consumer].max_file_bytes`, `[ingestion].allowed_extensions`). A Vitest test reads `deploy/config.compose.toml` (from the repo checkout) and fails if they drift. | The browser can't read server config. Design 4 already keeps the server's 400 as the authority. |
| A7 | SSE reader: `fetch` + `ReadableStream` + `TextDecoder`, a small parser for `event:` and `data:` lines (blank line ends an event; multi-line `data:` joined with `\n`), with an `AbortController` for Stop, Escape and unmount. | Design 10. `EventSource` can't POST. |
| A8 | Upload: `XMLHttpRequest` for the PUT (progress events); `fetch` for everything else. Uploads run one at a time in pick order (design 3.1). | Design 10. |
| A9 | Timestamps: relative times computed from a `now` that ticks every 15 s; absolute time in `title` with `Intl.DateTimeFormat`. | No date library. Timezone rule: the API sends UTC, the browser formats. |
| A10 | `index.html` sets `<title>Pucho</title>`, `lang="en"` and a dark `color-scheme`. No favicon file in v1 (an inline SVG data URL instead). | Product name chosen 2026-11-18. |
| A11 | `make test` also runs the web suite: `npm ci` only when `node_modules/.package-lock.json` is missing or older than `package-lock.json`, then `npm test` and `npm run build` (as a type check). | The Phase 3 lesson: acceptance runs every suite. Needs node 24 on the host (present). |

### Think session amendments (2026-11-19)

The walkthrough found six gaps. The design doc (3.1, 3.2, 3.4, 5.3) is amended to match.

| # | Gap | Fix |
|---|---|---|
| T1 | A too-large file ends `FAILED` with "file type isn't supported" (Python reports size as `UNSUPPORTED_TYPE`, `ingest/service.py`). | Client size check against `MAX_FILE_BYTES` (A6) with the inline error `"big.pdf" is 40 MB. The limit is 10 MB.`; the `UNSUPPORTED_TYPE` text names type or size. |
| T2 | `EMPTY_TEXT` copy was vague about which file. | "No text found in this file. Scanned PDFs need OCR, which isn't supported." |
| T3 | The model can answer in markdown; raw `**` and `#` look broken. | The answer renders with `white-space: pre-wrap`, markdown shown literally. `[rag].system_prompt` gains a plain-text rule (config change, owner approves the hunks; compose-demo A9). |
| T4 | A citation split across two deltas (`[1` then `2]`) would not become a pill. | Citations are parsed on the whole accumulated answer text, never per delta. |
| T5 | Urdu or Arabic filenames render with broken direction. | `dir="auto"` on every filename element (rows, toasts, source cards). |
| T6 | Browser clock behind the server gives a negative elapsed time. | Elapsed time is clamped at 0 ("0 s"). |

Also from the session: an early browser check by the owner right after the page is wired (plan task 12a), before packaging. Size for features 7 and 8 together: **L** (3 to 5 days).

---

### Plan review amendments (2026-11-19)

- Question length counts Unicode code points (`[...s].length`), matching the server's `utf8.RuneCountInString`; a whitespace-only question counts as empty (trimmed first), matching `ask/service.go`.
- A 400 at `POST /upload` for an unsupported extension shows the client copy; any other 400 shows the server's text trimmed (design 3.1). Confirm's 404, 409 and 410 map to the failed-before-confirm row (design 3.3 step 5).
- Duplicate detection follows design 3.3 as amended: keep watching a confirmed upload while its own pending entry is `PROCESSING`.
- No `dangerouslySetInnerHTML` anywhere (a test greps `src/`); model output, snippets and filenames are always React text. Presigned URLs are never logged or shown (they carry the signature).
- Screen design 3.2 and 5.x win over design 7 and `components.md` where they differ.

---

## Requirements

### Must Have

1. Project `services/web`: Vite + React + TS (strict), `npm run dev` / `build` / `test` / `preview`, the dev proxy per D4, and output in `dist/`.
2. `tokens.css` with every token in `tokens.md` and the reduced-motion override. No raw hex values or pixel sizes outside it (a test greps `src/**/*.css` outside `tokens.css` for hex literals and for `px` values other than `1px` borders). Layout widths come from tokens `--size-docs-panel`, `--size-answer-max` and `--size-app-min` (added to `tokens.md`, review N2). The JS toast timeout has a drift test against `--toast-timeout`; the 2 s poll interval is `POLL_INTERVAL_MS` in `limits.ts` (design 3.5, not a token). Motion never waits on `transitionend` or `animationend` (reduced motion sets durations to 0).
3. API module (A4, A7, A8):
   - `createUpload(filename)`, `putFile(url, file, onProgress)`, `confirmUpload(id)`, `listDocuments()`, `askStream(question, uploadIds, signal)`.
   - `askStream` yields `sources`, `delta`, `done` and `error` events. A non-200 response is mapped to a typed error, with the plain-text body kept for 400s.
4. Every page, documents-panel, selection and ask-panel state in design sections 2 to 5, with the copy as written, including:
   - the failure-reason table (3.4);
   - duplicate merge and its toasts (3.3 step 4);
   - "confirmed but not listed" (3.3 step 4a);
   - failure before confirm with Retry and Dismiss (3.3 step 5);
   - polling with backoff text and pause on a hidden tab (3.5);
   - the selection cap (4);
   - Stop and Escape (5.1);
   - citation pills linked to source cards (5.3);
   - the think session fixes T1 to T6.
5. Motion per design 6, with reduced motion per design 6.
6. Accessibility per design 7: the listbox with roving focus, one polite status region, `role="alert"` for errors, a non-live answer region, focus rules after Done, Stop and errors.
7. Layout: `min-width` 1280px, documents panel 360px, answer column at most 760px, each panel scrolls on its own (design 2).
8. Tests (Testing Criteria).

### Nice to Have

- "Copy answer" (design 5.2 Done): in scope if it stays one button with `navigator.clipboard`; otherwise drop it.

### Out of Scope

- Everything in design section 9 (mobile, light theme, delete/retry/download, chat history, markdown).
- Any backend code change. A gap in the API found during the build is reported to the owner, not patched here. (The T3 `system_prompt` line is a config change, done in feature 8's config task.)
- Markdown rendering, "Copy answer" if it grows past one button, Playwright tests (v2, think session 5B).
- Packaging into the image, compose and the demo (feature 8).

---

## Data Model

None. Reads the HTTP API only (PRD 4.6).

## API Changes

None.

## UI Changes

The whole UI is new. The approved design doc is the source of truth for layout, states, copy, motion and accessibility. This spec adds only the build decisions above.

---

## Edge Cases

Design sections 2 to 5 list every state. Build-specific ones:

1. **SSE chunk boundaries**: an event split across two network reads, or two events in one read, parses the same as one clean read.
2. **Stream ends without `done` or `error`**: the "Connection lost" card (design 5.2).
3. **Stop during "Searching documents…"** (before `sources`): the fetch is aborted; Stopped state with no sources and the question restored.
4. **A new question while a stream runs**: impossible; the button reads Stop and the textarea is readonly.
5. **A duplicate of a document whose first upload is the local one still in "Processing"**: matched by `upload_ids`, the same as any merge.
6. **Poll response while an upload's PUT is in flight**: the local row stays; the server doesn't list the id before confirm (it is `WAITING`, hidden).
7. **Upload of a file the server rejects with 400** (extension passed the client check because the lists drifted): the row is not created and the server text shows under the control (design 3.1).
8. **Tab hidden mid-upload**: the PUT continues (XHR isn't paused); only polling pauses.
9. **A citation `[n]` with n > number of sources**: plain text, not a pill (design 5.3).
10. **Unmount during a stream** (dev hot reload): the stream is aborted; no state update after unmount.
11. **File over 10 MB**: rejected before any request, no row (T1). A file that slips past (limits drifted) ends `FAILED` with the type-or-size text.
12. **Citation split across deltas**: one pill (T4).
13. **Right-to-left filename**: renders in its own direction; the row layout doesn't flip (T5).
14. **Browser clock behind the server**: "0 s", never negative (T6).
15. **Markdown in the answer**: line breaks kept, symbols shown literally (T3).

## Testing Criteria

### Unit (Vitest)
- SSE parser: one event; several events in one chunk; an event split at every byte position; multi-line `data:`; an unknown event name is ignored; a trailing partial event at end of stream yields "connection lost".
- API mappers: snake_case wire to camelCase domain for documents, sources and errors; an absent `failure_reason` stays `undefined`.
- Failure-reason text: every code in design 3.4, and unknown or missing gives "Indexing failed."
- Relative time and elapsed formatting at the boundaries (59 s, 60 s, 5 min "Taking longer than usual"); a negative elapsed gives "0 s" (T6).
- Citations: parsing the accumulated text after deltas `"see [1"` and `"2] and [3]"` gives pills 12 and 3 (when that many sources exist), the same as one clean string (T4).
- Size message: whole MB, at least 1 (T1).
- Limits drift test (A6), including `MAX_FILE_BYTES` against `[rag.consumer].max_file_bytes`.
- No hex literals or non-`1px` px values outside `tokens.css` (D2); no `dangerouslySetInnerHTML` in `src/`.
- Question length: an emoji counts as 1; whitespace-only is empty.

### Component (Testing Library, fake `fetch` and XHR, fake timers)
- Page: initial skeleton, then empty state, then the normal list; initial load failure with "Try again".
- Upload: a rejected extension shows the inline error and no row; a file over `MAX_FILE_BYTES` shows the size error and no request is sent; queued then uploading with progress, then processing, then the server row replaces the local row; a duplicate merges with the right toast for `INDEXED` and for `FAILED`; a PUT failure gives Retry and Dismiss; "Taking longer than expected" after 15 polls.
- Polling: runs every 2 s only while something is uploading or processing; "Reconnecting…" after one failure; "Can't reach the server" after three; pauses while hidden.
- Selection: only `INDEXED` rows are selectable; the scope line text; Clear; the cap message at `MAX_SELECTED + 1`; keyboard: Up, Down, Home, End and Space.
- Ask:
  - the states "no documents" and "none indexed";
  - suggestion chips fill the textarea;
  - a client validation error, and the server's 400 text shown verbatim;
  - Sending, then Sources shown, then Streaming, then Done;
  - Nothing relevant (`sources: []`) with both hint variants;
  - Stop and Escape restore the question;
  - an `UNAVAILABLE` card, then "Try again" resends the same question and scope;
  - Other error and Connection lost;
  - the counter appears past 1800 characters and disables Ask past 2000.
- Citations: a pill hover/focus highlights its card; an out-of-range `[n]` is plain text.
- Answer text: rendered with `pre-wrap`; `**bold**` stays literal (T3); an answer or snippet containing `<img src=x onerror=alert(1)>` renders as literal text. Filenames carry `dir="auto"` (T5).
- Accessibility: the status region announces the design 7 strings; an error has `role="alert"`; focus moves to "Try again" after an error.

### Manual
- Early check (plan task 12a): the owner opens the Vite dev server against `make stack`, uploads one file and asks one question. Problems found are fixed before packaging.
- Feature 8 runbook: the full browser flow against compose, including Groq down. Recorded in the plan build notes.

### Regression
- `make test` (now including the web suite), `make e2e`, `make e2e-faults`.

## Dependencies

- Features 2 to 5, merged on `main` (`a6e1f68`).
- The approved design (feature 6).
- Feature 8 packages it and adds the 5173 CORS origin.

## Notes

- Data rule: questions and retrieved chunks go to Groq. The header note "Demo build · use public documents only" stays (PRD 5.4).
