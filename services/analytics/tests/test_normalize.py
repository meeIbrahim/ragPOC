import subprocess
import sys

import pytest

from analytics.matcher import normalize


def test_m1_whitespace_and_case_do_not_matter():
    expected = ["the", "quick", "brown", "fox"]
    assert normalize("The quick brown fox") == expected
    assert normalize("  THE\tquick \n\n brown\r\nfox  ") == expected


@pytest.mark.parametrize(
    "text",
    ['say "hi" now', "say “hi” now", "say 'hi' now", "say ’hi’ now", "say - hi – now", "say — hi, now!"],
)
def test_m2_punctuation_never_forms_tokens(text):
    assert normalize(text) == ["say", "hi", "now"]


def test_m3_nfkc_ligature_and_fullwidth():
    assert normalize("ﬁle") == ["file"]
    assert normalize("ＡＢＣ") == ["abc"]


@pytest.mark.parametrize("text", ["ΐ ΰ ﬁnal Σίσυφος", "\u01f0 \u1e96 ﬂow", "\u01f0 \u1e97"])
def test_m3_idempotent(text):
    once = normalize(text)
    assert normalize(" ".join(once)) == once


def test_m3_casefold_result_is_renormalized():
    # U+01F0 casefolds to j + combining caron, which NFKC recomposes; without the second NFKC the
    # token would differ from the NFKC form of the same text.
    assert normalize("\u01f0") == ["\u01f0"]


@pytest.mark.parametrize(
    "text",
    ["infor-\nmation", "infor-  \n  mation", "infor\u2010\nmation", "infor\u2011\nmation", "infor-\t\n\tmation", "infor-\r\nmation"],
)
def test_m4_line_break_hyphen_rejoins(text):
    assert normalize(text) == ["information"]


def test_m4_ordinary_hyphen_splits_and_soft_hyphen_vanishes():
    assert normalize("well-known") == ["well", "known"]
    assert normalize("infor\u00admation") == ["information"]


def test_m5_code_and_non_ascii_tokens():
    assert normalize("String::from") == ["string", "from"]
    assert normalize("Rc<T>") == ["rc", "t"]
    assert normalize("snake_case") == ["snake_case"]
    assert normalize("Straße") == ["strasse"]
    assert normalize("José Müller") == ["josé", "müller"]


@pytest.mark.parametrize("text", ["", "   \n\t", "—...!?", '“”'])
def test_m6_empty_and_punctuation_only(text):
    assert normalize(text) == []


def test_p1_matcher_import_leaves_rag_out():
    code = "import analytics.matcher, sys; assert 'rag' not in sys.modules"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
