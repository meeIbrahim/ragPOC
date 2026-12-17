# analytics

Golden-set tools for the RAG eval (corpus manifest, matcher, golden schema, `lint`). Slice 1b
grows this package into the analytics service; it does not get a second package.

## Run

```
cd services/analytics
uv run analytics --help
uv run pytest            # or `make test-analytics` from the repo root
```

From the repo root: `uv run --project services/analytics analytics --help`.

Exit codes for every command: `0` success (warnings allowed), `1` problems found in the input,
`2` usage or setup error.

## Corpus commands

`evals/corpus-manifest.json` records every corpus document (`path`, `doc_hash`, `source_url`,
`license`, `title`, `text_sha256`) and the reference parser version. Its `corpus_hash` (SHA-256 of
the canonical content, never of the file bytes) identifies the corpus for eval runs.

```
uv run analytics corpus manifest            # write it; refuses to change an existing one
uv run analytics corpus manifest --update   # accept the change shown in the diff
uv run analytics corpus verify              # corpus bytes, parser and extraction match it?
uv run analytics corpus text kubernetes-pods.md   # the text exactly as the recipes extract it
```

- Paths default to `evals/corpus` and `evals/corpus-manifest.json` in the first folder above the
  current one that has `evals/corpus/`; `--corpus` and `--manifest` override them. With only
  `--corpus`, the manifest defaults to `corpus-manifest.json` next to that directory. The manifest
  must stay outside `evals/corpus/`, because `run_eval.py` ingests every file there.
- Problems and progress go to stderr; stdout carries only success lines, `corpus_hash` and the
  `corpus text` output. So the diff goes to stderr when `manifest` refuses a change, and to stdout
  when `--update` applies it.
- Title, source URL and licence come from the `File | Title | Source URL | Licence` table in
  `evals/corpus/README.md`. Every corpus file needs exactly one row.
- `--update` changes `corpus_hash`, so runs before and after it are not comparable. Use it only
  for a real corpus or parser change. A README-only edit shows up in `verify` as a warning and
  can wait.
- Copy golden evidence from `corpus text` output only, never from the raw file: PDF text differs
  from what a viewer shows.
- Code that only reads the manifest (slice 1b) imports `analytics.manifest` (`load_manifest`,
  `corpus_hash`, `Manifest.by_path`/`by_hash`), which never imports `rag`. `analytics.corpus`
  holds `verify_corpus` and the commands; it imports `rag` only lazily, inside extraction.
- `make test-analytics` runs `verify` against the committed manifest, so a `pypdf` bump or a
  corpus edit fails the suite until the manifest is updated on purpose.

## The `golden` dependency group

`rag-service` is an editable path dependency in the `golden` group, so lint and the manifest read
documents with the same extractor and chunker as the recipes. The group is a uv default group,
so a plain `uv run` keeps it installed.

- `--no-group golden` is only for image builds that have no `rag-service`. A command that needs
  the extractor then exits 2 with `reference extractor not installed: run uv sync --group golden`.
  A later plain `uv run` reinstalls the group.
- After a change to `services/rag-service/pyproject.toml`, run `uv lock` here too.
- Commands import `rag` lazily, after `analytics.extractor.require_reference_extractor()`.
  `import analytics` and `import analytics.cli` must never import `rag`, and the matcher stays pure.

## Reserved names

`rag-service` installs the top-level packages `rag`, `migration` and `generated`. Do not create
modules with those names under `analytics`.

## Matcher

`analytics.matcher` is the one place that decides whether text contains a golden passage. Lint
(feature 5) and the slice 1b scorer both use it. It is pure: standard library only, no `rag` import.

Normalization (`normalize`): NFKC, casefold, NFKC again, drop soft hyphens (U+00AD), rejoin words
hyphenated across a line break (`-`, U+2010, U+2011), then tokens are the `\w+` runs. An ordinary
hyphen splits (`well-known` gives `well`, `known`); a compound broken at a line end gives
`wellknown`, so copy passages from `analytics corpus text`.

Coverage: a passage position is covered when it lies inside a passage 3-gram that occurs in a
chunk. 3-grams are formed per chunk, never across a chunk boundary, and the passage is scored over
the union of the top-k chunks. A big chunk that only shares vocabulary scores below τ.
`containment` is stricter: the whole passage must appear contiguously in the document.

τ lives in `analytics.toml` (`[matcher] tau = 0.8`), loaded by `analytics.config`. `N = 3` is a code
constant.

Bump `MATCHER_VERSION` on any change to normalization, n-gram formation, coverage, hit or
containment logic, then add the new hash to `PINNED` in `tests/test_matcher_version.py` (the test
failure message prints it). Slice 1b folds the version into `scorer_version`.
