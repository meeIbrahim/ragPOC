# Spec: corpus-manifest

**Created**: 2026-12-17
**Status**: draft (Gate 1 passed; test-case list awaits owner approval)
**Author**: Muhammad Ibrahim
**Epic**: rag-eval-golden-set (feature 2)
**Size**: S (1–1.25 d)
**PRD**: `docs/rag-eval-prd.md` rev 3.1 (6.5 parser version string, 6.6 corpus manifest, section 11 "Golden set", 0.4, 0.7)
**Depends on**: feature 1 `analytics-scaffold` (done, merged in `ef1da28`)
**Blocks**: feature 5 (`lint` verifies the corpus first), feature 6 (authors copy evidence from `corpus text`); slice 1b reads the committed manifest
**Carries epic decisions**: 5, 7, 16, 20

---

## Problem

Golden evidence must match the documents exactly as the recipes read them, and a 1b run must be tied to the exact corpus and extractor it used. Today nothing records which bytes, which extracted text or which `pypdf` version the eval corpus means. The README's `Source` column mixes title, date and URL in free text, so title and URL cannot be read reliably. Authors also have no way to see a document's extracted text, so evidence copied from the raw file (PDF especially) will fail lint.

## Goal

`uv run analytics corpus manifest` writes `evals/corpus-manifest.json` with `path`, `doc_hash`, `source_url`, `license`, `title` and `text_sha256` for each of the 4 corpus documents, plus the reference parser version. `corpus verify` exits 0 on the committed manifest and 1 on any byte, parser or extraction drift. `corpus text PATH` prints a document's extracted text byte for byte. `corpus_hash` is computable from the manifest without `rag` installed, so slice 1b can use it. The manifest is committed.

## User Stories

- As the golden-set author, I run `analytics corpus text kubernetes-pods.md` and copy evidence from exactly the text the recipe chunks, so lint does not reject a passage because of PDF or encoding differences.
- As the author running lint (feature 5), lint stops before checking items when the corpus or `pypdf` changed since the manifest, so I never chase item failures caused by drift.
- As the developer of slice 1b, I load `evals/corpus-manifest.json` without `rag`, get every document's `path` and `doc_hash` for ingestion, and use `corpus_hash` as the run's `corpus_hash`.
- As the owner, I cannot silently change `corpus_hash`: a manifest that would differ is refused unless I pass `--update`, and I see which documents changed.

---

## Requirements

### Must-have

1. **README table restructure (Decision 20).** The table in `evals/corpus/README.md` becomes `File | Title | Source URL | Licence`, one row per corpus file. This is the only change under `evals/corpus/`. The intro text and the Notes stay. Proposed rows (owner reviews the exact wording in the hunk):

   | File | Title | Source URL | Licence |
   |---|---|---|---|
   | `nist-csf-2.0.pdf` | The NIST Cybersecurity Framework (CSF) 2.0, NIST CSWP 29, 2024-02-26 | https://nvlpubs.nist.gov/nistpubs/CSWP/NIST.CSWP.29.pdf | US Government work, public domain in the US |
   | `jekyll-and-hyde.txt` | The Strange Case of Dr Jekyll and Mr Hyde, Robert Louis Stevenson, Project Gutenberg eBook #43 | https://www.gutenberg.org/ebooks/43 | Public domain in the US; Project Gutenberg licence text kept in the file |
   | `rust-ownership.md` | The Rust Programming Language, 4.1 What Is Ownership? | https://github.com/rust-lang/book/blob/main/src/ch04-01-what-is-ownership.md | MIT or Apache-2.0 |
   | `kubernetes-pods.md` | Kubernetes documentation: Pods | https://github.com/kubernetes/website/blob/main/content/en/docs/concepts/workloads/pods/_index.md | CC BY 4.0, © The Kubernetes Authors |

2. **README table parser** (pure, no `rag`). It finds the first table whose header cells are exactly `File`, `Title`, `Source URL`, `Licence`. File cells may be wrapped in backticks, which are stripped. Other cells are stored verbatim after trimming. The README's `Licence` maps to the manifest's `license` (PRD spelling). Problems, all reported together:
   - no such table, or a missing or non-UTF-8 README: "README table not found, expected `File | Title | Source URL | Licence`";
   - a file in two rows;
   - a row with an empty cell;
   - a `Source URL` that does not start with `http://` or `https://`.

3. **Corpus file rule.** A corpus document is a regular file directly inside the corpus directory, not `README.md` and not a dotfile. This is the same rule as `evals/run_eval.py`'s `corpus_files()`. Subdirectories are ignored. `path` is the bare file name (decision 1).

4. **Manifest model** (`analytics` module with no `rag` import, usable by 1b):
   - Shape: `{"parser_version": str, "documents": [{"path", "doc_hash", "source_url", "license", "title", "text_sha256"}]}`. All values are strings. `doc_hash` and `text_sha256` are 64 lowercase hex characters. `path` has no `/`. Paths are unique.
   - Strict loader: unknown or missing fields, wrong types, bad hex, duplicate paths and duplicate JSON keys (`object_pairs_hook`) all make the manifest malformed. Every reading command exits 2 with every problem listed.
   - Also malformed (review round 1): a `path` that `corpus_files` could never yield (empty, `README.md`, a leading `.`, `..`, `/` or `\`); two documents with the same `doc_hash` (the index and golden evidence are keyed by hash, so the lookup would be ambiguous); a manifest path that is a directory, unreadable or not UTF-8. All exit 2, never a traceback.
   - Documents are sorted by `path` whenever a `Manifest` is constructed by the loader or by `build_manifest` (a constructor function, not `__post_init__`), so a hand-reordered file is the same content. "Same content" is then frozen-dataclass equality (`old == new`), never a layout comparison. `Manifest.by_path()` and `Manifest.by_hash()` give lookups for features 5, 6 and 1b.
   - The file is written pretty: `json.dumps(..., indent=2, sort_keys=True, ensure_ascii=True)` plus `"\n"`, with documents sorted by `path`. The write is atomic (a temp file in the same directory, then `os.replace`), so a crash leaves the old file.
   - `corpus_hash(manifest)` = SHA-256 hex of the canonical form: documents sorted by `path`, then `json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=True)`. These are the same rules as `rag.core.fingerprint.canonical_json`, reimplemented here because 1b's image has no `rag`. The hash never comes from file bytes (decision 3).

5. **Extraction** goes through the reference extractor only. The command calls `require_reference_extractor()` first, then lazily `rag.adapters.parsers.parser_for(name).parse(bytes)`. `parser_version` comes from `rag.core.fingerprint.parser_version()` (imported, not reimplemented). `text_sha256` = SHA-256 of the extracted text encoded as UTF-8. The empty-text rule matches the ingest service: `not text.strip()` → `EMPTY_TEXT`.
   - One helper `text_bytes(text)` does the UTF-8 encoding for both `text_sha256` and `corpus text` output. Text that cannot be encoded (a lone surrogate from an odd PDF) is `CORRUPT_FILE` (review round 1).
   - A corpus file that cannot be read (`OSError`) is a per-file problem (exit 1). A missing parser package (`PackageNotFoundError` from `parser_version()`) is a setup error (exit 2). No command ends in a traceback.

6. **`analytics corpus manifest [--update] [--corpus DIR] [--manifest FILE]`**
   - Order (review round 1, so exit 2 always wins): golden-group guard, read the parser version, path resolution, documents-present check, load the existing manifest (if any), then README and extraction. Every exit-2 condition is found before the slow extraction starts.
   - Without the golden group it exits 2 with "run `uv sync --group golden`".
   - A corpus with no documents (only `README.md`) exits 2 (a `SetupError`, not a problem line).
   - It extracts every document, with one progress line per document on stderr (`[2/4] kubernetes-pods.md`).
   - Input problems are reported together, then it exits 1 and writes nothing:
     - README problems (requirement 2);
     - a corpus file with no row, or a row with no corpus file (decision 5);
     - `UNSUPPORTED_TYPE`, `CORRUPT_FILE` or `EMPTY_TEXT` per file, as `notes.docx: UNSUPPORTED_TYPE` (decision 4);
     - two files with identical bytes: "b.md: same bytes as a.md" (review round 1).
   - When a manifest already exists (decision 7):
     - **Same content:** print "manifest unchanged" and `corpus_hash: <hex>`, exit 0, leave the file untouched.
     - **Differs, no `--update`:** print the diff and "manifest differs, rerun with --update (changes corpus_hash and invalidates golden versions tied to the old one)", exit 1, write nothing.
     - **Differs, with `--update`:** print the diff, write the file, exit 0.
     - **Malformed:** exit 2 without `--update`. With `--update`, replace it and print "replaced malformed manifest".
   - Diff format: one line per document, `added X`, `removed X` or `changed X: doc_hash, text_sha256` (field names only, sorted; README-only edits show as `changed X: title` and still change `corpus_hash`). Add `parser_version: <old> -> <new>` when it changed. The last line is `corpus_hash: <old> -> <new>`.
   - With no existing manifest: write it, print "wrote <path> (N documents)" and `corpus_hash: <hex>`, exit 0.

7. **`analytics corpus verify [--corpus DIR] [--manifest FILE]`**
   - Exits 2 when: the manifest is missing; the manifest is malformed; the golden group is not installed. These are checked before any extraction.
   - The logic is a pure-result function `verify_corpus(paths, progress) -> VerifyResult(problems, warnings, texts_by_path)`; `cmd_verify` only formats it. Feature 5 (`lint`) calls it and reuses `texts_by_path`, so each document is extracted once per run (review round 1).
   - Re-extracts every document (progress on stderr) and reports every problem, then exits 1. Problems:
     - file bytes differ: path, expected and actual `doc_hash`;
     - a manifest entry whose file is gone;
     - the installed parser version differs: both strings;
     - a corpus file not in the manifest ("not in manifest, run_eval would ingest it");
     - a document that no longer extracts: its reason;
     - `text_sha256` differs while both `doc_hash` and the parser version match: "extraction not deterministic", a separate message. When `doc_hash` or the parser version differs, the text difference is expected and only that cause is reported.
   - README drift (decision 8) is a warning, not an error: "README differs from manifest for X: title (manifest wins; --update changes corpus_hash)". A missing or broken README is also only a warning here.
   - On success: "corpus ok (N documents)" and `corpus_hash: <hex>`, exit 0.

8. **`analytics corpus text PATH [--corpus DIR] [--manifest FILE]`** (decision 6)
   - PATH is either the manifest name (`kubernetes-pods.md`) or a path to a file directly inside the corpus directory (`evals/corpus/kubernetes-pods.md`). Both resolve to the same entry. A PATH with no path separator is a manifest name; otherwise it is resolved (`Path.resolve()`) and must have the resolved corpus directory as its parent.
   - The check and the output use one read and one extraction: the text that passed the check is the text printed.
   - A closed pipe (`corpus text X | head`) ends quietly with exit 0 and no traceback: the reader chose to stop.
   - Checked in this order: unsupported extension → exit 2 (even though such a PATH is also not in the manifest); then a PATH not in the manifest, including one outside the corpus directory or in a subdirectory, exits 1.
   - Missing or malformed manifest, or no golden group: exit 2.
   - Before printing, it checks this document only: `doc_hash`, the installed `parser_version` and the fresh `text_sha256` must match the manifest. On a mismatch it exits 1 with the same message `verify` gives and prints no text.
   - On success it writes the text to `sys.stdout.buffer` as UTF-8, exactly as extracted, with no added newline, header or decoration. Exit 0.

9. **Path defaults** (decision 2). With no `--corpus` or `--manifest`, walk up from the current directory to the first ancestor that contains `evals/corpus/`, and use `evals/corpus` and `evals/corpus-manifest.json` under it. If no ancestor has it, exit 2 with "corpus not found, pass --corpus". A `--corpus` that is not a directory exits 2. A `--manifest` inside the corpus directory (compared after `Path.resolve()`) exits 2 ("manifest must be outside the corpus directory; run_eval would ingest it", Decision 7). A `--manifest` whose parent directory does not exist exits 2. Features 5 and 6 reuse the same locator.

10. **Exit-code precedence.** When both happen, a setup error (2) wins over input problems (1). Every problem goes to stderr. Only the `corpus_hash` line, success lines and `corpus text` output go to stdout.

11. **Committed artifact.** Run `manifest` on the real corpus and commit `evals/corpus-manifest.json` together with the README table change.

### Nice-to-have

- `services/analytics/README.md` documents the three commands and when to use `--update`.
- `verify` prints the time each document's extraction took, when it is over 2 s (the NIST PDF), to stderr.

### Out of scope

- `lint`, the matcher, the golden schema and `show` (features 3–6).
- The 1b ingestion driver or run store. 1b only imports the manifest loader and `corpus_hash`.
- Checking files against `[rag.consumer].max_file_bytes` (10 MiB, per recipe config). NIST is 1.5 MB. 1b reports an oversize file through `IndexStatus`.
- Changes to corpus files, `evals/questions.jsonl`, `evals/leakage.py`, `evals/run_eval.py`, `rag-service`, protos, center or web.
- Layout checks of the manifest file (decision 3).
- Recursion into subdirectories of `evals/corpus/`.

---

## Data Model

No database. One new committed file, `evals/corpus-manifest.json` (example values shortened):

```json
{
  "documents": [
    {
      "doc_hash": "3f2a…",
      "license": "US Government work, public domain in the US",
      "path": "nist-csf-2.0.pdf",
      "source_url": "https://nvlpubs.nist.gov/nistpubs/CSWP/NIST.CSWP.29.pdf",
      "text_sha256": "9b1c…",
      "title": "The NIST Cybersecurity Framework (CSF) 2.0, NIST CSWP 29, 2024-02-26"
    }
  ],
  "parser_version": "pypdf==X;langchain-text-splitters==Y"
}
```

`corpus_hash` and the golden version are computed, never stored (Decision 7).

## API Changes

No HTTP or gRPC. CLI only:

```
$ uv run analytics corpus manifest
[1/4] jekyll-and-hyde.txt
...
wrote /…/evals/corpus-manifest.json (4 documents)
corpus_hash: 5e0d…

$ uv run analytics corpus manifest          # after a corpus file changed
changed rust-ownership.md: doc_hash, text_sha256
corpus_hash: 5e0d… -> a71c…
manifest differs, rerun with --update (changes corpus_hash and invalidates golden versions tied to the old one)
(exit 1)

$ uv run analytics corpus verify
corpus ok (4 documents)
corpus_hash: 5e0d…

$ uv run analytics corpus text kubernetes-pods.md > /tmp/k8s.txt     # raw extracted text
```

Python surface for later features and 1b (names settled in the plan): `load_manifest(path)`, `corpus_hash(manifest)`, `find_eval_root(start)`.

## UI Changes

None.

---

## Edge Cases

1. **The golden group is missing** (1b image, `--no-group golden`). `manifest`, `verify` and `text` exit 2 with the `uv sync --group golden` message. `load_manifest` and `corpus_hash` still work without `rag`.
2. **A `pypdf` or `langchain-text-splitters` bump.** `verify` and `text` exit 1, showing both parser version strings. `manifest` without `--update` shows `parser_version: old -> new` and any `text_sha256` changes, then exits 1.
3. **Non-deterministic extraction** (same parser version, different text). `verify` reports "extraction not deterministic", separate from byte drift.
4. **Manifest edited by hand.** A reformat changes nothing: `corpus_hash` is unchanged and `manifest` reports "unchanged". A value edit shows up as a diff or a `verify` failure. A duplicate key or unknown field makes the manifest malformed (exit 2).
5. **A file in the corpus that cannot be ingested** (`.docx`, a corrupt PDF, an empty `.txt`): `manifest` exits 1 and names the reason. The file never reaches a run.
6. **A rename** (`k8s.md` was `kubernetes-pods.md`, but the README was not updated). `manifest` reports both the file without a row and the row without a file, then exits 1.
7. **A README typo fixed after freeze.** `verify` only warns. The owner decides whether `--update` is worth changing `corpus_hash`.
8. **A dotfile or subdirectory in `evals/corpus/`** (`.DS_Store`, `drafts/`) is ignored by all three commands, as by `run_eval.py`.
9. **A crash or Ctrl-C during `manifest --update`.** The atomic write leaves the old or the new file, never a partial one.
10. **`corpus text` with a PATH outside the corpus** (`../questions.jsonl`) or in a subdirectory exits 1 "not in manifest". A `.docx` PATH exits 2.
11. **Run from `services/analytics`, the repo root or `evals/`:** the same files are found. Run from outside the repo with no flags: exit 2 "corpus not found, pass --corpus".
12. **`--manifest` pointed inside the corpus directory:** exit 2 before anything is written.

---

## Testing Criteria

Proposed test-case list (section 0.4). The owner approves it before any test code is written. Tests are seen failing first and never weakened. Fixtures build small corpora in `tmp_path` with `.md` and `.txt` files and a tiny PDF made with `pypdf`'s writer. A corrupt PDF is non-PDF bytes with a `.pdf` name.

### Happy path

- **C1** `manifest` on a tmp corpus of 2 files writes a manifest with correct `doc_hash` (SHA-256 of the bytes), `text_sha256`, README fields and `parser_version == rag.core.fingerprint.parser_version()`. Exit 0, and `corpus_hash` is printed.
- **C2** The written file is pretty (indent 2, sorted keys, trailing newline), with documents sorted by `path`. A second `manifest` run prints "manifest unchanged", exits 0 and leaves the file's bytes, `st_mtime_ns` and `st_ino` unchanged (`os.replace` would change the inode).
- **C3** `verify` on a fresh manifest exits 0 with "corpus ok (2 documents)".
- **C4** `text` on a `.md` prints bytes equal to the file decoded with `utf-8-sig`. On the PDF it prints exactly what `parser_for(...).parse` returns. No trailing newline is added.
- **C5** `text` accepts both `name.md` and `<corpus>/name.md`.
- **C6** Real corpus: `verify` against the committed `evals/corpus-manifest.json` exits 0. This runs in `make test-analytics`.
- **C7** The README parser reads the real restructured `evals/corpus/README.md` into 4 rows, with backticks stripped from file names.

### Hash and loader

- **H1** `corpus_hash` is unchanged when the file is re-indented, its keys are reordered or its documents are reordered. The document-order case builds `Manifest` objects directly (not through the loader), so it tests `canonical_json`'s own sort.
- **H2** `corpus_hash` changes when any one field value of any document changes, or when `parser_version` changes.
- **H3** `corpus_hash` equals SHA-256 of a hand-built canonical string for a 1-document manifest (pins the canonical rules).
- **H4** The loader rejects, each listed: an unknown field, a missing field, a non-string value, uppercase or short hex, `path` containing `/`, a duplicate path, a duplicate JSON key. Every problem is reported in one call.
- **H5** `import analytics` plus the manifest module, in a subprocess, leaves `rag` out of `sys.modules`.

### Edge cases: `manifest`

- **E1** CLI: a corpus with only `README.md` exits 2, and no manifest is written.
- **E2** A corpus file without a README row, plus a row without a file: both are listed, exit 1, and no file is written.
- **E3** README problems are reported together: a duplicate row, an empty cell, a non-http `Source URL`. Exit 1.
- **E4** A missing README, or no table with the exact header: exit 1 with "README table not found…".
- **E5** `notes.docx` → `UNSUPPORTED_TYPE`, a corrupt `.pdf` → `CORRUPT_FILE`, a whitespace-only `.txt` → `EMPTY_TEXT`. All three are listed, exit 1, nothing written.
- **E6** An existing manifest and a changed corpus file, no `--update`: the diff shows `changed X: doc_hash, text_sha256` and the `corpus_hash: old -> new` line, then exit 1 with the file unchanged.
- **E6b** README-only change (a title edited) with an existing manifest, no `--update`: `changed X: title`, `corpus_hash` changes, exit 1, file unchanged.
- **E7** The same with `--update`: the same diff, the file is rewritten and exit 0.
- **E8** A file added and a file removed show `added X` and `removed Y`. A different `parser_version` shows the `parser_version: old -> new` line (parser version monkeypatched).
- **E9** A malformed existing manifest: exit 2 without `--update`. With `--update`, it is replaced and "replaced malformed manifest" is printed.
- **E10** A dotfile and a subdirectory in the corpus are ignored.
- **E11** Golden group missing (`find_spec("rag")` patched to `None`): `manifest`, `verify` and `text` each exit 2 with the `uv sync --group golden` message.
- **E12** An interrupted write: with `os.replace` patched to raise, the old manifest is intact and no temp file is left behind.

### Edge cases: `verify`

- **V1** A missing manifest exits 2. A malformed manifest exits 2.
- **V2** A changed file byte: exit 1 with path, expected and actual hash, and no "extraction not deterministic" line.
- **V3** A manifest entry whose file was deleted: exit 1.
- **V4** A corpus file not in the manifest: exit 1 with "run_eval would ingest it".
- **V5** A different parser version (monkeypatched): exit 1 with both strings.
- **V5b** A different parser version and different extracted text (both monkeypatched): the parser-version message is present and "extraction not deterministic" is absent.
- **V6** The same parser version but different extracted text (extractor monkeypatched): exit 1 with "extraction not deterministic", and no byte-drift message.
- **V7** README title changed after the manifest was written: a warning on stderr, exit 0. README deleted: a warning, exit 0.
- **V8** Several problems at once are all listed, and the exit code is 1.

### Edge cases: `text`

- **T1** A PATH not in the manifest, a PATH outside the corpus (`../x.md`) and a PATH in a subdirectory each exit 1.
- **T2** A `.docx` PATH exits 2.
- **T3** The document's bytes changed since the manifest: exit 1 with the `verify` message, and stdout is empty.
- **T4** A different parser version: exit 1, and stdout is empty.

### Paths

- **P1** With no flags, run from `<root>/services/analytics` and from `<root>`: both resolve `<root>/evals/corpus` and `<root>/evals/corpus-manifest.json`.
- **P2** No ancestor has `evals/corpus/` and no flags are given: exit 2 with "corpus not found, pass --corpus".
- **P3** `--corpus` is not a directory: exit 2. `--manifest` points inside the corpus directory: exit 2.

### Added at gate review, round 1

- **R1** CLI: E2 (file without row) and E5 (unextractable file) each exit 1, no manifest is created, and a pre-existing manifest stays byte-identical.
- **R2** Precedence: a malformed existing manifest (no `--update`) plus a file without a README row exits 2. `verify` with a missing manifest plus a changed corpus file exits 2.
- **R3** The loader rejects each bad `path` (empty, `README.md`, `.x`, `..`, `a/b`, `a\b`) and a duplicate `doc_hash`.
- **R4** `manifest` on a corpus with two byte-identical files exits 1 with "same bytes as".
- **R5** A manifest path that is a directory, or a non-UTF-8 file, exits 2 with no traceback.
- **R6** `extract` patched to return `"\ud800"`: `manifest` reports `CORRUPT_FILE` (exit 1), and `text` exits 1 with no traceback.
- **R7** `parser_version()` patched to raise `PackageNotFoundError`: each command exits 2.
- **R8** `text` with stdout raising `BrokenPipeError`: no traceback.
- **R9** `text` reads and extracts once (count calls to the patched `extract`).
- **R10** `--manifest` whose parent directory is missing exits 2. `text` with a PATH that is a symlink to a file outside the corpus exits 1.
- **R11** `Manifest.by_path()` and `by_hash()` return the right documents.
- **R12** CLI: a manifest file with its `documents` array hand-reordered → `manifest` prints "manifest unchanged", exit 0, file untouched (round 2).

### Make

- **K1** `make test-analytics` runs all of the above green, C6 included.

---

## Dependencies

- Feature 1: the `services/analytics` package, the CLI `corpus` group, the 0/1/2 exit codes, `SetupError`, and `require_reference_extractor()`.
- `rag.adapters.parsers.parser_for`, `rag.ingest.errors.PermanentError` (`.reason`) and `rag.core.fingerprint.parser_version()`, through the `golden` dependency group. No change to `rag-service`.
- `evals/run_eval.py`'s `corpus_files()` rule, mirrored but not imported.
- The `pypdf` writer, already installed via `rag-service`, for the test PDF fixture.

## Decisions (Q&A 2026-12-17)

1. **`path` form.** Relative to the corpus directory, top-level file names only. Subdirectories are ignored, as in `run_eval.py`. Reason: slice 1b mounts `evals/corpus` read-only in a container.
2. **Default locations.** `--corpus` and `--manifest` flags. With no flag, walk up from the current directory to the first ancestor that contains `evals/corpus/`. None found → exit 2. Features 5 and 6 reuse this.
3. **Layout and `corpus_hash`.** The file is pretty. `corpus_hash` is computed from parsed content re-serialized canonically, never from file bytes. `verify` does not check layout. Malformed manifest → exit 2.
4. **Unextractable files.** `UNSUPPORTED_TYPE`, `CORRUPT_FILE` and `EMPTY_TEXT` are input problems: all are listed, exit 1, nothing is written.
5. **README and corpus match both ways.** A file without a row, a row without a file, a duplicate row, an empty cell, or a missing table → exit 1, nothing written.
6. **`corpus text` checks one document.** `doc_hash`, `parser_version` and `text_sha256` must match before printing; otherwise exit 1 with the `verify` message. PATH may be the name or a path inside the corpus directory.
7. **Existing manifest and `--update`.** Unchanged → exit 0, file untouched. Differs without `--update` → diff, exit 1. With `--update` → diff, write, exit 0. The diff names fields, not values. Malformed: exit 2, or replaced with `--update`.
8. **README drift in `verify`** is a warning (exit 0). The manifest wins, and `--update` is the owner's choice because it changes `corpus_hash`.

Added at gate review round 1 (owner to confirm): duplicate `doc_hash` is an error; impossible `path` values are malformed; unencodable text is `CORRUPT_FILE`; `verify_corpus` returns a result object reused by `lint`; the `manifest` check order is fixed so exit 2 always wins.

Added while writing (owner to confirm at review):
- A `Source URL` must start with `http://` or `https://` (requirement 2).
- `--manifest` inside the corpus directory exits 2 (requirement 9).
- Exit 2 wins over exit 1 (requirement 10).
- The rust and kubernetes source URLs become file-level `blob/main` links instead of "repo + path" (requirement 1).
