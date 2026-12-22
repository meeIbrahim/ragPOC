# Screen Design: web-ui (one page)

**Date**: 2026-11-17
**Status**: approved
**Designer**: Claude (main agent)
**Critic**: design-critic agent
**Verdict**: PASSED (2 rounds, 2026-11-17; round-2 LOW items fixed)
**Amended**: 2026-11-19, plan review (Opus): merge detection over pending entries (3.3), server-400 text rule and size rounding up (3.1), singular queue copy (3.2), 7 defers to 3.2 for list semantics. Also 2026-11-19, from the `phase-4-web-ui` think session: client size check (3.1), `UNSUPPORTED_TYPE` and `EMPTY_TEXT` copy (3.4), `dir="auto"` on filenames, elapsed time clamped at 0 (3.2), `pre-wrap` answers and citations parsed on the accumulated text (5.3). Feature 6 closed.
**AI Assets**: no (not configured; the design needs no images)
**Epic**: phase-3-query-and-ui (feature 6), PRD Phase 4
**Inputs**: `.planning/design/system/tokens.md`, `.planning/design/system/components.md`, `.planning/design-config.md`, `docs/rag-poc-prd.md` 4.6, specs `ask-sse.md`, `failure-reason.md`, `document-list.md`, `browser-readiness.md`

Every value below is a token from `tokens.md`. Copy is final unless marked.

---

## 1. Screen inventory

| # | Area | States | Priority |
|---|---|---|---|
| 1 | Page (header + two panels) | first visit, initial load, normal | must |
| 2 | Documents panel | empty, queued, uploading, processing, indexed, failed with reason, duplicate merged, rejected type, poll error, truncated, slow processing | must |
| 3 | Selection | none (search all), some selected, failed and processing rows not selectable | must |
| 4 | Ask panel | no documents, none indexed, ready, validation error, sending, sources shown, streaming, done, nothing relevant, stopped, `UNAVAILABLE` with retry, other error (stream error or 5xx), connection lost | must |

---

## 2. Page layout (1440px reference)

```
+------------------------------------------------------------------------------------------+
| Pucho                                        Demo build · use public documents only      |  header 64px, bg
| Ask questions across your uploaded files. Answers cite their sources.                    |
+------------------------------------------------------------------------------------------+
| +- Documents ---------------------+   +- Ask -------------------------------------------+ |
| | [ Upload file ]  PDF, TXT, MD   |   | Searching 1 document                    Clear  | |
| |  or drop a file here            |   |                                                 | |
| |---------------------------------|   |  Sources                                        | |
| | [ ] kubernetes-pods.md          |   | ┌[1] rust-ownership.md            0.71    › ┐   | |
| |     ● Indexed · 2 min ago       |   | └─────────────────────────────────────────┘   | |
| | [x] rust-ownership.md         ▌ |   |  [2] rust-ownership.md            0.52    ›     | |
| |     ● Indexed · 5 min ago       |   |  [3] rust-ownership.md            0.44    ›     | |
| |     scan.pdf                    |   |                                                 | |
| |     ✕ Failed · No text found.   |   |  Answer                                         | |
| |       Scanned PDFs need OCR…    |   |  Each value in Rust has exactly one owner [1].  | |
| |     big.pdf                     |   |  When the owner goes out of scope, the value…▍ | |
| |     ◌ Processing · 40 s         |   |                                                 | |
| |                                 |   | +---------------------------------------------+ | |
| |                                 |   | | Ask a question about your documents         | | |
| |                                 |   | |                                             | | |
| |                                 |   | +---------------------------------------------+ | |
| |                                 |   |  Enter to send · Shift+Enter for a new line  [Ask]| |
| +---------------------------------+   +-------------------------------------------------+ |
+------------------------------------------------------------------------------------------+
     360px fixed, surface                  flex, surface; content column max 760px, left aligned
```

- **Page**: `bg`, padding `space-8`, gap between panels `space-8`. Panels `surface`, `radius-panel`, 1px `border`, padding `space-6`, full viewport height minus header (each panel scrolls on its own).
- **Header**: height `size-header`. Left-aligned title `text-h1`: "Pucho" (Urdu پوچھو, "ask"; product name chosen by the owner 2026-11-18), subtitle `text-sm` `text-secondary`. Right side: the data note in `text-caption` `text-muted` with an info icon; it stays visible in every demo (PRD 5.4).
- **Asymmetry**: a narrow, list-like documents column against a wide reading column. The answer is the largest text block on the page, so the eye goes there.
- **Ask panel order, top to bottom**: scope line, sources, answer, question form pinned to the panel bottom. Sources sit above the answer because they arrive first (PRD L16) and the answer cites them, but they are **compact one-line rows** (5.3), so five sources take about 200px and the answer starts above the fold at 800px viewport height.
- **Answer scroll**: the area between the scope line and the form scrolls. While streaming it follows the newest text unless the user has scrolled up (more than 48px from the bottom); then a ghost "Jump to latest" button appears above the form until they return to the bottom.
- **Width**: `min-w-app` 1280px; below it the page scrolls horizontally (no reflow, PRD B12). Above 1600px the documents panel stays 360px and the answer column stays at most 760px, left aligned in its panel; extra space is panel padding on the right, not a centered page.

### Page states

| State | What shows | Trigger |
|---|---|---|
| Initial load | Documents: 4 skeleton rows. Ask: form shown, disabled with "Loading documents…" | First `GET /documents` in flight |
| First visit (no documents) | Documents: empty state. Ask: "no documents" state | `documents: []` |
| Normal | As wireframed | At least one document |
| Initial load failed | Documents: panel error "Couldn't reach the server." + secondary "Try again". Ask: disabled with the same reason | First `GET /documents` fails (network or 5xx) |

---

## 3. Documents panel

### 3.1 Upload control

- Primary button "Upload file" (the panel's one primary), with helper "PDF, TXT or MD" `text-sm` `text-muted`, plus "or drop a file here". The whole top area (dashed 1px `border-control`, `radius-card`, padding `space-4`) is the drop target.
- Drag-over: border turns `text` at `border-dragover` width, background `surface-raised`, text "Drop to upload" (amber stays reserved for selection, citations and focus).
- One file at a time per pick or drop; several files dropped are uploaded one after another. Each gets its own row at once; rows waiting their turn show the Queued state (3.2).
- Client-side extension check before any request (case-insensitive `.pdf`, `.txt`, `.md`): a rejected file never becomes a row; an inline error under the control says `"photo.png" isn't supported. Use PDF, TXT or MD.` (`text-sm`, `error`, error icon), cleared on the next pick. A server 400 at `POST /upload` for an unsupported extension (the client list drifted) shows the same client copy; any other 400 shows the server's plain text, trimmed. (Amended 2026-11-19, plan review M7.)
- Client-side size check right after the extension check, against `MAX_FILE_BYTES` (10 MB, mirrors `[rag.consumer].max_file_bytes`): a too-large file never becomes a row; the same inline error slot says `"big.pdf" is 40 MB. The limit is 10 MB.` (1 MB = 1,048,576 bytes; the file size is rounded **up** to whole MB, so a file 1 byte over the limit reads "11 MB", never "10 MB"). Python still enforces the limit; a file that slips past (the limits drifted) ends `FAILED` with `UNSUPPORTED_TYPE` (3.4). (Amended 2026-11-19, think session.)

### 3.2 Document rows

Each row: checkbox (only for `INDEXED`), filename (`text-body`, middle-truncated, full name in `title`, `dir="auto"` so Urdu or Arabic names render right to left), status line (`StatusBadge` + secondary text, `text-caption`). Row min height `size-row`, padding `space-3`, rows separated by `space-1`; hover `surface-raised`; the whole row toggles selection when selectable.

| Row state | Badge | Secondary text | Selectable |
|---|---|---|---|
| Queued (local only) | `info` outline badge, clock icon, "Queued" | "Waiting for 2 uploads" (the count of uploads ahead of it; singular "Waiting for 1 upload") | no |
| Uploading (local only) | `info`, spinner icon, "Uploading" | "45%" (upload progress), mono | no |
| Processing | `info`, spinner icon, "Processing" | elapsed time since `created_at` ("40 s", "3 min"); a negative value (browser clock behind the server) shows "0 s" | no |
| Processing, slow | as above | "Taking longer than usual" after 5 min, `text-muted` | no |
| Indexed | `success`, check icon, "Indexed" | relative time ("2 min ago"), absolute time in `title` | yes |
| Failed | `error`, cross icon, "Failed" | reason text (3.4), `text-sm`, wraps up to 3 lines | no |
| Selected | Indexed + checkbox checked (amber) + `bar-selected` `accent` bar on the row's left edge, filename `text-body-strong` | unchanged | yes |

- Keyboard: the list is `role="listbox"` with `aria-multiselectable="true"`; each row is a `role="option"` with `aria-selected` (selectable rows) or `aria-disabled="true"` (queued, uploading, processing, failed). One tab stop with roving focus (`aria-activedescendant`): Up/Down move between rows, Home/End jump, Space toggles a selectable row. 500 rows never mean 500 tab stops. The visible checkbox is decorative (`aria-hidden`); the option carries the state.
- Not-selectable rows show no checkbox (no disabled checkbox to puzzle over); the space stays reserved so names align.
- Status changes animate once: the badge cross-fades over `duration-base`; no row reordering animation (order is by `created_at`, which never changes for an entry).

### 3.3 Upload lifecycle in the list

1. Pick: a local row is inserted at the top immediately, "Uploading" if no other upload is running, otherwise "Queued".
2. `POST /upload` gives `id` and `upload_url`; the browser PUTs the bytes (progress from XHR upload events); then `POST /upload/{id}/confirm`.
3. After confirm the local row becomes "Processing" and the client polls `GET /documents` (3.5). When an entry whose `upload_ids` contains `id` appears, the local row is replaced by that entry. Before hashing finishes, the server lists the new upload as its own `PROCESSING` entry (`id` equal to the upload id), so the first match is usually that one. The client keeps watching each confirmed upload id while its entry has `id` equal to the upload id and is `PROCESSING`; it stops once that entry reaches `INDEXED` or `FAILED` under its own id. (Amended 2026-11-19, plan review H2.)
4. **Duplicate**: if the id shows up in an entry whose `id` differs from the new upload id (the content was uploaded before; usually on a poll after hashing folds the pending entry into the older one), the local row disappears into the existing row, which is scrolled into view and flashes `surface-raised` once (`duration-base`). The toast depends on that entry's status:
   - `INDEXED` or `PROCESSING`: `"notes-copy.md" is already uploaded as "notes.md".`
   - `FAILED`: `"scan-2.pdf" matches "scan.pdf", which failed: <reason text>. Uploading it again won't retry it.` (error toast, stays until dismissed; PRD B1).
4a. **Confirmed but not listed**: if 15 polls (30 s) pass after confirm and no entry lists the id, the row shows "Taking longer than expected" (`text-muted`) and keeps polling; it changes as soon as the entry appears.
5. Failure before confirm (PUT or POST fails, or the intent expired): the local row turns `Failed` with "Upload didn't finish. Try again." and a ghost "Retry" button that restarts the whole upload with the same file object; "Dismiss" removes the row. Nothing reached the server, so nothing else changes.

### 3.4 Failure reasons (copy)

Mapped from `failure_reason` (feature 2). Shown in the row; never shown as a raw code (the code goes in `title` for the presenter).

| Code | Text |
|---|---|
| `UNSUPPORTED_TYPE` | This file type or size isn't supported. Use PDF, TXT or MD up to 10 MB. |
| `EMPTY_TEXT` | No text found in this file. Scanned PDFs need OCR, which isn't supported. |
| `CORRUPT_FILE` | The file couldn't be read. It may be damaged. |
| `DEPENDENCY_UNAVAILABLE` | Indexing services were unavailable on every attempt. |
| `JOB_TIMEOUT` | Indexing took longer than 15 minutes. Try a smaller file. |
| `POISON_MESSAGE` | Indexing kept crashing on this file. |
| `INTERNAL` | Indexing failed with an internal error. |
| `UPLOAD_FAILED` | The upload couldn't be processed. Try uploading again. |
| missing or unknown | Indexing failed. |

Copy note: Python reports a too-large file as `UNSUPPORTED_TYPE` (`ingest/service.py`), so that text names both causes. (Amended 2026-11-19.)

Copy note: no reason says "upload the same file again" except `UPLOAD_FAILED`, because a re-upload of the same content links to the same failed document and is never re-queued (PRD B1). FAILED rows stay in the list for good: there is no dismiss or delete (B1, B3). Plan demos with that in mind (use a fresh stack or accept the rows).

### 3.5 Polling

- `GET /documents` every 2 s while any row is uploading or processing; stops when none are. Also fetched once on page load and after each confirm.
- A failed poll keeps the current rows (no flash) and shows a small `text-caption` `text-muted` line under the list: "Reconnecting…" with a spinner; it clears on the next success. After 3 failures in a row it changes to "Can't reach the server. Status may be out of date." with a ghost "Retry now".
- Polling pauses while the tab is hidden and resumes (with an immediate fetch) when visible.

### 3.6 Panel states

| State | What the user sees | Trigger |
|---|---|---|
| Empty | Under the upload control: "No documents yet." (`text-body`), then "Upload a PDF, TXT or MD file. Short files index fastest; long PDFs can take several minutes." (`text-sm`, `text-secondary`). Padding `space-12`. No illustration. | `documents: []` and no local uploads |
| Truncated | Last line of the list: "Showing the newest 500 documents." (`text-caption`, `text-muted`) | `truncated: true` (number from the response length) |
| Poll error | 3.5 | `GET /documents` fails |

---

## 4. Selection and scope

- The scope line at the top of the ask panel always states what will be searched:
  - none selected: "Searching all indexed documents" (`text-sm`, `text-secondary`)
  - n selected: "Searching 2 documents" + ghost "Clear" (`text-sm`, `text-secondary`). Amber appears only on the checked boxes and row bars, never on this line.
- Selection is capped by a UI constant `MAX_SELECTED` that must equal `[rag].max_document_ids` (100 in `config.toml` on 2026-11-17; the browser can't read server config). Checking one more row is refused with an inline note under the scope line, "You can select up to {MAX_SELECTED} documents." (`text-sm`, `error`). The server's 400 stays the authority: if the values drift, its text shows in the same place.
- Only `INDEXED` rows can be selected (the API would skip others anyway, feature 4 D1). A selected document cannot become unselectable (`INDEXED` is terminal).
- Selection persists across polls (it is keyed by entry `id`, which is stable, feature 3 D1) and is not saved across reloads.
- Changing the selection while an answer is streaming does not affect that answer; the scope line shows the scope of the next question.

---

## 5. Ask panel

### 5.1 Question form

- Labelled textarea (visible label "Question", `text-sm` `text-secondary`), 3 rows, grows to 8 rows, then scrolls. Placeholder: "Ask a question about your documents". `surface-raised` fill, 1px `border-control`, `radius-control`, padding `space-3`, focus `focus-ring`.
- Enter sends, Shift+Enter adds a new line; helper line under it: "Enter to send · Shift+Enter for a new line" (`text-caption`, `text-muted`).
- Character counter appears only past 1800 characters: "1,950 / 2,000" (`text-caption`, mono), turns `error` past 2000 and the Ask button disables.
- One button element, never unmounted: primary "Ask" when idle; while sending and streaming the same element restyles to secondary and reads "Stop" (label and `aria-label` change), so focus is never lost. Escape stops a stream from anywhere inside the ask panel.
- While sending and streaming the textarea is `readonly` (not `disabled`), so focus can stay in it.
- Controls are at least `size-control` tall.

### 5.2 Answer area states

| State | What the user sees | Trigger |
|---|---|---|
| No documents | Centered in the answer area (the one centered element): "Upload a document to start asking questions." + no button (the upload control is the action). Form disabled with reason as helper text. | No documents |
| None indexed yet | "Your documents are still being indexed. You can ask once one is ready." with the processing count ("2 processing"). Form disabled. | Documents exist, none `INDEXED` |
| Ready | Empty answer area with up to 3 suggestion chips built from the newest indexed filenames, extension dropped and separators turned to spaces: "Summarize kubernetes pods", "Key points of rust ownership", "Compare kubernetes pods and rust ownership" (the last only with 2+ indexed). Clicking a chip fills the textarea (does not send). | At least one `INDEXED`, no answer yet |
| Validation error | Inline error under the textarea, server text verbatim when it is a 400 (`text-sm`, `error`, `aria-describedby`): "Question is empty." / "Question is longer than 2000 characters." A 400 about the selection shows under the scope line instead (4). | Client check, or `POST /ask` 400 |
| Sending | Answer area: the question echoed in `text-body-strong` `text-secondary` above a "Searching documents…" line with an inline spinner. | Request sent, no `sources` yet |
| Sources shown | "Sources" heading (`text-h2`) and up to 5 source cards (5.3); below them "Writing answer…" with a spinner until the first `delta`. | `event: sources` with items |
| Streaming | Answer text appends as deltas arrive, `text-body`, max width 760px; a block caret `▍` in `text-muted` at the end; citation markers `[n]` render as amber pills. "Stop" visible. | `event: delta` |
| Done | Caret removed; under the answer a `text-caption` `text-muted` line: "Answered from 3 sources · 6.2 s" and a ghost "Copy answer" button. Form ready again, question cleared. Focus returns to the textarea only if it was in the textarea or on the button when the stream ended; focus in the answer or sources is left alone. | `event: done` |
| Nothing relevant | No sources block. The answer area shows a neutral card (`surface-raised`, `radius-card`, info icon in `text-muted`, not error red): "No relevant information was found in the indexed documents." + `text-sm` hint: "Try different wording, or select other documents." (or "…or clear the selection." when some are selected). | `event: sources` with `[]` (Go's short-circuit and Python's zero-hit answer both do this) |
| Stopped | Partial answer stays, caret removed, `text-caption` `text-muted` "Stopped." under it. Sources stay. Question restored in the textarea. | User pressed Stop or Escape (fetch aborted; the gRPC call is cancelled) |
| Unavailable | Partial answer (if any) stays; below it an error card (`error-tint` background, `error` icon and title): "The answer service is unavailable." + `text-sm` "Try again in a moment." + secondary "Try again" (resends the same question and scope). Focus moves to "Try again". | `event: error` with code `UNAVAILABLE` |
| Other error | Same card, title "Something went wrong while answering." with the server's message in `text-sm` (`text-secondary`), same "Try again". | `event: error` with any other code, or `POST /ask` answers 5xx before the stream |
| Connection lost | Same card, title "The connection was lost." | The fetch rejects before headers, or the stream ends with no `done` and no `error` |

On every error and on Stop, the question text is put back in the textarea, editable, so "Try again" or an edit is one step. Only Done clears it.

Only the latest question and answer are shown (single-turn, PRD L9). Asking again replaces them; the previous answer fades out over `duration-base`.

### 5.3 Source cards

- Row: `surface-raised`, `radius-card`, min height `size-row`, padding `space-1` vertical and `space-3` horizontal, rows separated by `space-2`, no shadow. Compact by default: one line per source: citation pill `[1]` (amber `accent` text, 1px `accent` border, `radius-badge`, `text-caption`; 8.61:1 on `surface-raised`), filename (`text-body-strong`, truncated), score right-aligned (`text-caption`, mono, `text-muted`, two decimals, "relevance" in `title`), and a disclosure chevron.
- Expanded (click the row or Enter): the snippet in `text-sm` `text-secondary` below, full text up to about 6 lines. Several can be open.
- Visual variety: the rank-1 row has a 1px `border-control` outline; others are borderless, so rank reads at a glance without extra color.
- The answer is plain text on `surface` (not a raised block), so its pills read amber on `surface` (9.62:1). A `[n]` with no matching source (a number the model invented) renders as plain text, not a pill.
- The answer renders with `white-space: pre-wrap`, so the model's line breaks and lists stay readable; markdown syntax (`**`, `#`) is shown literally, never parsed. `[rag].system_prompt` gains a plain-text rule so markdown is rare. (Amended 2026-11-19.)
- Citations are found in the whole accumulated answer text, not per delta, so a `[1` + `2]` split across two deltas still becomes one pill.
- Source card filenames also carry `dir="auto"`.
- Hovering or focusing a citation pill `[n]` in the answer highlights card n (outline `accent`, `duration-fast`) and scrolls it into view if needed; clicking the pill moves focus to the card.
- Sources show filename, snippet and score only (feature 4 D3). No link to open the file (no download endpoint).

---

## 6. Motion plan

| Element | Animation | Trigger | Duration | Easing |
|---|---|---|---|---|
| Status badge | Cross-fade color and icon | Status change | `duration-base` | `ease-out` |
| New document row | Fade in + `motion-offset` slide down | Row inserted | `duration-base` | `ease-out` |
| Duplicate merge | Existing row background flashes `surface-raised` once | Merge detected | `duration-base` | `ease-out` |
| Sources block | Fade in, rows staggered `duration-stagger` | `event: sources` | `duration-base` | `ease-out` |
| Answer text | None (text appends) | `event: delta` | n/a | n/a |
| Caret | Blink | While streaming | `duration-caret` loop | steps(2) |
| Previous answer | Fade out | New question sent | `duration-base` | `ease-out` |
| Toast | Slide up `motion-offset` + fade in, auto-hide after `toast-timeout` (errors stay until dismissed) | Duplicate merged, copy done | `duration-base` | `ease-out` |
| Skeleton | Opacity pulse `skeleton-opacity-min` to 1 | Initial load | `duration-skeleton` loop | ease-in-out |
| Hover/press | Background change | Pointer | `duration-fast` | `ease-out` |

**Reduced motion**: with `prefers-reduced-motion: reduce`, every duration token is 0ms (`duration-fast`, `duration-base`, `duration-stagger`) and the looping ones stop: the caret is solid, the skeleton is static, source rows appear together. Spinners keep turning, because they carry state (loading vs stuck). `toast-timeout` is not motion and is unchanged.

---

## 7. Accessibility

- [x] Contrast: every text/background pair is from `tokens.md`, computed AA (lowest: `text-muted` on `surface-raised` 4.70:1); control borders 3.29:1 or more; amber pills 9.62:1 on `surface` (answer) and 8.61:1 on `surface-raised` (source rows).
- [x] Keyboard: tab order is header, upload button, document rows (one listbox tab stop, 3.2), scope "Clear", source row disclosures, textarea, Ask/Stop, answer actions. the document list is one tab stop with arrow keys inside (3.2); Space toggles a row; Enter in the textarea sends; Escape anywhere in the ask panel stops a stream.
- [x] Focus: `focus-ring` (amber, 2px offset) on every interactive element via `:focus-visible`; the Ask/Stop button is one element, so it keeps focus; after Done, focus returns to the textarea only from the textarea or button (5.2); after an error, focus goes to "Try again".
- [x] Screen readers:
  - Document list: the `listbox` in 3.2 (3.2 wins over this line and over `components.md`); status text is part of each row's accessible name ("scan.pdf, Failed: No text found…").
  - Status changes are announced through one polite live region ("kubernetes-pods.md is indexed."), not by making the whole list live.
  - The answer region is **not** live (streamed chunks are never read one by one). The single polite status region announces "Searching documents", "Answer started" and "Answer ready, 3 sources" (or "Stopped"); errors use `role="alert"`. The user reads the answer with normal navigation.
  - Citation pills are buttons with label "Source 1: kubernetes-pods.md".
- [x] Labels: the textarea has a visible label; the upload button has visible text; icon-only controls (none planned) would need `aria-label`.
- [x] Errors: inline errors are tied with `aria-describedby`.
- [x] Color is never the only signal: badges have icon + text; selection has a checkbox + a bar; citations have numbers.
- [x] Motion respects `prefers-reduced-motion` (section 6).
- [x] Targets: laptop only, but every control is at least `size-control` tall and rows `size-row`.
- [x] No images (no alt text needed); icons are decorative (`aria-hidden`) next to text.

---

## 8. Self-check

1. **Real app or template?** Real: no hero, no feature cards, no gradients; the layout is a working tool built around the answer and its sources.
2. **Hierarchy**: answer text is the largest body of text and the only full-width reading column; sources are compact rows, so the answer starts above the fold; panel titles are small and quiet; primary buttons are the only near-white fills.
3. **Accent draws the eye**: amber appears only on selection (checkbox, row bar), citation pills and focus, so it marks exactly what ties the answer to the documents. It covers well under 10% of the screen.
4. **Whitespace**: `space-8` page gutters and gap, `space-6` panel padding, 760px answer column.
5. **Specific copy**: every message names the real file, reason or limit (2000 characters, 15 minutes, PDF/TXT/MD); no marketing lines.
6. **Personality**: calm, dark, near-monochrome with one accent: matches "clean and professional, ink + one accent".
7. **States**: every row of section 1 is designed in sections 2 to 5, including failures before confirm, duplicate merge, poll loss, nothing relevant, stop, unavailable and dropped connection.

---

## 9. Out of scope

- Mobile and tablet layouts (PRD B12); the 375px and 768px breakpoints are deliberately not designed.
- Light theme.
- Deleting, retrying or downloading documents (B1, B3).
- Chat history or follow-up questions (PRD L9).
- Markdown rendering in answers (plain text with citation pills in v1).

## 10. Notes for feature 7 (build)

- `POST /ask` is a POST with a JSON body, so `EventSource` can't be used: read the SSE stream with `fetch` + `ReadableStream` and an `AbortController` (Stop, Escape, unmount).
- Upload progress needs `XMLHttpRequest` (fetch has no upload progress).
- The "nothing relevant" state keys on `sources: []`, not on matching the answer text.
- Map failure codes to text only in one table (3.4) with the code kept in `title`.
