"""The corpus README's `File | Title | Source URL | Licence` table (epic Decision 20).

It is the only source of each document's title, source URL and licence. Pure: no rag import.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

HEADER = ("File", "Title", "Source URL", "Licence")
NOT_FOUND = "README table not found, expected `File | Title | Source URL | Licence`"
_URL_SCHEMES = ("http://", "https://")


@dataclass(frozen=True)
class ReadmeRow:
    file: str
    title: str
    source_url: str
    license: str
    line: int


class ReadmeTable(NamedTuple):
    rows: dict[str, ReadmeRow]  # valid rows only
    problems: list[str]
    # Every file name that has a row, valid or not, so a broken row is not also "no row".
    listed: frozenset[str]


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _row(line_no: int, cells: list[str], seen: dict[str, ReadmeRow], problems: list[str]) -> ReadmeRow | None:
    if len(cells) != len(HEADER):
        problems.append(f"README line {line_no}: expected {len(HEADER)} cells, found {len(cells)}")
        return None
    file = cells[0].strip("`").strip()
    title, source_url, license_ = cells[1:]
    if file in seen:
        problems.append(f"README line {line_no}: {file} is also in line {seen[file].line}")
        return None
    where = f"README line {line_no} ({file})" if file else f"README line {line_no}"
    found = [f"{where}: empty {name}" for name, value in zip(HEADER, (file, *cells[1:])) if not value]
    if source_url and not source_url.startswith(_URL_SCHEMES):
        found.append(f"{where}: Source URL must start with http:// or https://")
    problems.extend(found)
    return None if found else ReadmeRow(file, title, source_url, license_, line_no)


def parse_readme(text: str) -> ReadmeTable:
    """Rows by file name, plus every problem found. Only the first table with the exact header
    counts; it ends at the first line that does not start with `|`."""
    lines = text.splitlines()
    start = next(
        (i for i, line in enumerate(lines) if line.lstrip().startswith("|") and tuple(_cells(line)) == HEADER),
        None,
    )
    if start is None:
        return ReadmeTable({}, [NOT_FOUND], frozenset())
    rows: dict[str, ReadmeRow] = {}
    problems: list[str] = []
    listed: set[str] = set()
    for index in range(start + 2, len(lines)):  # start + 1 is the |---| separator
        line = lines[index]
        if not line.lstrip().startswith("|"):
            break
        cells = _cells(line)
        if cells and cells[0].strip("`").strip():
            listed.add(cells[0].strip("`").strip())
        row = _row(index + 1, cells, rows, problems)
        if row is not None:
            rows[row.file] = row
    return ReadmeTable(rows, problems, frozenset(listed))


def read_readme(path: Path) -> ReadmeTable:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ReadmeTable({}, [NOT_FOUND], frozenset())
    return parse_readme(text)
