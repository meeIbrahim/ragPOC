import ast
import importlib.util
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "analytics"


def test_g1_stubs_import_from_the_analytics_package():
    from analytics.generated import rag_pb2, rag_pb2_grpc

    assert hasattr(rag_pb2_grpc, "RagEngineServiceStub")
    assert rag_pb2.NAMESPACE_EVAL != rag_pb2.NAMESPACE_USER
    source = (SRC / "generated" / "rag_pb2_grpc.py").read_text(encoding="utf-8")
    # protoc writes a bare `import rag_pb2`; the Makefile sed must have rewritten it
    assert "\nimport rag_pb2 as rag__pb2\n" not in source
    assert "from analytics.generated import rag_pb2 as rag__pb2" in source


@pytest.mark.skipif(importlib.util.find_spec("generated") is None, reason="rag-service (golden group) not installed")
def test_g2_both_stub_copies_carry_the_same_descriptor():
    # Both copies register rag.proto in the default descriptor pool; that only works while they are
    # identical, so regenerating one copy without the other must fail here (spec edge case 11).
    from generated import rag_pb2 as recipe_pb2

    from analytics.generated import rag_pb2

    assert rag_pb2.DESCRIPTOR.serialized_pb == recipe_pb2.DESCRIPTOR.serialized_pb


def _imported_modules(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module)
    return names


@pytest.mark.parametrize("module", ["config.py", "recipe_client.py", "ingest_driver.py", "readiness.py", "collect.py", "score.py", "executor.py", "api/app.py", "api/service.py", "api/views.py", "api/errors.py", "api/sha.py", "api/serve.py"])
def test_g3_runtime_modules_never_import_rag_service(module):
    # The analytics image builds without the golden group, so runtime code must not need rag-service.
    forbidden = [
        name for name in _imported_modules(SRC / module)
        if name.split(".")[0] in ("rag", "generated")
    ]
    assert forbidden == []
