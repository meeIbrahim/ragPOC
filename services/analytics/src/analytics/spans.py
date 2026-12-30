"""Matched spans for the S3 question drawer (epic 4 #2, spec D1/A6, plan PD2).

Which characters of a retrieved chunk share a 3-gram with the question's evidence. Uses the
scorer's own normalisation and n-gram size, so a highlight means what coverage means. Standard
library and `matcher` only, like matcher.py. Scoring is unchanged, so MATCHER_VERSION is too.
"""

from collections.abc import Sequence

from analytics.matcher import N, grams, normalize, normalize_spans


def matched_spans(text: str, evidence_texts: Sequence[str]) -> list[list[int]]:
    """Sorted, disjoint [start, end) ranges into `text`. Each run of consecutive tokens that lie in
    an evidence 3-gram becomes one range, from the first token's start to the last token's end."""
    evidence_grams: set[tuple[str, ...]] = set()
    for evidence in evidence_texts:
        evidence_grams |= grams(normalize(evidence))
    if not evidence_grams:
        return []
    spans = normalize_spans(text)
    tokens = [token for token, _, _ in spans]
    marked = [False] * len(tokens)
    for i in range(len(tokens) - N + 1):
        if tuple(tokens[i : i + N]) in evidence_grams:
            for j in range(i, i + N):
                marked[j] = True
    ranges: list[list[int]] = []
    previous = False
    for (_, start, end), is_marked in zip(spans, marked):
        if is_marked and previous:
            ranges[-1][1] = end
        elif is_marked:
            ranges.append([start, end])
        previous = is_marked
    return ranges
