# Spec: analytics-scaffold

**Created**: 2026-12-17
**Status**: done (merge ef1da28)
**Author**: Muhammad Ibrahim
**Epic**: rag-eval-golden-set (feature 1)
**Size**: S (0.5–1 d)
**PRD**: `docs/rag-eval-prd.md` rev 3.1 (section 11 "Golden set", 0.4, 0.7)
**Depends on**: none
**Blocks**: features 2, 3 and 4 of `rag-eval-golden-set`; slice 1b extends this package

---

## Problem

The golden-set tools (manifest, matcher, schema, `lint`) need a home. The epic decided they live in `services/analytics`, the package slice 1b later grows into the analytics service, but that package does not exist yet. Without one shared scaffold, features 2, 3 and 4 would each guess the layout, the CLI shape and how to reach the reference extractor in `rag-service`, and they run in parallel.

## Goal

`services/analytics` exists as a uv project on Python 3.13 with package `analytics`, an `analytics` CLI entry point, pytest, and a `golden` dependency group that installs `rag-service` as a path dependency. From a fresh clone, `cd services/analytics && uv run analytics --help` exits 0, `make test-analytics` runs green, and a test proves `rag.adapters.parsers`, `rag.ingest.chunking` and `rag.core.fingerprint.parser_version()` import from the analytics environment. Nothing else: no store, gRPC, HTTP, Dockerfile or compose service.

## User Stories

- As the developer of features 2, 3 and 4, I add a module under `analytics/` and a subcommand under the CLI without deciding layout, entry point, exit-code convention or test setup again.
- As the author running lint later, I run `uv run analytics ...` in `services/analytics` with no extra flags, and the reference extractor is there.
- As the developer of slice 1b, I build a runtime image without `rag-service` by excluding one dependency group, and only the commands that need the extractor stop working, with a clear message.

---

## Requirements

### Must-have

1. **Project layout**, mirroring `services/rag-service`:
   ```
   services/analytics/
   ├── pyproject.toml
   ├── uv.lock               (committed)
   ├── .python-version       (3.13)
   ├── README.md             (short: purpose, how to run, the golden group)
   ├── src/analytics/
   │   ├── __init__.py
   │   ├── __main__.py       (python -m analytics → cli.main)
   │   ├── cli.py
   │   └── extractor.py      (the golden-group guard, see 4)
   └── tests/
       ├── test_cli.py
       └── test_extractor.py
   ```
2. **pyproject.toml**: `name = "analytics"`, `requires-python = ">=3.13"`, build backend hatchling with `packages = ["src/analytics"]`, `[project.scripts] analytics = "analytics.cli:main"`. No runtime dependencies in v1 of the scaffold.
   - `[dependency-groups]`: `dev = ["pytest>=8.4.2"]`; `golden = ["rag-service"]` with `[tool.uv.sources] rag-service = { path = "../rag-service", editable = true }`.
   - `[tool.uv] default-groups = ["dev", "golden"]` (decided 2026-12-17). Plain `uv run` syncs the venv exactly and would otherwise uninstall the golden group. Slice 1b's image opts out with `--no-group golden`.
   - `[tool.pytest.ini_options]`: `testpaths = ["tests"]`.
3. **CLI** with stdlib `argparse` (decided 2026-12-17; no new dependency, full control of exit codes).
   - `main(argv: list[str] | None = None) -> int` builds the parser and returns the exit code; the script entry wraps it in `sys.exit`. Tests call `main([...])` directly.
   - Exit-code contract for every later command: 0 success (warnings allowed), 1 problems found, 2 usage or setup error.
   - `analytics --help` exits 0. `analytics --version` prints `analytics <version>` from `importlib.metadata` and exits 0. No arguments prints usage to stderr and exits 2. An unknown command exits 2 (argparse's default).
   - Two empty command groups, `corpus` and `golden`, each with a `--help`, so features 2, 4 and 5 add subcommands in a known place. A group called with no subcommand prints its usage to stderr and exits 2.
4. **Golden-group guard** in `analytics.extractor`: `require_reference_extractor()` checks `importlib.util.find_spec("rag")`. When `rag` is missing it raises a `SetupError` with the message ``reference extractor not installed: run `uv sync --group golden` ``. The CLI turns `SetupError` into that message on stderr and exit 2. Commands that need `rag` call the guard first and import `rag` lazily inside the command, never at module top. Features 2 and 5 use it; this feature only provides and tests it.
5. **Import boundary**: `import analytics` and `import analytics.cli` must not import `rag`. Feature 3's matcher must stay pure (no `rag` import), and slice 1b's image has no `rag`.
6. **Make**: new `test-analytics` target, `cd services/analytics && uv run pytest`, added to `.PHONY`. `make test` calls it after the rag-service suite (decided 2026-12-17).
7. **Smoke test** that the path dependency works: from the analytics environment, `rag.adapters.parsers`, `rag.ingest.chunking` import, and `rag.core.fingerprint.parser_version()` returns a string of the form `pypdf==X;langchain-text-splitters==Y` (format only, not the exact pins, so a rag-service bump does not break analytics tests).

### Nice-to-have

- `services/analytics/README.md` notes that a change to `services/rag-service/pyproject.toml` needs `uv lock` in `services/analytics` too.
- `make test` prints which suite is running, matching the existing targets' style.

### Out of scope

- Any subcommand logic: `corpus manifest|verify|text` (feature 2), matcher (feature 3), schema and loader (feature 4), `lint` (feature 5), `show` (feature 6).
- Run store, ingestion driver, gRPC client, HTTP API, Dockerfile, compose service (slice 1b, epic `rag-eval-retrieval-e2e`).
- Linters or formatters (ruff, mypy) not already used by `rag-service`.
- Any change to `rag-service` code, protos, center or web.
- CI wiring (the repo has no CI workflow).

---

## Data Model

None. No database, no files written by this feature.

## API Changes

None. The only interface is the CLI shell:

```
$ uv run analytics --help
usage: analytics [-h] [--version] {corpus,golden} ...
...
$ uv run analytics --version
analytics 0.1.0
$ uv run analytics            # exit 2, usage on stderr
$ uv run analytics corpus     # exit 2, corpus usage on stderr
```

## UI Changes

None.

---

## Edge Cases

1. **Golden group not installed** (`uv sync --no-group golden`, or slice 1b's image). `import analytics.cli` and `analytics --help` still work. A command that calls `require_reference_extractor()` exits 2 with the `uv sync --group golden` message, not a `ModuleNotFoundError` traceback.
2. **`uv run --no-group golden` removes `rag`** from the venv, and a later plain `uv run` reinstalls it. Default groups make the normal path work; the README states that `--no-group golden` is only for image builds.
3. **rag-service dependencies change** (for example a `pypdf` pin bump). `services/analytics/uv.lock` goes stale; `uv run` re-locks locally. The smoke test checks the format of `parser_version()`, not its value, so it does not fail on a bump. Feature 2's `corpus verify` is what catches a parser change against the manifest.
4. **Top-level module name clash.** `rag-service` installs the top-level packages `rag`, `migration` and `generated`. `analytics` must not create modules with those names.
5. **Wrong Python.** `requires-python = ">=3.13"` and `.python-version` make uv pick or download 3.13; no manual check is needed.
6. **No arguments or a group with no subcommand** exits 2 with usage on stderr, never 0, so a script that forgets the subcommand fails loudly.
7. **Running from the repo root** (`uv run --project services/analytics analytics ...`) works the same as from `services/analytics`; the scaffold has no working-directory assumptions. Path defaults (for example `evals/golden.jsonl`) are features 2 and 5's concern.

---

## Testing Criteria

Proposed test-case list (section 0.4: approved before test code is written; tests are seen failing first).

### Happy path

- **S1** `main(["--help"])` exits 0 and the help lists `corpus` and `golden`.
- **S2** `main(["--version"])` exits 0 and prints `analytics ` followed by the installed package version.
- **S3** `main(["corpus", "--help"])` and `main(["golden", "--help"])` each exit 0.
- **S4** Smoke: `rag.adapters.parsers` and `rag.ingest.chunking` import; `parser_version()` matches `^pypdf==[^;]+;langchain-text-splitters==[^;]+$`.
- **S5** `require_reference_extractor()` returns without error when `rag` is installed.
- **S6** The `analytics` console script runs: `subprocess` of `analytics --version` (through the venv's script) exits 0. Proves the `[project.scripts]` wiring, not only `main`.

### Edge cases

- **S7** `main([])` returns 2 and writes usage to stderr.
- **S8** `main(["corpus"])` and `main(["golden"])` each return 2 with usage on stderr.
- **S9** `main(["nope"])` returns 2.
- **S10** With `find_spec("rag")` patched to return `None`, `require_reference_extractor()` raises `SetupError` whose message contains `` uv sync --group golden ``.
- **S11** A CLI command that raises `SetupError` (a test-only subcommand registered on the parser, or the guard called through `main`'s error path) returns 2 and prints the message to stderr, with no traceback.
- **S12** Import boundary: in a fresh subprocess, `import analytics, analytics.cli` leaves `"rag"` out of `sys.modules`.

### Make

- **S13** `make test-analytics` runs S1–S12 green from the repo root; `make test` runs it too.

---

## Dependencies

- `uv` (0.10.x in use) and Python 3.13.
- `services/rag-service` as a path dependency (Decision 4 of the epic). Its imports used here (`rag.adapters.parsers`, `rag.ingest.chunking`, `rag.core.fingerprint`) have no import-time side effects (checked 2026-12-17).
- `parser_version()` already exists in `rag.core.fingerprint` and is the one shared definition (epic Decision 5).

## Decisions (2026-12-17)

1. The `golden` group is a uv default group; images opt out with `--no-group golden`.
2. The CLI uses `argparse`, with `main(argv) -> int` and the 0/1/2 exit-code contract.
3. `make test-analytics` is a new target and `make test` calls it.
4. Commands import `rag` lazily, behind `require_reference_extractor()`; `analytics` and `analytics.cli` never import `rag` at module top.
