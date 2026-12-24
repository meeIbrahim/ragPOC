import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "analytics"


def ranx_imports(root: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        if "generated" in path.relative_to(root).parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            found += [
                f"{path.relative_to(root)}: {name}"
                for name in names
                if name.split(".")[0] == "ranx"
            ]
    return found


def test_p3_runtime_code_never_imports_ranx():
    # E4: ranx (and numba) are a test-only reference; the analytics image builds without them.
    assert ranx_imports(SRC) == []


def test_p3_guard_sees_a_planted_import(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("import ranx\n", encoding="utf-8")
    (tmp_path / "pkg" / "b.py").write_text(
        "from ranx.metrics import hit_rate\n", encoding="utf-8"
    )
    (tmp_path / "pkg" / "c.py").write_text("import ranxx\n", encoding="utf-8")
    assert ranx_imports(tmp_path) == ["pkg/a.py: ranx", "pkg/b.py: ranx.metrics"]
