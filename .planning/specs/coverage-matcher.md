# Spec: coverage-matcher

**Created**: 2026-12-17
**Status**: draft (Gate 1 passed; test-case list awaits owner approval)
**Author**: Muhammad Ibrahim
**Epic**: rag-eval-golden-set (feature 3)
**Size**: M (1.5–2 d)
**PRD**: `docs/rag-eval-prd.md` rev 3.1 (7.1 Retrieval, E2, E3, Q9, 0.4)
**Depends on**: feature 1 `analytics-scaffold` (done)
**Blocks**: feature 5 (`lint` uses normalization, coverage and containment; the chunker round-trip test uses coverage); slice 1b (scores recipes with this module and folds `MATCHER_VERSION` into `scorer_version`)
**Carries epic decisions**: 2, 3, 11, 15 (hint data only), 21

---

## Problem

Nothing decides whether retrieved chunks contain a golden passage. Lint (feature 5) needs that check to prove each passage is in its document, and slice 1b needs the same check to score recipes. If the two used different logic, "lint passes" and "a perfect chunk scores 1.0" would mean different things. Plain token-set coverage also gives 1.0 to a big chunk that holds every passage word in unrelated sentences, which would reward large chunks and hide real differences between recipes.

## Goal

A pure library, `analytics.matcher`, with no I/O and no `rag` import, that:

- normalizes text to tokens per PRD 7.1;
- computes a passage's coverage over the union of the top-k chunks through matched word 3-grams (Decision 2), so a long chunk that shares only vocabulary scores below τ and a passage split across two chunks scores 1.0 over their union;
- gives Hit@k (any one passage at coverage ≥ τ, E2), the first-hit rank for MRR, and the item's best coverage@k;
- checks contiguous containment of a passage in a document and, on failure, returns the data for lint's mismatch hint (Decisions 3 and 15);
- exposes `MATCHER_VERSION`, pinned by a test so that a logic change without a version bump fails.

τ is read from a new `services/analytics/analytics.toml` through `analytics.config`; the matcher itself takes τ as an argument.

## User Stories

- As the `lint` command (feature 5), I call `normalize` and `containment` on each passage against its document's extracted text, and on failure I get the first mismatching token and the longest matched prefix, so I can print a hint the author can act on.
- As slice 1b's scorer, I pass an item's evidence passages and the top-10 chunk texts in rank order and get coverage@k, Hit@k at τ, the first-hit rank for MRR and best coverage@k, plus `MATCHER_VERSION` for `scorer_version`.
- As the owner comparing chunk sizes, I trust that bigger chunks do not score higher just because they hold more of the passage's words in a different order.
- As the chunker round-trip test (feature 5, Decision 13), I call coverage over the chunks that overlap a passage.

---

## Requirements

### Must-have

1. **Module and purity.** `services/analytics/src/analytics/matcher.py`. Standard library only (`unicodedata`, `re`, `dataclasses`). No file, network or environment access; no `rag` import. `import analytics.matcher` in a fresh subprocess leaves `rag` out of `sys.modules`.

2. **Constants.**
   - `N = 3` (the n-gram size). A code constant, not config: changing it changes what coverage means (decision 2 below).
   - `MATCHER_VERSION = "1"`. Bumped on any change to normalization, n-gram formation, coverage, hit or containment logic.

3. **`normalize(text: str) -> list[str]`**, in this order:
   1. `unicodedata.normalize("NFKC", text)`;
   2. `casefold()`, then NFKC again (casefold can produce non-NFKC output, for example on some ligatures and Greek forms);
   3. remove soft hyphens (U+00AD), which are invisible in rendered text;
   4. rejoin words hyphenated across a line break: a word character, a hyphen (`-`, U+2010 or U+2011), optional spaces or tabs, a newline, optional whitespace, then a word character, becomes the two word characters joined (`infor-\nmation` → `information`);
   5. tokens are the `\w+` runs (Unicode word characters, digits and `_`). Whitespace collapse and punctuation stripping follow from this: neither ever forms a token.

   An ordinary hyphen not followed by a line break splits (`well-known` → `well`, `known`).

4. **N-grams.**
   - `grams(tokens: Sequence[str]) -> frozenset[tuple[str, ...]]`: the set of contiguous `N`-token tuples. Fewer than `N` tokens gives an empty set.
   - `Passage`: a frozen dataclass built by `prepare_passage(text)`, holding the normalized `tokens` and the original `text`. Raises `ValueError` when it has fewer than `N` tokens (it could never be covered).
   - `Chunk`: a frozen dataclass built by `prepare_chunk(text)`, holding its `grams`. 3-grams are formed per chunk only; a 3-gram that would span the end of one chunk and the start of the next is never formed. An empty or short chunk has an empty set.
   - Callers prepare each chunk once and reuse it across passages and k values.

5. **`coverage(passage: Passage, chunks: Sequence[Chunk]) -> float`.** Let U be the union of the chunks' 3-gram sets. A passage position i is covered when it lies inside some passage 3-gram (positions j, j+1, j+2) that is in U. Coverage = covered positions / passage tokens. Stopwords are kept. Result is in [0.0, 1.0]; repeated tokens or 3-grams never push it above 1.0. An empty `chunks` gives 0.0.

6. **Ranked-list functions** (chunks in rank order, rank 1 first; `passages` is the item's flat evidence list, E2):
   - `coverage_at_k(passage, chunks, k) -> float`: coverage over `chunks[:k]`.
   - `best_coverage_at_k(passages, chunks, k) -> float`: the maximum of `coverage_at_k` over the passages. This is the per-item value 1b averages into mean coverage@k (decision 4).
   - `hit_at_k(passages, chunks, k, tau) -> bool`: `best_coverage_at_k(...) >= tau`.
   - `first_hit_rank(passages, chunks, tau) -> int | None`: the smallest k in `1..len(chunks)` with `hit_at_k` true, cumulative over ranks (PRD 7.1 MRR definition); `None` when no k hits.
   - `k <= 0` raises `ValueError`. A `k` beyond the list length uses the whole list; whether 1b reports such a k as N/A is 1b's job.
   - An empty `passages` raises `ValueError` (an `unanswerable` item must never reach scoring; 7.1 excludes them).
   - `tau` outside (0, 1] raises `ValueError`.

7. **Containment** (Decision 3, data for Decision 15's hint):
   - `containment(passage: Passage, doc_tokens: Sequence[str]) -> Containment`. `doc_tokens` is `normalize(document_text)`, computed once per document by the caller.
   - `Containment` is a frozen dataclass:
     - `occurrences: tuple[int, ...]`: every token index in `doc_tokens` where the full passage sequence starts, ascending. Empty means not contained.
     - `matched_prefix: int`: the length of the longest passage prefix found contiguously anywhere in the document (equal to the passage length when contained).
     - `prefix_at: int | None`: the document token index where that longest prefix starts (the first such index on ties); `None` when not even the first token occurs.
     - `expected: str | None`: the passage token at `matched_prefix` (the first mismatching token); `None` when contained.
     - `found: str | None`: the document token that stood there instead, or `None` when the prefix ran to the end of the document or the passage is contained.
     - `contained` property: `len(occurrences) > 0`.
   - Lint formats the hint. `show` (feature 6) maps occurrences to character spans itself; this module returns token indices only.

8. **Config** (`services/analytics/src/analytics/config.py`, file `services/analytics/analytics.toml`):
   - The committed file holds:
     ```toml
     [matcher]
     tau = 0.8
     ```
   - `load_config(path: Path) -> Config` reads it with `tomllib` and returns `Config(matcher=MatcherConfig(tau=float))`. Every problem is reported at once as a `SetupError` (exit 2 for any CLI that loads it): missing file, invalid TOML, missing `[matcher]` or `tau`, unknown keys (catches typos like `tua`), `tau` not a number (a bool is not a number), `tau` outside (0, 1].
   - `default_config_path()` returns `services/analytics/analytics.toml`, resolved from the package's source location (decision 5). Feature 5 adds a `[lint]` table to the same file and loader.
   - The matcher never calls the loader.

9. **Version pin test.** A test normalizes a fixed list of tricky inputs, computes coverages and containments over fixed fixtures, and hashes the results. A dict `PINNED = {"1": "<sha256>"}` in the test must hold that hash under the current `MATCHER_VERSION`. Changing behaviour without bumping the version fails the test; bumping it means adding a new entry. This is how "changes with any change to normalization or coverage logic" is enforced.

10. **Make.** The new tests run in the existing `make test-analytics` target. No new target.

### Nice-to-have

- `covered_mask(passage, chunks) -> tuple[bool, ...]` (per-token coverage) for debugging and for a future `show --chunks`. Same rule as requirement 5; `coverage` may be written on top of it.
- A short "Matcher" section in `services/analytics/README.md`: the normalization steps, the 3-gram rule and when to bump `MATCHER_VERSION`.

### Out of scope

- Recall@k and MRR aggregation across items, N/A handling for k beyond the list, the ranx parity check and score files (slice 1b).
- Tuning τ (slice 1b, Decision 11). It starts at 0.8.
- The 5-word leakage gate, passage length limits (15–80), type rules and the `lint` CLI (feature 5). The leakage gate will build on `normalize`.
- All-of evidence groups (rev 4, Decision 1). Rev 3 uses a flat `evidence` list where any one passage counts.
- Any I/O beyond the config loader, any `rag` import, and any change to `evals/leakage.py`.
- Stemming, stopword removal, fuzzy or embedding matching.
- Fixing PDF split words (`Cur rent`). Normalization cannot know they belong together; the NIST spike (10a) handles them.
- Character-offset mapping from tokens back to the original text (feature 6 if `show` needs it).

---

## Data Model

No database tables or migrations. One new committed config file, `services/analytics/analytics.toml` (requirement 8). The matcher's own types (`Passage`, `Chunk`, `Containment`) are in-memory frozen dataclasses.

## API Changes

No HTTP, gRPC, event or CLI changes. New Python API, imported by feature 5 and slice 1b:

```python
from analytics.matcher import (
    MATCHER_VERSION, N, normalize, grams,
    prepare_passage, prepare_chunk, coverage, coverage_at_k,
    best_coverage_at_k, hit_at_k, first_hit_rank, containment,
)
from analytics.config import load_config, default_config_path

tau = load_config(default_config_path()).matcher.tau

passages = [prepare_passage(e.text) for e in item.evidence]
chunks = [prepare_chunk(t) for t in retrieved_texts]          # rank order, k = 10
hits = {k: hit_at_k(passages, chunks, k, tau) for k in (1, 3, 5, 10)}
rank = first_hit_rank(passages, chunks, tau)                  # MRR = 1 / rank, or 0
cov5 = best_coverage_at_k(passages, chunks, 5)

doc_tokens = normalize(extracted_text)                        # once per document
c = containment(passages[0], doc_tokens)
if not c.contained:
    # lint's hint: f"not contained: matched {c.matched_prefix} tokens, expected {c.expected!r}, found {c.found!r}"
    ...
```

## UI Changes

None.

---

## Edge Cases

1. **Big chunk, same vocabulary.** A 2,000-character chunk holds the passage's words in other sentences. It scores below τ, because few or none of the passage's 3-grams occur in it. This is the case token-set coverage gets wrong.
2. **Passage split across two chunks.** The union scores 1.0 and each chunk alone scores below 1.0. 3-grams never cross a chunk boundary, so a boundary that leaves only 1–2 passage tokens on one side loses them unless overlap repeats them. Lint's round-trip test (Decision 13) accounts for this.
3. **Formatting noise.** Whitespace, line breaks, smart vs straight quotes, en and em dashes, `ﬁ` ligatures, full-width characters and case all give the same tokens.
4. **Hyphen at a line break.** `infor-\nmation` rejoins to `information`. The cost: a real compound broken at a line end (`well-\nknown`) becomes `wellknown`, and a passage where the author typed `well-known` on one line gives `well`, `known` and fails containment. Lint's hint shows it; the fix is to copy from `corpus text`, which keeps the newline. Not fixed in normalization.
5. **Code tokens.** `String::from` gives `string`, `from`; `Rc<T>` gives `rc`, `t`; `snake_case` stays one token because `\w` includes `_`.
6. **Non-ASCII letters.** Accented names and `ß` (casefolded to `ss`) tokenize the same way on both sides. The old ASCII-only `evals/leakage.py` tokenizer would drop them; this module does not import it.
7. **Repeated tokens or 3-grams** in a passage or chunk. Positions are counted once; coverage never exceeds 1.0.
8. **Passage under 3 tokens.** `prepare_passage` raises `ValueError`. Lint's 15-token minimum reports it first.
9. **Degenerate inputs.** An empty chunk list or empty chunk text gives coverage 0.0 and no hit. `k <= 0`, an empty `passages` list and τ outside (0, 1] raise `ValueError`. A k beyond the list uses the whole list.
10. **Several passages (any-one rule).** Hit@k is true when any one passage reaches τ; best coverage@k is the maximum over passages. Two passages each half-covered do not combine into a hit.
11. **Passage repeated in a document.** `containment` returns every occurrence; the caller decides whether that matters.
12. **Containment miss at the first token.** `matched_prefix = 0`, `prefix_at = None`, `expected` = the passage's first token, `found = None`.
13. **Config typo or out-of-range τ.** `SetupError` listing every problem, never a silent default.

---

## Testing Criteria

Proposed test-case list (section 0.4). The owner approves it before any test code is written. Tests are seen failing first and never weakened. All fixtures are small handmade strings; no network, no models, no `rag`.

### Normalization (`tests/test_normalize.py`)

- **M1** Whitespace, tabs, line breaks and case differences give identical token lists (edge 3).
- **M2** Quotes (`"` `“` `”` `'` `’`), dashes (`-` `–` `—`) and other punctuation never form tokens (edge 3).
- **M3** NFKC: `ﬁle` gives `file`; full-width `ＡＢＣ` gives `abc`; normalization is idempotent: `normalize(" ".join(normalize(x))) == normalize(x)` on Greek and ligature inputs.
- **M4** `infor-\nmation`, `infor-  \n  mation` and `infor‐\nmation` (U+2010) give `information`; `well-known` on one line gives `well`, `known`; a soft hyphen inside a word disappears (edge 4).
- **M5** `String::from`, `Rc<T>`, `snake_case`, `Straße` and an accented name tokenize as in edges 5 and 6.
- **M6** Empty and punctuation-only strings give `[]`.

### Coverage and ranked functions (`tests/test_matcher.py`)

- **M7** A passage verbatim inside one chunk: coverage 1.0.
- **M8** A passage split cleanly across two chunks: union coverage 1.0; each chunk alone below 1.0 (edge 2).
- **M9** **A long chunk with the passage's vocabulary in other sentences** (the passage's words reordered into different sentences, padded to about 2,000 characters) scores below 0.8 (edge 1).
- **M10** The same passage inside a 500- and a 2,000-character chunk: both 1.0 (chunk size alone changes nothing).
- **M11** 3-grams never cross chunks: two chunks whose concatenation would complete a passage 3-gram do not count it; a boundary leaving 1 passage token on one side gives exactly `(len - 1) / len` over the union, when that token is in no other matched 3-gram.
- **M12** Repeated tokens and 3-grams: coverage never above 1.0 (edge 7).
- **M13** `prepare_passage` with 0, 1 or 2 tokens raises `ValueError`; 3 tokens is accepted (edge 8).
- **M14** Empty chunk list and empty chunk text: coverage 0.0, no hit; `k = 0`, `k = -1`, empty `passages`, `tau = 0` and `tau = 1.5` raise `ValueError` (edge 9).
- **M15** Any-one rule: one passage at 1.0 and another at 0.0 gives a hit; two passages at 0.5 each with τ 0.8 give no hit (edge 10).
- **M16** `first_hit_rank` is cumulative: a passage split across ranks 2 and 4 gives rank 4; a passage at rank 1 gives 1; no hit gives `None`.
- **M17** k beyond the list length equals k = len.
- **M18** Determinism: repeated calls give equal results, and permuting chunks beyond rank k does not change results at k.
- **M19** `best_coverage_at_k` is the maximum over passages, not the mean.
- **M20** Hit at exactly τ: coverage equal to τ is a hit (`>=`), using a passage whose coverage is exactly 0.8 (10 tokens, 8 covered).

### Containment (`tests/test_containment.py`)

- **C1** A passage contained once: `occurrences == (start,)`, `matched_prefix == len`, `expected is None`.
- **C2** Contained twice: both start indices, ascending (edge 11).
- **C3** One wrong token in the middle: not contained; `matched_prefix`, `prefix_at`, `expected` and `found` point at the mismatch.
- **C4** **Scattered 3-grams:** a document holding every 3-gram of the passage, but not contiguously, gives coverage 1.0 against that document as one chunk and is still not contained (Decision 3).
- **C5** The first passage token is absent from the document: `matched_prefix == 0`, `prefix_at is None`, `found is None` (edge 12).
- **C6** The longest prefix runs off the end of the document: `found is None`, `expected` is the next passage token.
- **C7** Two partial matches of different lengths: the longer one is reported; on a tie, the earlier one.
- **C8** The `well-\nknown` case from edge 4: the document gives `wellknown`, a passage typed `well-known` is not contained, and the hint names `well` vs `wellknown`.

### Config (`tests/test_config.py`)

- **K1** The committed `analytics.toml` loads; `tau == 0.8`; `default_config_path()` points at it.
- **K2** A missing file, invalid TOML, missing `[matcher]`, missing `tau`, an unknown key, `tau = "0.8"`, `tau = true`, `tau = 0` and `tau = 1.01` each raise `SetupError`; a file with several of these lists them all (edge 13).
- **K3** `tau = 1` is accepted.

### Purity and version

- **P1** `import analytics.matcher` in a subprocess leaves `rag` out of `sys.modules`.
- **P2** The version pin test (requirement 9) passes with `PINNED["1"]`.

### Make

- **K4** `make test-analytics` runs all of the above green.

---

## Dependencies

- Feature 1: the `services/analytics` package, pytest setup, `SetupError` and the `make test-analytics` target.
- Python 3.13 standard library only (`tomllib`, `unicodedata`, `re`). No new packages.
- No change to `rag-service`, `evals/leakage.py`, protos, center or web.

## Decisions (Q&A 2026-12-17)

1. **Scope split.** Containment and its hint data live in the matcher (pure logic that depends on normalization). The 5-word leakage gate, length limits and type rules stay in feature 5, built on `normalize`.
2. **Config.** τ goes in `services/analytics/analytics.toml` under `[matcher]`, loaded by `analytics.config`; feature 5 adds `[lint]` there. `N = 3` stays a code constant, because changing it changes the meaning of coverage and must bump `MATCHER_VERSION`. The matcher takes τ as an argument and never reads the file.
3. **Out of scope** as listed above, accepted.
4. **Per-item coverage@k is the best passage's coverage**, consistent with E2's any-one rule. 1b averages it across items into mean coverage@k.

Agent defaults (owner may veto at plan or gate review):

5. **Config location at runtime.** `default_config_path()` resolves from the package's source location, which works for `uv run` in the repo. Slice 1b's image passes an explicit path. No environment-variable override until 1b needs one.
6. **Casefold sandwich.** NFKC, then casefold, then NFKC again, so the tokens are stable under repeated normalization.
7. **Soft hyphen removed, and the hyphen set** for line-break rejoining is `-`, U+2010 and U+2011. NFKC does not fold these, and PDFs use them.
8. **Version pinning by output hash** (requirement 9), so a logic change without a `MATCHER_VERSION` bump fails a test instead of relying on review.
