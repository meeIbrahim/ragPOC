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
