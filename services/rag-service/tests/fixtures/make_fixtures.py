"""Writes the parser fixtures next to this file. The outputs are committed; rerun only to change them.

    uv run python tests/fixtures/make_fixtures.py
"""

from __future__ import annotations

import io
from pathlib import Path

from pypdf import PdfReader, PdfWriter

HERE = Path(__file__).resolve().parent
TEXT = "The quick brown fox jumps over the lazy dog."


def _page(contents_number: int) -> bytes:
    return (
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>" % contents_number
    )


def _stream(content_stream: bytes) -> bytes:
    return b"<< /Length %d >>\nstream\n" % len(content_stream) + content_stream + b"\nendstream"


def _pdf(*content_streams: bytes) -> bytes:
    """A PDF with one page per content stream, a Helvetica font and a correct xref.

    Object numbers: 1 catalog, 2 pages, 3 first page, 4 its content, 5 font, then a page and its
    content for each further page. One page gives the same bytes as before pages were added."""
    page_numbers = [3] + [6 + 2 * extra for extra in range(len(content_streams) - 1)]
    kids = " ".join(f"{number} 0 R" for number in page_numbers).encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [" + kids + b"] /Count %d >>" % len(content_streams),
        _page(4),
        _stream(content_streams[0]),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for extra, content_stream in enumerate(content_streams[1:]):
        objects.append(_page(7 + 2 * extra))
        objects.append(_stream(content_stream))
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % number + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        out.write(b"%010d 00000 n \n" % offset)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))
    return out.getvalue()


# Inputs of the golden chunk test (tests/golden): large enough for 3 or more chunks each at the
# test's small chunk size, so overlap, heading splits and PDF page joins are all exercised.
GOLDEN_MD = """# Harbour logbook

The harbour master keeps a logbook of every vessel that enters the outer basin. Each entry names the vessel, the pilot who guided it, and the hour of the tide at which it passed the breakwater.

## Morning arrivals

The first ferry reached the quay before the fog lifted. Its captain reported a slow crossing, and the pilot noted that the channel buoys had drifted a few metres to the east overnight. The harbour master sent a launch to move them back, and the work took most of the morning because the tide was already turning against the crew.

Two fishing boats followed within the hour. Both carried a full catch of herring, which the market weighed and sorted before the shops opened.

## Evening departures

The last cargo ship left at dusk with a load of timber and grain. The harbour master signed the departure form and recorded the weather as clear with a light westerly wind.
"""

GOLDEN_TXT = (
    "Notes on the lighthouse keeper's daily round. At first light the keeper climbs the "
    "spiral stair and extinguishes the lamp, then wipes the salt from the glass so that the "
    "beam stays sharp through the next night.\n\n"
    "At noon the keeper checks the fog signal and the oil reserve, and writes the figures in "
    "the station journal. Any fault is reported to the district office by radio before the "
    "afternoon supply boat arrives.\n\n"
    "At dusk the lamp is lit again. The keeper stays on watch until the relief arrives, "
    "recording passing ships, the state of the sea and the visibility in nautical miles."
)

# Short lines, so one chunk spans the page boundary and the page join is part of the golden text.
GOLDEN_PDF_PAGES = (
    (
        "Annual report of the river authority this year.",
        "The authority keeps forty kilometres of channel.",
        "Eleven locks lie between the reservoir and sea.",
        "Dredging was finished in the early spring days.",
        "Depth at low water is now a full three metres.",
    ),
    (
        "Larger barges now pass without any unloading.",
        "Revenue from lock fees rose for a third year.",
        "The new timetable lets barges pass in convoys.",
        "Next year the two oldest lock gates are fixed.",
        "A survey of the eastern bank will follow soon.",
    ),
)


def _golden_pdf_page(lines: tuple[str, ...]) -> bytes:
    # No line advance after the last line, so the page text has no trailing newline and the
    # parser's page join decides how the next page's text meets it.
    shown = b" T* ".join(b"(" + line.encode("ascii") + b") Tj" for line in lines)
    return b"BT /F1 12 Tf 14 TL 72 720 Td " + shown + b" ET"


def main() -> None:
    text_pdf = _pdf(b"BT /F1 12 Tf 72 720 Td (" + TEXT.encode() + b") Tj ET")
    (HERE / "text.pdf").write_bytes(text_pdf)
    # A page that only draws a rectangle: what a scanned, image-only page looks like to a text
    # extractor (no OCR in v1).
    (HERE / "scanned.pdf").write_bytes(_pdf(b"0 0 0 rg 72 72 200 200 re f"))
    (HERE / "corrupt.pdf").write_bytes(b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Pages")

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(text_pdf)))
    writer.encrypt(user_password="secret", algorithm="RC4-128")
    encrypted = io.BytesIO()
    writer.write(encrypted)
    (HERE / "encrypted.pdf").write_bytes(encrypted.getvalue())

    (HERE / "bom.txt").write_bytes("﻿".encode() + TEXT.encode())
    (HERE / "bad_utf8.txt").write_bytes(b"caf\xe9 au lait")  # Latin-1, not UTF-8
    (HERE / "golden.md").write_bytes(GOLDEN_MD.encode("utf-8"))
    (HERE / "golden.txt").write_bytes(GOLDEN_TXT.encode("utf-8"))
    (HERE / "golden.pdf").write_bytes(_pdf(*(_golden_pdf_page(page) for page in GOLDEN_PDF_PAGES)))
    (HERE / "doc.md").write_text(f"# Title\n\n{TEXT}\n\n## Section\n\nMore text.\n", encoding="utf-8")


if __name__ == "__main__":
    main()
