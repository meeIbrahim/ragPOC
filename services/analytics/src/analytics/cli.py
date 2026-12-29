import argparse
import sys
from collections.abc import Sequence
from importlib import metadata
from pathlib import Path

from analytics import corpus, lint, show
from analytics.errors import EXIT_OK, EXIT_PROBLEMS, EXIT_USAGE, SetupError

__all__ = ["EXIT_OK", "EXIT_PROBLEMS", "EXIT_USAGE", "build_parser", "main"]


def _group(subparsers: "argparse._SubParsersAction[argparse.ArgumentParser]", name: str, help_text: str) -> argparse.ArgumentParser:
    group = subparsers.add_parser(name, help=help_text, description=help_text)

    def no_subcommand(args: argparse.Namespace) -> int:
        group.print_usage(sys.stderr)
        return EXIT_USAGE

    group.set_defaults(func=no_subcommand)
    return group


def _add_path_flags(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--corpus", type=Path, help="corpus directory (default: evals/corpus above the current folder)"
    )
    command.add_argument(
        "--manifest", type=Path, help="manifest file (default: corpus-manifest.json next to the corpus)"
    )


def _add_corpus_commands(group: argparse.ArgumentParser) -> None:
    commands = group.add_subparsers(dest="corpus_command")
    manifest = commands.add_parser(
        "manifest",
        help="Write evals/corpus-manifest.json from the corpus files and the README table.",
        description="Write the corpus manifest. A manifest that would change is not overwritten without --update.",
    )
    _add_path_flags(manifest)
    manifest.add_argument(
        "--update", action="store_true", help="overwrite a manifest that differs (changes corpus_hash)"
    )
    manifest.set_defaults(func=corpus.cmd_manifest)

    verify = commands.add_parser(
        "verify",
        help="Check the corpus files and the installed parser against the manifest.",
        description="Exit 1 on byte, parser or extraction drift; README drift is only a warning.",
    )
    _add_path_flags(verify)
    verify.set_defaults(func=corpus.cmd_verify)

    text = commands.add_parser(
        "text",
        help="Print a document's text exactly as the reference parser extracts it.",
        description="Copy golden evidence from this output, never from the raw file.",
    )
    text.add_argument("path", help="manifest name (kubernetes-pods.md) or a path to a file in the corpus directory")
    _add_path_flags(text)
    text.set_defaults(func=corpus.cmd_text)


def _add_golden_commands(group: argparse.ArgumentParser) -> None:
    commands = group.add_subparsers(dest="golden_command")
    command = commands.add_parser(
        "lint",
        help="Check the golden file (and optionally the drafts file) against the corpus.",
        description="Exit 0 when clean (summary and golden_version on stdout), 1 on problems, 2 on a setup error.",
    )
    command.add_argument("--golden", type=Path, help="golden file (default: evals/golden.jsonl)")
    command.add_argument(
        "--drafts",
        nargs="?",
        const=True,  # not a str: argparse would run a str const through `type`
        help="also lint a drafts file (default: evals/golden.drafts.jsonl); never read without this flag",
    )
    _add_path_flags(command)
    command.add_argument("--config", type=Path, help="analytics.toml (default: the one next to the package)")
    command.set_defaults(func=lint.cmd_lint)

    show_command = commands.add_parser(
        "show",
        help="Print one golden or drafts item with each passage highlighted in its extracted-text context.",
        description="Exit 0 when every passage is contained, 1 on an unknown id, a schema failure or a passage "
        "that is not contained, 2 on a setup error or corpus drift.",
    )
    show_command.add_argument("id", metavar="ID", help="item id, looked up in the golden and the drafts file")
    show_command.add_argument("--golden", type=Path, help="golden file (default: evals/golden.jsonl)")
    show_command.add_argument("--drafts", type=Path, help="drafts file (default: evals/golden.drafts.jsonl)")
    _add_path_flags(show_command)
    show_command.set_defaults(func=show.cmd_show)


def _cmd_serve(args: argparse.Namespace) -> int:
    # Imported here: the golden tools should not pay for FastAPI and uvicorn on every run.
    import os

    from analytics.api import serve

    return serve.serve(args.config, environ=os.environ, cwd=Path.cwd())


def _add_serve_command(subparsers: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    from analytics.config import default_config_path

    command = subparsers.add_parser(
        "serve",
        help="Run the eval service: re-score, start the run executor, serve the HTTP API.",
        description="Needs ANALYTICS_MINIO_ACCESS_KEY and ANALYTICS_MINIO_SECRET_KEY. Exit 2 on a setup error.",
    )
    command.add_argument(
        "--config", type=Path, default=default_config_path(), help="analytics.toml (default: the one next to the package)"
    )
    command.set_defaults(func=_cmd_serve)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="analytics", description="Golden-set tools and the eval service for the RAG eval.")
    parser.add_argument("--version", action="version", version=f"analytics {metadata.version('analytics')}")
    subparsers = parser.add_subparsers(dest="command")
    corpus_group = _group(subparsers, "corpus", "Corpus manifest and extracted text.")
    _add_corpus_commands(corpus_group)
    golden_group = _group(subparsers, "golden", "Golden set loading, linting and inspection.")
    _add_golden_commands(golden_group)
    _add_serve_command(subparsers)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "func", None) is None:
        parser.print_usage(sys.stderr)
        return EXIT_USAGE
    try:
        return args.func(args)
    except SetupError as error:
        print(error, file=sys.stderr)
        return EXIT_USAGE
