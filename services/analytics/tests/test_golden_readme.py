"""evals/golden.README.md (feature 6, K1): the authoring workflow, checklist and guardrail exist."""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
README = REPO / "evals" / "golden.README.md"


def _sections() -> dict[str, str]:
    text = README.read_text()
    parts = re.split(r"^## (.+)$", text, flags=re.MULTILINE)
    return {parts[i].strip(): parts[i + 1] for i in range(1, len(parts), 2)}


def test_readme_has_the_required_sections():  # K1
    names = list(_sections())

    for expected in (
        "Workflow",
        "Review checklist",
        "Guardrail",
        "Mistakes lint catches",
        "Freeze rule",
        "NIST floor",
        "Frozen golden version",
    ):
        assert any(name.startswith(expected) for name in names), f"missing section: {expected}"


def test_workflow_names_every_step_and_says_move_not_copy():  # K1
    workflow = next(body for name, body in _sections().items() if name.startswith("Workflow"))

    for step in ("corpus text", "golden.drafts.jsonl", "provenance: draft", "lint --drafts", "golden show", "move"):
        assert step in workflow.lower(), f"workflow does not mention {step}"
    assert "not copy" in workflow
    assert "synthetic_reviewed" in workflow and "human" in workflow


def test_checklist_has_the_seven_review_items():  # K1
    checklist = next(body for name, body in _sections().items() if name.startswith("Review checklist"))
    items = [line for line in checklist.splitlines() if line.startswith("- [ ] ")]
    lowered = checklist.lower()

    assert len(items) == 7
    for keyword in (
        "answerable from the evidence alone",
        "says nothing beyond",
        "smallest passage",
        "corpus text",
        "distinctive wording",
        "5-word",
        "unanswerable",
        "negatives.jsonl",
        "page header",
        "table",
        "public corpus text only",
        "client data",
        "hostnames",
        "credentials",
    ):
        assert keyword in lowered, f"checklist does not mention {keyword}"


def test_readme_names_the_two_mistakes_lint_catches():  # K1
    mistakes = next(body for name, body in _sections().items() if name.startswith("Mistakes lint catches"))

    assert "provenance: draft" in mistakes and "golden file" in mistakes
    assert "both files" in mistakes and "copy" in mistakes


def test_freeze_rule_ties_runs_to_the_golden_version():  # K1
    freeze = next(body for name, body in _sections().items() if name.startswith("Freeze rule"))

    assert "new golden version" in freeze and "1b" in freeze


def test_placeholders_for_later_features_are_marked():  # K1
    sections = _sections()
    nist = next(body for name, body in sections.items() if name.startswith("NIST floor"))
    frozen = next(body for name, body in sections.items() if name.startswith("Frozen golden version"))

    assert "#10a" in nist
    assert "feature 11" in frozen and "corpus_hash" in frozen
