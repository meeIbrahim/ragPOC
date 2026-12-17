# Pure matching logic shared by lint (feature 5) and the slice 1b scorer. Standard library only:
# no I/O and no `rag` import, so "lint passes" and "a perfect chunk scores 1.0" mean the same thing.
import re
import unicodedata

# The n-gram size is a code constant, not config: changing it changes what coverage means.
N = 3

# Bump on any change to normalization, n-gram formation, coverage, hit or containment logic.
# tests/test_matcher_version.py fails when behaviour changes without a bump.
MATCHER_VERSION = "1"

_SOFT_HYPHEN = "­"
# word char, hyphen (-, U+2010, U+2011), optional blanks, newline, optional whitespace, word char
_LINE_BREAK_HYPHEN = re.compile(r"(?<=\w)[-‐‑][ \t\r]*\n\s*(?=\w)")
_TOKEN = re.compile(r"\w+")


def normalize(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).casefold()
    # casefold can leave decomposed forms (e.g. U+01F0), so normalize again for stable tokens
    text = unicodedata.normalize("NFKC", text)
    text = text.replace(_SOFT_HYPHEN, "")
    text = _LINE_BREAK_HYPHEN.sub("", text)
    return _TOKEN.findall(text)
