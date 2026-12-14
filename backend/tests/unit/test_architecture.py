"""Regla de dependencias: el motor físico no depende del resto de la aplicación."""

from __future__ import annotations

import ast
from pathlib import Path

import rovlab.physics

PHYSICS_DIR = Path(rovlab.physics.__file__).parent
FORBIDDEN_THIRD_PARTY = {"fastapi", "sqlalchemy", "pydantic", "starlette", "alembic"}


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
    return found


def test_physics_only_imports_itself_and_allowed_libraries() -> None:
    offenders: list[str] = []
    for path in PHYSICS_DIR.rglob("*.py"):
        for module in _imports(path):
            top = module.split(".")[0]
            if top == "rovlab" and not module.startswith("rovlab.physics"):
                offenders.append(f"{path.name}: {module}")
            if top in FORBIDDEN_THIRD_PARTY:
                offenders.append(f"{path.name}: {module}")
    assert not offenders, offenders
