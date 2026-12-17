import json

HASH = "a" * 64
HASH_B = "b" * 64


def item(**overrides) -> dict:
    base = {
        "id": "k8s-003",
        "question": "What happens to a Pod's containers when the Pod is deleted?",
        "golden_answer": "They are terminated after a grace period.",
        "type": "single_fact",
        "evidence": [{"doc_hash": HASH, "text": "containers are terminated"}],
        "tags": ["pods", "lifecycle"],
        "provenance": "human",
    }
    base.update(overrides)
    return base


def line(d: dict) -> str:
    return json.dumps(d)


def without(d: dict, *keys: str) -> dict:
    return {k: v for k, v in d.items() if k not in keys}


def raw_line(**overrides) -> str:
    return line(item(**overrides))
