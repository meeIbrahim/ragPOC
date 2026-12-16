"""Regenerates tests/golden/chunks.json, the expected chunks of the golden inputs.

    uv run python tests/golden/update_chunks.py

It refuses to write when the chunks changed but CHUNKER_VERSION and the parser version are the
same as the ones in the file: a change in what an index holds must come with a new fingerprint.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parent / "fixtures"
GOLDEN_FILE = HERE / "chunks.json"
INPUTS = ("golden.md", "golden.pdf", "golden.txt")
# Small on purpose, to keep the fixtures short; production uses 1000 and 150.
CHUNK_SIZE = 200
CHUNK_OVERLAP = 40

sys.path.insert(0, str(HERE.parents[1] / "src"))

from rag.adapters.parsers import parser_for  # noqa: E402
from rag.core.fingerprint import parser_version  # noqa: E402
from rag.ingest import chunking  # noqa: E402


class Refused(Exception):
    """The chunks changed and neither version did."""


def build_document() -> dict:
    chunks = {}
    for name in INPUTS:
        text = parser_for(name).parse((FIXTURES / name).read_bytes())
        chunks[name] = chunking.split(text, Path(name).suffix, CHUNK_SIZE, CHUNK_OVERLAP)
    return {
        "chunker_version": chunking.CHUNKER_VERSION,
        "parser_version": parser_version(),
        "chunk_size": CHUNK_SIZE,
        "chunk_overlap": CHUNK_OVERLAP,
        "chunks": chunks,
    }


def _dump(document: dict) -> str:
    # One chunk per line in a diff.
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def regenerate(path: Path = GOLDEN_FILE) -> bool:
    """Writes the file and returns True, or returns False when it is already current.
    Raises Refused, leaving the file untouched, when chunks changed under unchanged versions."""
    current = build_document()
    if path.exists():
        recorded = json.loads(path.read_text(encoding="utf-8"))
        if recorded == current:
            return False
        same_versions = (
            recorded.get("chunker_version") == current["chunker_version"]
            and recorded.get("parser_version") == current["parser_version"]
        )
        if same_versions:
            raise Refused(
                "the chunks changed but CHUNKER_VERSION and the parser version did not: bump "
                "CHUNKER_VERSION in rag/ingest/chunking.py first (a new fingerprint means a new "
                "index; read its comment), then run this script again"
            )
    path.write_text(_dump(current), encoding="utf-8")
    return True


def main() -> int:
    try:
        wrote = regenerate()
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(f"wrote {GOLDEN_FILE}" if wrote else "already up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
