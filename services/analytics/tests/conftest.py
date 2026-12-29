import io

import pytest

TINY_PDF_TEXT = "Hello tiny corpus"

# The service tables every analytics.toml must carry (epic 3 #2, A1). Golden-tool tests do not use
# them, but the strict loader requires them, so every fixture config includes this block.
SERVICE_TOML = """
[run]
k = 10
max_attempts = 3
progress_window_s = 300
readiness_timeout_s = 420
unreachable_streak = 3
index_status_deadline_s = 5
retrieve_deadline_s = 75
io_deadline_s = 30
readiness_poll_s = 5
dispatch_poll_s = 5

[minio]
endpoint = "localhost:9000"
secure = false
ingestion_bucket = "ingestion-bucket"

[redis]
host = "localhost"
port = 6379

[store]
path = "data/analytics.db"

[api]
host = "127.0.0.1"
port = 8090
shutdown_timeout_s = 10

[[recipes]]
name = "A"
endpoint = "localhost:50051"
stream = "ingest.docs"
stream_max_len = 324000
"""


def service_config() -> dict:
    """The dataclasses SERVICE_TOML loads into, as Config keyword arguments."""
    from pathlib import Path

    from analytics.config import ApiConfig, MinioConfig, RecipeConfig, RedisConfig, RunConfig, StoreConfig

    return {
        "run": RunConfig(
            k=10,
            max_attempts=3,
            progress_window_s=300,
            readiness_timeout_s=420,
            unreachable_streak=3,
            index_status_deadline_s=5,
            retrieve_deadline_s=75,
            io_deadline_s=30,
            readiness_poll_s=5,
            dispatch_poll_s=5,
        ),
        "minio": MinioConfig(endpoint="localhost:9000", secure=False, ingestion_bucket="ingestion-bucket"),
        "redis": RedisConfig(host="localhost", port=6379),
        "recipes": (RecipeConfig(name="A", endpoint="localhost:50051", stream="ingest.docs", stream_max_len=324000),),
        # Placeholder: load_config resolves store.path against the toml folder, so tests that open a
        # store pass their own tmp_path (epic 3 #8, PD12).
        "store": StoreConfig(path=Path("data/analytics.db")),
        "api": ApiConfig(host="127.0.0.1", port=8090, shutdown_timeout_s=10),
    }


def make_text_pdf(text: str) -> bytes:
    """A one-page PDF with real extractable text, built in memory so tests never read evals/corpus.
    pypdf 6 exposes no public add_object, hence _add_object (test-only)."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=200)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    content = DecodedStreamObject()
    content.set_data(f"BT /F1 12 Tf 20 150 Td ({text}) Tj ET".encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(content)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@pytest.fixture(scope="session")
def tiny_pdf() -> bytes:
    data = make_text_pdf(TINY_PDF_TEXT)
    from rag.adapters.parsers import parser_for

    # Guard the fixture itself: a blank page would silently turn every PDF test into EMPTY_TEXT.
    assert parser_for("x.pdf").parse(data).strip(), "tiny_pdf has no extractable text"
    return data


def readme_for(rows: list[tuple[str, str, str, str]]) -> str:
    lines = ["# Corpus", "", "| File | Title | Source URL | Licence |", "|---|---|---|---|"]
    lines += [f"| `{file}` | {title} | {url} | {licence} |" for file, title, url, licence in rows]
    return "\n".join(lines) + "\n"


def default_row(name: str) -> tuple[str, str, str, str]:
    return (name, f"Title of {name}", f"https://example.org/{name}", "MIT")


@pytest.fixture
def make_corpus(tmp_path):
    """make_corpus({"a.md": "text", ...}, rows=None, readme=None) -> corpus dir under tmp/repo/evals.

    rows=None gives every top-level file a default README row; readme=str writes that README
    verbatim; readme=False writes none."""

    def make(files: dict[str, str | bytes], rows=None, readme=None):
        corpus = tmp_path / "repo" / "evals" / "corpus"
        corpus.mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            path = corpus / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode() if isinstance(content, str) else content)
        if readme is None:
            names = [n for n in files if "/" not in n and not n.startswith(".")]
            readme = readme_for(rows if rows is not None else [default_row(n) for n in names])
        if readme is not False:
            (corpus / "README.md").write_text(readme)
        return corpus

    return make


@pytest.fixture
def run_cli(capsys):
    """Run analytics.cli.main and return (exit code, stdout, stderr)."""
    from analytics import cli

    def run(*argv: str):
        try:
            code = cli.main(list(argv))
        except SystemExit as exit_:
            code = exit_.code
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


def words(prefix: str, start: int, stop: int) -> str:
    return " ".join(f"{prefix}{i}" for i in range(start, stop))


def numbered_doc(prefix: str, count: int = 200, per_line: int = 10) -> str:
    """count unique tokens (prefix0, prefix1, ...), per_line to a line, so any slice is a passage."""
    return "\n".join(words(prefix, i, min(i + per_line, count)) for i in range(0, count, per_line)) + "\n"


class LintEnv:
    """A tiny repo (corpus, manifest, golden and drafts files, configs) for lint tests."""

    def __init__(self, tmp_path, make_corpus, files, chunk, lint_overrides, tau):
        from analytics import corpus, extractor, manifest
        from analytics.config import Config, LintConfig, MatcherConfig
        from analytics.paths import CorpusPaths

        self.tmp_path = tmp_path
        corpus_dir = make_corpus(files)
        self.root = corpus_dir.parent
        built, problems = corpus.build_manifest(corpus_dir, extractor.reference_parser_version(), lambda *a: None)
        assert not problems, problems
        self.manifest_path = self.root / "corpus-manifest.json"
        manifest.write_atomic(self.manifest_path, built)
        self.paths = CorpusPaths(corpus=corpus_dir, manifest=self.manifest_path)
        self.hashes = {d.path: d.doc_hash for d in built.documents}
        self.recipe = tmp_path / "recipe.toml"
        self.set_chunk(*chunk)
        values = {
            "min_passage_tokens": 15,
            "max_passage_tokens": 80,
            "leakage_ngram": 5,
            "full_coverage_min_overlap": 50,
        }
        values.update(lint_overrides)
        self.lint_config = LintConfig(recipe_configs=(self.recipe,), **values)
        self.config = Config(matcher=MatcherConfig(tau=tau), lint=self.lint_config, **service_config())
        self.golden = self.root / "golden.jsonl"
        self.drafts = self.root / "golden.drafts.jsonl"
        self.golden.write_text("")

    def set_chunk(self, size: int, overlap: int) -> None:
        self.recipe.write_text(f"[rag]\nchunk_size = {size}\nchunk_overlap = {overlap}\n")

    def item(self, doc: str = "a.md", span: tuple[int, int] = (10, 25), **overrides) -> dict:
        from golden_helpers import item

        defaults = {"id": "item-1", "question": "How are the numbered tokens arranged?"}
        if "evidence" not in overrides:
            defaults["evidence"] = [{"doc_hash": self.hashes[doc], "text": words(doc[0], *span)}]
        return item(**{**defaults, **overrides})

    def write(self, path, entries) -> None:
        import json

        path.write_text("".join((e if isinstance(e, str) else json.dumps(e)) + "\n" for e in entries))

    def write_golden(self, *entries) -> None:
        self.write(self.golden, entries)

    def write_drafts(self, *entries) -> None:
        self.write(self.drafts, entries)

    def write_config(self, extra: str = "") -> None:
        values = self.lint_config
        self.toml = self.tmp_path / "analytics.toml"
        self.toml.write_text(
            f"[matcher]\ntau = {self.config.matcher.tau}\n{SERVICE_TOML}\n[lint]\n"
            f"min_passage_tokens = {values.min_passage_tokens}\nmax_passage_tokens = {values.max_passage_tokens}\n"
            f"leakage_ngram = {values.leakage_ngram}\nfull_coverage_min_overlap = {values.full_coverage_min_overlap}\n"
            f'recipe_configs = ["{self.recipe}"]\n{extra}'
        )

    def args(self, *extra: str, drafts: bool = False) -> list[str]:
        self.write_config()
        base = ["golden", "lint", "--golden", str(self.golden), "--corpus", str(self.paths.corpus)]
        base += ["--manifest", str(self.manifest_path), "--config", str(self.toml)]
        return base + (["--drafts", str(self.drafts)] if drafts else []) + list(extra)

    def run(self, with_drafts: bool = False):
        from analytics.lint import lint

        return lint(self.golden, self.drafts if with_drafts else None, self.paths, self.config, lambda *a: None)


@pytest.fixture
def lint_env(tmp_path, make_corpus):
    def make(files=None, chunk=(1000, 150), lint_overrides=None, tau=0.8):
        docs = files if files is not None else {"a.md": numbered_doc("a"), "b.txt": numbered_doc("b")}
        return LintEnv(tmp_path, make_corpus, docs, chunk, lint_overrides or {}, tau)

    return make
