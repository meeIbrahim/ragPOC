# Component Inventory: ragPOC web UI

**Created**: 2026-11-17
**Screen**: one page, two panels (documents, ask). Tokens: `tokens.md`.
**Data sources**: `POST /upload` + presigned PUT + `POST /upload/{id}/confirm`, `GET /upload/{id}`, `GET /documents`, `POST /ask` (SSE: `sources`, `delta`, `done`, `error`). PRD 4.6.

Kept small on purpose: few moving parts (epic constraint). No modal, sidebar nav, tabs, tables, charts or avatars.

## Core

| Component | Variants / states | Notes |
|---|---|---|
| Button | primary, secondary (outline `border-control`), ghost; default, hover, focus, disabled, busy (spinner + label kept) | One primary per panel: "Upload" and "Ask" |
| TextArea (question input) | default, focus, disabled while streaming, error (too long / empty) | Enter to send, Shift+Enter for a new line; visible label; char counter near `[rag].max_query_chars` |
| Checkbox | unchecked, checked (amber), focus, disabled | Document selection; never disabled for `FAILED` silently: failed rows are not selectable and say why |
| StatusBadge | uploading, processing, indexed, failed | Icon + text + status color/tint; never color alone |
| Spinner | inline (14px), button | `aria-hidden`, paired with text |
| Skeleton | row, answer lines | Initial `GET /documents` load only |
| Toast | error, success | Bottom-right, `--shadow-float`, auto-dismiss 5s except errors, `role="status"` / `role="alert"` |
| InlineError | field, panel | Text in `--color-error` with icon, tied by `aria-describedby` |

## Documents panel

| Component | Variants / states | Notes |
|---|---|---|
| UploadDropzone | idle, drag-over, rejected (unsupported extension, client-side check), uploading | Button-first ("Upload file"), drop is a bonus; accepts `.pdf,.txt,.md` |
| DocumentList | loading (skeleton), empty, populated, poll error (stale data kept + small "Reconnecting…" note), truncated note | Newest first from `GET /documents`; polls while any entry is `PROCESSING` |
| DocumentRow | uploading (local, not yet in list), processing, indexed (selectable), failed (reason text, not selectable), selected (amber left marker + checked), duplicate-merged (brief "Already uploaded" note) | Filename truncates in the middle with full name in `title`; time as relative ("2 min ago") with absolute in `title` |
| SelectionBar | none selected ("Searching all documents"), n selected ("Searching 2 documents" + "Clear") | Makes the ask scope explicit |

## Ask panel

| Component | Variants / states | Notes |
|---|---|---|
| QuestionForm | idle, typing, sending, streaming (input disabled, "Stop" ghost button), validation error | "Stop" aborts the fetch, which cancels the gRPC call (feature 4) |
| SourceList | hidden (before `sources`), populated, empty (`sources: []`) | Appears first; cards with citation number, filename, snippet (2 lines, expandable), score (mono, muted) |
| SourceCard | default, highlighted (when its `[n]` marker is hovered/focused in the answer) | Citation markers link to cards |
| AnswerBlock | empty (first-run prompt), streaming (appending text + caret), done, nothing relevant (calm neutral message, not an error), error (`UNAVAILABLE`: message + "Try again"), stopped by user | Renders `[n]` as amber citation markers; plain text otherwise (no markdown in v1 unless the answers need it) |
| EmptyAskState | no documents yet ("Upload a document to start"), documents but none indexed ("Waiting for indexing to finish") | Shown in place of the answer area |

## Page

| Component | Notes |
|---|---|
| AppHeader | Product name, one-line description, small "Demo: public documents only" note (PRD 5.4 data handling) |
| TwoPanelLayout | `components/ui/TwoPanelLayout`: `left`, `right`, `className?`. Grid only: `--size-docs-panel` + `minmax(0, 1fr)`, `--space-8` gap and padding; panels own their card styles. Used by Ask (Documents + Ask) and Evaluation; page min width `--size-app-min` |

## Evaluation tab (added 2026-12-30, epic `rag-eval-ui`)

Second view behind header tabs. Full specs (props, states, roles) in `.planning/design/screens/rag-eval-ui.md` section 7. Data sources: center `/eval/*` proxy to the analytics API (`/recipes`, `/runs`, `/runs/{id}`, `/runs/{id}/questions`, `/compare`).

New: Tabs, RecipeRow, RunStepper, ProgressBar, MetricsGrid, RunDetails, QuestionRow, QuestionDrawer, ChunkCard, RunPicker, DeltaTable, McNemarCard, FlipList.
Extended: StatusBadge (`reachable`, `unreachable`, `not-configured`, `queued`, `running`, `complete`, `incomplete`, `failed`, `golden-old`); Button (icon-only ghost size).

Built in #3 (`eval-ui-shell`), in `components/ui`:

| Component | Props | Notes |
|---|---|---|
| Tabs | `label`, `tabs: {id, label}[]`, `selected`, `onSelect` | Tab ids `tab-<id>`, panel ids `panel-<id>` (`tabId`, `panelId`); the caller renders every `tabpanel` at all times and sets `hidden` on the unselected ones, so `aria-controls` always resolves. Underline `--border-tab` `--color-text` |
| ServiceUnavailable | `onRetry`, `retrying?` | First-load `503` card (screen §3.3) |
| RefreshStatus | `reason: "unavailable" \| "retrying"` | "Can't refresh" line (screen §3.3); `refreshReason(error)` in `lib/evalErrors` picks the reason |

This lifts the earlier "no tabs, tables or charts" limit for the Evaluation view only. The Ask view keeps it.
