import argparse
import sys
from collections.abc import Sequence
from importlib import metadata

from analytics.extractor import SetupError

# Every command returns one of these: 0 success (warnings allowed), 1 problems found in the
# input, 2 usage or setup error.
EXIT_OK = 0
EXIT_PROBLEMS = 1
EXIT_USAGE = 2


def _group(subparsers: "argparse._SubParsersAction[argparse.ArgumentParser]", name: str, help_text: str) -> argparse.ArgumentParser:
    group = subparsers.add_parser(name, help=help_text, description=help_text)

    def no_subcommand(args: argparse.Namespace) -> int:
        group.print_usage(sys.stderr)
        return EXIT_USAGE

    group.set_defaults(func=no_subcommand)
    return group


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="analytics", description="Golden-set tools for the RAG eval.")
    parser.add_argument("--version", action="version", version=f"analytics {metadata.version('analytics')}")
    subparsers = parser.add_subparsers(dest="command")
    _group(subparsers, "corpus", "Corpus manifest and extracted text.")
    _group(subparsers, "golden", "Golden set loading, linting and inspection.")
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
