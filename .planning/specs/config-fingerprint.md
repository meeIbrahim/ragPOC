# Spec: Config fingerprint and `CHUNKER_VERSION`

**Created**: 2026-12-16
**Status**: done (merge 74167aa)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-recipe-contracts`, feature 4
**Source**: `docs/rag-eval-prd.md` rev 3.1: S2, S21, S22, section 6.5 (fingerprint rule, parser version string), section 10 row "Two recipes ingest the same document"; epic decisions 12 and 13
**Size**: S (about 1 day)

---

## Problem

Nothing identifies which index a recipe builds. The collection name is fixed in config (`pdf-fixed`), so changing the chunk size, the embedding model or the PDF parser leaves the name unchanged and mixes old and new chunks in one index. Two recipes pointed at the same collection would overwrite each other's points (C3). An eval score is also not traceable to the index that produced it (G4). Features 5, 6 and 8 and the golden set all need one stable identifier, computed the same way everywhere.

## Goal

- One pure function turns a recipe's index-level config into a 12-character hex fingerprint. The same inputs always give the same value, on any machine.
- Every input that changes the stored index changes the fingerprint. Query-time parameters do not (S22).
- A change to our parsing or chunking code that alters the chunks cannot pass the tests without a `CHUNKER_VERSION` bump.
- Today's default recipe is pinned to **`c988179ffe06`**. Feature 6's alias to the existing `pdf-fixed` collection depends on this value.
- The consumer and the server log their live fingerprint at startup.

Measured by: `make test` green with T1–T13 below, each seen failing before the code that makes it pass.

## User stories

- As the **developer of feature 6**, I want a pinned fingerprint for today's config, so that the `pdf-fixed` alias is created under the name the service will look up.
- As an **operator**, I want each process to log its fingerprint and inputs at startup, so that I can confirm the live value before the alias step.
- As someone **comparing two recipes**, I want different index configs to have different fingerprints, so that their indexes and scores never mix.
- As a **golden set author**, I want one canonical parser version string, so that the corpus manifest and the recipe agree on the extractor.
- As a **developer changing the chunker**, I want a failing test that tells me to bump `CHUNKER_VERSION`, so that I do not silently mix two chunkings in one index.

---

## Requirements

### Must have

**Versions**

1. `CHUNKER_VERSION = 1` (int) in `rag/ingest/chunking.py`. Its comment says what it covers: any change in **our** code that changes the chunks of some document, in `chunking.py` or `rag/adapters/parsers.py` (for example how PDF pages are joined). Library changes are covered by the parser version.
2. `pyproject.toml` pins `pypdf==6.16.2` and `langchain-text-splitters==1.1.2`, the versions already locked. `uv.lock` is refreshed; no resolved version changes.

**New module `rag/core/fingerprint.py`**

3. `parser_version() -> str` returns `pypdf==<v>;langchain-text-splitters==<v>`, in that order, read with `importlib.metadata`. Today: `pypdf==6.16.2;langchain-text-splitters==1.1.2`. This is the only definition of the string; the golden set imports it (its decision 5).
4. `fingerprint_inputs(rag: RagConfig) -> dict` returns exactly these 7 keys: `chunk_size`, `chunk_overlap`, `embedding_model`, `embedding_dim`, `query_instruction`, `chunker_version`, `parser_version`.
5. `config_fingerprint(rag: RagConfig) -> str` is the SHA-256 of the inputs' canonical JSON, cut to the first 12 lowercase hex characters. Canonical JSON means `json.dumps(inputs, sort_keys=True, separators=(",", ":"), ensure_ascii=True)`, encoded as ASCII.
6. Values are hashed exactly as the config reader returns them: no trimming and no case folding.
7. The functions read no environment variables, files or network. Installed package metadata is the only input besides the config.

**Startup log**

8. The server (after loading config) and the consumer (real mode only) log one `INFO` line with the fingerprint and all 7 inputs. It comes **before** the Qdrant and Ollama checks, so it is visible even when startup then fails. Stub mode does not log it, because the stub builds no index.

**Golden chunk test**

9. A committed golden file, `tests/golden/chunks.json`, holds the full chunk text of three fixed inputs (pdf, md, txt) run through `parser_for(name).parse(...)` and then `chunking.split(...)`. It records the `chunker_version` and `parser_version` it was made with. Each input yields at least 3 chunks, and the PDF has at least 2 pages, so overlap, heading splits and page joins are all exercised. Today's parser fixtures are too small (one chunk each), so new ones are added.
10. The test fails when the chunks differ from the golden file, or when the recorded versions differ from the current ones. The message names the fix: bump `CHUNKER_VERSION`, then regenerate.
11. A regeneration script (`uv run python tests/golden/update_chunks.py`) **refuses** to write when the chunks changed but both versions are the same as in the file.

**Rollout rule (documentation)**

12. A comment beside the two pins in `pyproject.toml` and the `CHUNKER_VERSION` comment both state the decision 13 rule: changing either one changes the fingerprint and so creates a new, empty index, including for `user`. Until slice 3's backfill exists, **do not bump for the default recipe** unless every user document is re-ingested by hand (create the new collection, re-ingest with `ingest_file --namespace user`, then switch). That tool arrives with feature 9.

### Nice to have

- None.

### Out of scope

- Using the fingerprint: registry file name (feature 5), collection names, alias and startup refusal (feature 6), `IndexStatus.fingerprint` (feature 8).
- Renaming `[rag].collection` to `collection_prefix` (feature 6, decision 9).
- A command that prints the fingerprint. Owner chose the startup log only (2026-12-16).
- The corpus manifest itself (golden set epic).
- Detecting new model weights behind an unchanged Ollama tag (edge case 5).
- Automated re-indexing after a bump (slice 3).

---

## Data model

None. No tables, collections or config keys change.

## API changes

No RPC, event or HTTP change. Python interface:

```python
# rag/core/fingerprint.py
def parser_version() -> str: ...
def fingerprint_inputs(rag: RagConfig) -> dict[str, int | str]: ...
def config_fingerprint(rag: RagConfig) -> str: ...
```

Canonical JSON for today's default recipe (one line, no trailing newline):

```json
{"chunk_overlap":150,"chunk_size":1000,"chunker_version":1,"embedding_dim":2560,"embedding_model":"qwen3-embedding:4b","parser_version":"pypdf==6.16.2;langchain-text-splitters==1.1.2","query_instruction":"Given a question, retrieve passages from documents that answer it"}
```

Fingerprint: `c988179ffe06`. It was computed on 2026-12-16 from `deploy/config.compose.toml` and the installed packages. The four `deploy/*.toml` files agree on every input.

| Change | Fingerprint |
|---|---|
| `chunk_size`, `chunk_overlap`, `embedding_model`, `embedding_dim`, `query_instruction` | changes |
| `CHUNKER_VERSION`, `pypdf` version, `langchain-text-splitters` version | changes |
| `top_k`, `min_score`, `llm_model`, `system_prompt`, `reasoning_effort`, `embed_batch_size`, timeouts, `collection` | unchanged |

## UI changes

None.

---

## Edge cases

1. **The alias was built for a different parser version.** It was not: `uv.lock` has had `pypdf` 6.16.2 since 2026-09-04, and `chunking.py` and `parsers.py` have not changed since 2026-10-23, when they were added. Version 1 therefore describes the existing `pdf-fixed` index.
2. **A lockfile refresh moves a parser version.** The exact pins prevent it. If a pin is edited, the pinned-fingerprint test and the golden test both fail.
3. **A transitive bump (`langchain-core`) changes chunks.** It is not in the version string. The golden test catches it and asks for a `CHUNKER_VERSION` bump.
4. **A parser bump that changes no chunks.** The fingerprint still changes. This is a deliberate false positive: three fixtures cannot prove that no document changed.
5. **The Ollama tag `qwen3-embedding:4b` is re-pulled with new weights.** The fingerprint does not change and vectors would mix. Known gap; PRD 6.5 fixes the input list to the model name. `embedding_dim` catches only a size change.
6. **`query_instruction` changes only queries, yet changes the fingerprint.** Decided in PRD 6.5. The cost is an unneeded re-index; the benefit is that an index is never queried with two instructions under one identity.
7. **Non-ASCII text in `query_instruction`.** `ensure_ascii=True` escapes it, so the bytes do not depend on locale or encoding. Two Unicode forms of the same text count as different.
8. **A parser package is missing at runtime.** `importlib.metadata` raises `PackageNotFoundError`. It is not caught, because the process could not parse or chunk without it.
9. **`embedding_dim = 0`.** The config reader allows it. The function still returns a value, and the existing dimension check then stops the process.
10. **12-character truncation.** 48 bits is ample for a handful of recipes. No collision handling.

---

## Testing criteria (Gate T list: needs owner approval before test code)

Every test is seen failing before the code that makes it pass (PRD section 0, item 4).

### Fingerprint (`tests/test_fingerprint.py`)

- **T1.** Pinned value: today's default config gives `c988179ffe06`, and its canonical JSON equals the literal above byte for byte.
- **T2.** Each of the 5 config inputs, changed alone, changes the fingerprint.
- **T3.** `CHUNKER_VERSION` and each parser package version, changed alone, change the fingerprint.
- **T4.** Every other `RagConfig` field, changed alone, leaves it unchanged. The test walks the dataclass fields, so a new field fails until someone classifies it as index-level or not.
- **T5.** Format: 12 lowercase hex characters. A non-ASCII `query_instruction` works and gives a fixed value.
- **T6.** Every `deploy/*.toml` and the repo's `config.toml` give the pinned value.
- **T7.** Two recipes that differ only in `chunk_size` get different fingerprints (section 10 row "Two recipes ingest the same document", this feature's half).

### Versions

- **T8.** `parser_version()` equals `pypdf==6.16.2;langchain-text-splitters==1.1.2`.
- **T9.** `pyproject.toml` pins both packages with `==`, and the pins match the installed versions.

### Golden chunks (`tests/test_chunk_golden.py`)

- **T10.** Parsing and splitting the three inputs reproduces `chunks.json`, and its recorded versions are current. Guards: at least 3 chunks per input, and at least 2 PDF pages.
- **T11.** The regeneration script refuses when chunks changed under unchanged versions, and leaves the file untouched. It writes when either version changed.

### Startup log

- **T12.** The server and the real-mode consumer log the fingerprint and all 7 inputs, also when the collection check then fails. Stub mode does not log it.

### Build

- **T13.** `make test` green.

## Dependencies

- None blocking. It touches none of feature 2's files.
- Blocks: feature 5 (DB file name), feature 6 (collection names, alias), feature 8 (`IndexStatus.fingerprint`), and the golden set's corpus manifest (`parser_version()`).

## Agent defaults (open for veto)

- **A1.** Module `rag/core/fingerprint.py`; `CHUNKER_VERSION` stays beside the code it versions.
- **A2.** JSON keys `chunker_version` and `parser_version`, and an integer version. The pinned value depends on both choices.
- **A3.** The golden file stores full chunk text, not hashes, so a diff shows what changed.
- **A4.** The golden test uses its own small chunk size and overlap, not the production 1000/150, to keep the fixtures short.
- **A5.** `CHUNKER_VERSION` also covers our parser code, since no other input would change when that code does.

## To verify at build time

- Nothing open. Resolved while planning (2026-12-16): the repo's `config.toml`, loaded through the config reader, has the same index inputs as the `deploy/` configs. T6 keeps it that way.

---

## Gate 1 checklist

**Completeness**
- [x] Problem is clearly stated
- [x] Goal is specific and measurable
- [x] At least one user story (5)
- [x] Requirements split into must-have, nice-to-have (none) and out of scope
- [x] Out of scope section exists

**Data model**: not applicable.

**API design**: no endpoints; Python interface and exact serialized example included.

**Quality**
- [x] Edge cases listed (10)
- [x] Testing criteria for the happy path (T1, T8, T10, T12)
- [x] Testing criteria for edge cases (T3, T4, T5, T9, T11)
- [x] Dependencies listed
