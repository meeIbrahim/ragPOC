"""normalize_spans (feature 6, N1-N5): tokens equal normalize, each with its span in the original."""

from pathlib import Path

import pytest

from analytics import extractor, matcher

CORPUS = Path(__file__).resolve().parents[3] / "evals" / "corpus"
REAL_DOCS = sorted(p for p in CORPUS.iterdir() if p.name != "README.md" and p.is_file())

TARGETED = {
    "ligature": "ﬁnd the ﬁle",
    "full-width": "Ｆｕｌｌ width Ｔｅｘｔ",
    "casefold expansion": "Straße and STRASSE",
    "combining mark": "éte café",
    "soft hyphen": "co­operate now",
    "hyphen and line break": "Cur-\nrent state",
    "unicode hyphen U+2010": "infor‐\n  mation here",
    "unicode hyphen U+2011": "infor‑\nmation here",
    "crlf": "one\r\ntwo\r\nthree",
    "crlf hyphen": "Cur-\r\nrent state",
    "empty": "",
    "punctuation only": "... --- !!!",
}


def _tokens(spans):
    return [token for token, _, _ in spans]


@pytest.mark.parametrize("doc", REAL_DOCS, ids=lambda p: p.name)
def test_tokens_equal_normalize_on_real_documents(doc):  # N1
    text = extractor.extract(doc.name, doc.read_bytes())

    assert _tokens(matcher.normalize_spans(text)) == matcher.normalize(text)


@pytest.mark.parametrize("text", TARGETED.values(), ids=TARGETED.keys())
def test_tokens_equal_normalize_on_targeted_inputs(text):  # N2
    assert _tokens(matcher.normalize_spans(text)) == matcher.normalize(text)


@pytest.mark.parametrize("text", TARGETED.values(), ids=TARGETED.keys())
def test_spans_are_in_range_increasing_and_disjoint(text):  # N3
    spans = matcher.normalize_spans(text)

    for _, start, end in spans:
        assert 0 <= start < end <= len(text)
    for (_, _, prev_end), (_, next_start, _) in zip(spans, spans[1:]):
        assert prev_end <= next_start


@pytest.mark.parametrize("doc", REAL_DOCS, ids=lambda p: p.name)
def test_spans_are_increasing_on_real_documents(doc):  # N3
    text = extractor.extract(doc.name, doc.read_bytes())
    spans = matcher.normalize_spans(text)

    assert all(0 <= s < e <= len(text) for _, s, e in spans)
    assert all(a[2] <= b[1] for a, b in zip(spans, spans[1:]))


@pytest.mark.parametrize(
    "text, token, raw",
    [
        ("Cur-\nrent state", "current", "Cur-\nrent"),
        ("infor‐\n  mation here", "information", "infor‐\n  mation"),
        ("Cur-\r\nrent state", "current", "Cur-\r\nrent"),
    ],
)
def test_hyphen_rejoined_token_spans_both_raw_parts(text, token, raw):  # N4
    spans = matcher.normalize_spans(text)

    found = [(s, e) for t, s, e in spans if t == token]
    assert len(found) == 1
    assert text[found[0][0] : found[0][1]] == raw


def test_ligature_token_spans_exactly_the_original_characters():  # N5
    text = "ﬁnd the ﬁle"
    spans = matcher.normalize_spans(text)

    assert [(t, text[s:e]) for t, s, e in spans] == [("find", "ﬁnd"), ("the", "the"), ("file", "ﬁle")]


def test_full_width_token_spans_exactly_the_original_characters():  # N5
    text = "x Ｆｕｌｌ y"
    spans = matcher.normalize_spans(text)

    assert [(t, text[s:e]) for t, s, e in spans] == [("x", "x"), ("full", "Ｆｕｌｌ"), ("y", "y")]


def test_combining_mark_token_spans_the_whole_original_word():  # N2
    text = "a e\u0301te b"
    spans = matcher.normalize_spans(text)

    assert [(t, text[s:e]) for t, s, e in spans] == [("a", "a"), ("\u00e9te", "e\u0301te"), ("b", "b")]


def test_disagreement_with_normalize_is_never_silent(monkeypatch):
    monkeypatch.setattr(matcher, "normalize", lambda text: ["wrong"])

    with pytest.raises(RuntimeError, match="normalize_spans disagrees with normalize"):
        matcher.normalize_spans("some text here")


@pytest.mark.parametrize("text", ["a.éte", "(é)x", " .Źß́ ﬁͅ\rZ", "x́́y.z"])
def test_decomposed_accents_next_to_punctuation_keep_spans_disjoint(text):  # N3
    spans = matcher.normalize_spans(text)

    assert [t for t, _, _ in spans] == matcher.normalize(text)
    for (_, _, prev_end), (_, next_start, _) in zip(spans, spans[1:]):
        assert prev_end <= next_start
    assert all(0 <= s < e <= len(text) for _, s, e in spans)


def test_random_unicode_heavy_strings_keep_spans_valid():  # N3
    import random

    rng = random.Random(7)
    alphabet = ["a", "Z", "é", "́", "ß", "ﬁ", "Ｆ", ".", "-", "\n", " ", " ", "­", "\r", "‐", "1"]
    for _ in range(3000):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 14)))
        spans = matcher.normalize_spans(text)

        assert [t for t, _, _ in spans] == matcher.normalize(text), repr(text)
        assert all(0 <= s < e <= len(text) for _, s, e in spans), repr(text)
        assert all(a[2] <= b[1] for a, b in zip(spans, spans[1:])), repr(text)
