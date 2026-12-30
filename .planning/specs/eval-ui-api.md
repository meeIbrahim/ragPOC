# Spec: Analytics API additions for the UI

**Created**: 2026-12-30
**Status**: specced (Gate 1 passed 2026-12-30)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-ui`, feature 2
**Source**: epic brief #2 (a)–(e); `.planning/design/screens/rag-eval-ui.md` section 4.6 and section 10; epic 3 `specs/eval-api.md` (D1, D3, A5, A7–A9); Decision 8 (current scorer version only)
**Size**: S–M (1–1.5 days)

---

## Problem

Screens S1–S4 (design pass, epic 4 #0) can't be built on today's analytics API without workarounds in the SPA:
- S1 has to send one extra request per recipe to show headline metrics. It can't tell which golden version is current, and it doesn't see queued or running runs.
- S2 history has no metrics.
- S3 shows raw `doc_hash` values instead of document titles, and it can't highlight what matched.

Separately, `failure_reason`, `probe_error` and error `detail` can contain an internal host:port, and the UI is used in client demos.

## Goal

- S1 renders from one `GET /recipes` call: latest `COMPLETE` metrics with run identity, `active_run`, and `current_golden_version`.
- S2 history renders headline metrics from one `GET /runs` call.
- S3 renders document titles and highlighted matched spans from one `GET /runs/{id}/questions` call, plus a server-computed `excluded` flag.
- No API response contains a recipe's internal address in `failure_reason`, `probe_error` or `detail`.
- Every change is additive. Existing API tests and acceptance scripts pass unchanged, except for assertions on exact reason text that held an address.

## User stories

1. **As the eval owner**, I open S1 and see each recipe's Recall@5, MRR, run state and old-golden badge from one request, with no internal address on screen.
2. **As the eval owner**, I open a question in S3 and see each chunk's document title, with the parts that match the evidence highlighted, so I can see why the question hit or missed.
3. **As the builder of #3–#7**, I get stable, additive JSON fields that match design section 10, so the SPA does no joins and no address scrubbing.

## Owner decisions (Q&A 2026-12-30)

- **D1: Matched spans are computed on read.** `GET /runs/{id}/questions` computes them per request. There is no migration and no re-score. They are null when the on-disk golden set is not the run's version (`golden_available: false`) and for unanswerable items. Spans don't depend on τ.
- **D2: Sanitising reaches resolved addresses (option B).** The texts covered are `failure_reason`, `probe_error` and error `detail`. In each, these are replaced with the recipe name:
  - the recipe's literal `endpoint`
  - any `host:port`, `ipv4:<addr>:port` or `ipv6:[<addr>]:port` whose port equals the recipe's endpoint port

  Each text belongs to one recipe, so two recipes sharing a port is no problem. The raw `endpoint` JSON field stays, because changes are additive only. The UI hides it (design section 4).
- **D3: S1 always shows the latest `COMPLETE` run (option A).** `latest_complete_run` gains `metrics_status` with the rule from `GET /runs/{id}` (eval-api D3). `metrics` is null unless the status is `current`. It never falls back to an older run with current scores (Decision 8).
- **D4: `current_golden_version` is a top-level key on `/recipes` (option A, revised during planning).** `GET /recipes` already returns `{"recipes": [...]}`, so a sibling key is additive and the acceptance scripts (`scripts/acceptance/slice_1b.py`, `recipe_b.py`) are untouched. This matches design section 10. (The first answer, one copy per entry, rested on the wrong belief that the response was a bare list.)

- **D5: Review round 1 (2026-12-30).** (a) The per-question `error` on `GET /runs/{id}/questions` is sanitised with the run's recipe name and stored endpoint, like `failure_reason`. (b) Edge case 11 covers `/recipes` too: one unreadable stored score row makes `GET /recipes` return the existing `500`, the same as `/runs` and `/runs/{id}`. (c) The sanitiser also replaces the endpoint's bare host name (when it is a name, not an IP) and the URL-encoded IPv6 form (`ipv6:%5B…%5D:port`). In an error `detail`, literal endpoints and hosts are replaced first; an address on a port that several configured recipes share becomes `recipe endpoint`, and a host shared by several recipes is left alone.

## Agent defaults (owner may veto)

- **A1: Full metrics on S1.** `latest_complete_run.metrics` uses the existing `metrics_view` shape, the same one as `GET /runs/{id}`, not only Recall@5 and MRR. It also gets `golden_version`, `corpus_hash` and `k`.
- **A2: `current_golden_version`.** Read with `load_golden` once per `/recipes` request. It is null when the golden file doesn't load. "Old" is derived in the client; there is no per-recipe stale flag (design section 10).
- **A3: `active_run` per recipe.** It is `{"id", "status", "queue_position"}` or null:
  - It prefers the recipe's run in `PREPARING`, `COLLECTING` or `SCORING`.
  - Otherwise it is the recipe's `QUEUED` run, which is unique per recipe because triggers are idempotent.
  - It is null for retired recipes with no such run.
- **A4: History headline.** `GET /runs` items gain `headline_metrics: {"recall_at": {"5": x}, "mrr": y}`. It is filled only for `COMPLETE` runs with `metrics_status == "current"`, else null. When `k < 5`, `recall_at` is `{}` and `mrr` is still set. `GET /runs/{id}` doesn't get this field, because it already has `metrics`.
- **A5: `title` per context.** Each context is looked up by `doc_hash` in the on-disk corpus manifest, loaded once per request. `title` is null when the manifest doesn't load or the hash isn't in it.
- **A6: `matched_spans` per context.** This is a list of `[start, end)` character ranges into that context's `text`, sorted and non-overlapping.
  - Build the evidence grams: the union of `grams(normalize(e.text))` over the item's evidence.
  - Tokenise the context with `normalize_spans(text)`.
  - Mark tokens `i..i+2` for every `i` where `(t[i], t[i+1], t[i+2])` is in the evidence grams.
  - Each run of consecutive marked tokens becomes one range, from the first token's start to the last token's end, including the whitespace between them.
  - The result is an empty list when nothing matches, and null under D1's conditions.
  - The code lives next to `matcher.py`. It reuses `normalize_spans`, `grams` and `N`, and doesn't change `MATCHER_VERSION` because scoring is unchanged.
- **A7: `excluded` per question.** It is set as follows:
  - `true` when `metrics_status == "current"`, `error` is null and there is no score row.
  - `false` when `metrics_status == "current"` and there is an error or a score row.
  - `null` when scores are not current.

  It needs no golden set and no new column (design section 10).
- **A8: Where sanitising runs.**
  - Every run view uses the run's `recipe_name` and stored `endpoint`. This covers `POST /runs`, `GET /runs`, `GET /runs/{id}`, and run views embedded in `/compare` if any.
  - `probe_error` uses the probed recipe's config.
  - An error `detail` is checked against every configured recipe in config order, and each recipe's addresses are replaced with its name.
  - It is one pure function, `sanitise(text, recipe_name, endpoint) -> str`. Text with no address, and timestamps like `10:00:00`, come back unchanged. The `views.py` D1 comment is updated.
- **A9: No new queue fields.** Queue position on `GET /runs/{id}` already exists (eval-api A5). There is no "starts after run #N" field (owner, 2026-12-30), no collecting count and no failed step (design section 10).

## Requirements

### Must have

- `GET /recipes`: top-level `current_golden_version` next to `recipes` (D4, A2). Per recipe: `active_run` (A3). `latest_complete_run` gains `golden_version`, `corpus_hash`, `k`, `metrics_status` and `metrics` (D3, A1). `probe_error` is sanitised (D2).
- `GET /runs`: `headline_metrics` per item (A4).
- `GET /runs/{id}/questions`: `excluded` per question (A7). Per context: `title` (A5) and `matched_spans` (D1, A6).
- `failure_reason` in every run view and every error `detail` are sanitised (D2, A8).
- New store reads only where needed: the active or queued run per recipe, or a scan of `list_runs` that the plan picks. No migration.
- Update the analytics README endpoint section with the new fields.

### Nice to have

- An OpenAPI response model for the new fields, if the existing routes declare models.

### Out of scope

- SPA code (#3–#7) and the center proxy (#1, done).
- New run states, SSE/push, a "starts after run #N" field, a collecting count, a failed step, refusal reason codes.
- Schema migrations and changes to stored data or to what the executor writes.
- Removing or renaming existing fields.
- Storing spans, or changing scoring and `MATCHER_VERSION`.

## Data Model

No change. Spans, titles, `excluded`, headline metrics and sanitised text are all computed at read time.

## API Changes

`snake_case` keys, ISO 8601 UTC with a `Z` suffix, string per-k keys, and `{"detail": ...}` errors, all as in eval-api A6 and A7.

### `GET /recipes`

```json
{
  "current_golden_version": "3f9c…",
  "recipes": [
    {
      "name": "A",
      "configured": true,
      "endpoint": "rag-a:50051",
      "reachable": false,
      "fingerprint": null,
      "probe_error": "recipe A unavailable: UNAVAILABLE: failed to connect to all addresses; last error: UNAVAILABLE: A: Connection refused",
      "active_run": {"id": 12, "status": "QUEUED", "queue_position": 1},
      "latest_complete_run": {
        "id": 9,
        "finished_at": "2026-12-30T10:00:00.123456Z",
        "fingerprint": "c988179f…",
        "golden_version": "3f9c…",
        "corpus_hash": "ab12…",
        "k": 10,
        "metrics_status": "current",
        "metrics": {"scored": 22, "errored": 0, "timeouts": 0, "excluded": 3,
                    "recall_at": {"1": 0.5, "3": 0.68, "5": 0.77, "10": 0.86}, "mrr": 0.62,
                    "mean_coverage_at": {"1": 0.41, "3": 0.6, "5": 0.7, "10": 0.79},
                    "latency_p50_ms": 41.0, "latency_p95_ms": 88.0, "time_to_index_s": 255.6}
      }
    }
  ]
}
```

### `GET /runs` item (added field)

```json
{ "id": 9, "status": "COMPLETE", "…": "…", "headline_metrics": {"recall_at": {"5": 0.77}, "mrr": 0.62} }
```

### `GET /runs/{id}/questions` entry (added fields)

```json
{
  "id": "k8s-004",
  "question": "…",
  "type": "factoid",
  "latency_ms": 37.2,
  "error": null,
  "excluded": false,
  "contexts": [
    {"rank": 1, "text": "…", "doc_hash": "9d0e…", "score": 0.81,
     "title": "Kubernetes: Pod Lifecycle", "matched_spans": [[120, 188], [240, 262]]}
  ],
  "scores": {"…": "…"}
}
```

### Sanitising examples (recipe `A`, endpoint `rag-a:50051`)

| Stored | Returned |
|---|---|
| `… connect to rag-a:50051 …` | `… connect to A …` |
| `… ipv4:172.18.0.5:50051: Connection refused` | `… A: Connection refused` |
| `… ipv6:[::1]:50051 …` | `… A …` |
| `… 127.0.0.1:50051 …` | `… A …` |
| `… 127.0.0.1:6379 …` (other port) | unchanged |
| `started 10:00:00` | unchanged |

## UI Changes

None in this feature. #3–#7 consume these fields (design sections 3–6).

## Edge Cases

1. **No golden set at the run's version.** `spans`, `question` and `type` are null, and `golden_available` is false. `excluded` still works.
2. **Golden file unreadable during `/recipes`.** `current_golden_version` is null.
3. **Context `doc_hash` missing from the manifest, or the manifest unreadable.** `title` is null and the request succeeds.
4. **Recipe has both an active and a queued run.** `active_run` is the active one.
5. **Run `k < 5`.** `headline_metrics.recall_at` is `{}`.
6. **Retired recipe.** It gets `latest_complete_run` with metrics and `active_run` null. Sanitising uses the run's stored `endpoint`.
7. **Unanswerable question.** `excluded: true` (when scores are current) and `matched_spans: null`.
8. **Errored question, or scores not current.** `excluded` is false or null. Spans are still computed when the golden set is available.
9. **Sanitiser sees no address, or a timestamp.** The text is unchanged.
10. **Overlapping or adjacent 3-gram matches.** They are merged into sorted, non-overlapping ranges. Hyphen-joined tokens and ligatures cover their full original span.
11. **Unreadable stored scores while building headlines or `/recipes` metrics.** The existing `500 "stored scores unreadable…"` is returned, with no partial list (D5b).
12. **Existing acceptance scripts and API tests.** They pass, apart from exact reason-text assertions that held an address, which are updated.

## Testing Criteria

Test cases for owner approval (PRD section 0.4) before any test code is written. These are pytest cases using the existing fakes (`tests/api_fakes.py`, `golden_helpers.py`).

### Spans (S, pure)

- **S1.** One evidence passage and a chunk that holds it verbatim inside other text → one range covering exactly the passage's characters.
- **S2.** Two separate matched runs → two sorted ranges. A run of exactly 3 tokens → one range.
- **S3.** Matches overlapping by 1–2 tokens → one merged range. Two passages for one item → the union of their matches.
- **S4.** No shared 3-gram → `[]`. A chunk shorter than 3 tokens → `[]`.
- **S5.** Case, NFKC, a ligature (`ﬁ`) and a line-break hyphen (`con-\ntainer`) → the range covers the original characters (via `normalize_spans`).
- **S6.** Property check: `text[start:end]` normalises to tokens that are all in a matched 3-gram, and the ranges are sorted and disjoint.

### Sanitise (Z, pure)

- **Z1.** Every row of the sanitising table above.
- **Z2.** IPv6 endpoint `[::1]:50051` as the literal endpoint → replaced.
- **Z3.** `None` → `None`. Empty string → empty string.
- **Z4.** A recipe name that contains regex metacharacters is inserted literally.

### `/recipes` (R)

- **R1.** `current_golden_version` sits next to `recipes` and equals the on-disk version. Golden file broken → null and `200`. `recipes` keeps its existing entries and keys.
- **R2.** `latest_complete_run` with current scores → identity fields, `metrics_status: "current"`, and `metrics` equal to `GET /runs/{id}` metrics for that run.
- **R3.** Latest `COMPLETE` run with only old scorer-version rows → `metrics_status: "stale"` and `metrics: null`. An older `COMPLETE` run with current scores is **not** used (D3).
- **R4.** `active_run`: none → null. Queued only → the queued run with its position. Active plus queued for the same recipe → the active one with `queue_position: null`.
- **R5.** Unreachable probe whose error holds `ipv4:<ip>:<recipe port>` → `probe_error` holds the recipe name and no IP.
- **R6.** Retired recipe → `active_run: null`, and `latest_complete_run` with metrics.

### `/runs` (H)

- **H1.** `COMPLETE` with current scores → `headline_metrics` equals `metrics.recall_at["5"]` and `mrr` from `GET /runs/{id}`.
- **H2.** `QUEUED`, `FAILED`, `INCOMPLETE`, and `COMPLETE`-stale → `headline_metrics: null`.
- **H3.** `k = 3` run → `recall_at: {}` with `mrr` set.
- **H4.** Corrupt stored score row → `500` with the existing detail.
- **H5.** `failure_reason` containing the run's endpoint → sanitised in `GET /runs`, `GET /runs/{id}` and the `POST /runs` response.

### `/runs/{id}/questions` (Q)

- **Q1.** Golden at the run's version: each context has `title` from the manifest and `matched_spans` that agree with S1–S3 on known text.
- **Q2.** Golden changed on disk → `matched_spans: null` and `golden_available: false`. `title` is still set from the manifest.
- **Q3.** Manifest missing the `doc_hash` → `title: null`. Manifest unreadable → all titles null and `200`.
- **Q4.** `excluded`: unanswerable with current scores → `true`. Scored → `false`. Errored → `false`. Scores stale or none → `null`.
- **Q5.** Unanswerable item → `matched_spans: null` on every context.

### Errors (E)

- **E1.** An error `detail` path that includes a configured recipe's address → sanitised against all configured recipes (A8).

### Regression (G)

- **G1.** The full existing analytics test suite (`make test`) passes, with only reason-text assertions that held an address updated.
- **G2.** The epic 3 acceptance scripts run green against the compose stack (live, results in the plan's build notes).

## Dependencies

- Epic 4 #0 design pass (done): field list in design section 10.
- Epic 3 analytics API (`api/service.py`, `api/views.py`), matcher (`normalize_spans`, `grams`), manifest (`Document.title`), golden loader.
- Unblocks #4 (S1), #6 (S3), and the S2 history in #5.
