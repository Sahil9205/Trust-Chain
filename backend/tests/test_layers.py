"""Guard for the import rule (AGENTS.md, "Rules that must not be broken").

    models    imports nothing else from the application
    domain    may import models
    engine    may import models and domain
    learning  may import models, domain and engine

So ground truth (`app.sim`) and all I/O packages are unreachable from the layers that decide.
"""

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"

# package -> application packages it may import (itself included)
ALLOWED: dict[str, set[str]] = {
    "models": {"models"},
    "domain": {"models", "domain"},
    "engine": {"models", "domain", "engine"},
    "learning": {"models", "domain", "engine", "learning"},
}


def _app_packages_imported(source: str) -> set[str]:
    """Top-level packages under `app` that the source imports, in either import form."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "app":
                names.update(f"app.{alias.name}" for alias in node.names)
            else:
                names.add(node.module)
    return {name.split(".")[1] for name in names if name.startswith("app.")}


def test_import_scanner_sees_every_import_form() -> None:
    source = (
        "import numpy\n"
        "import app.sim.generator\n"
        "from app.audit import store\n"
        "from app import services\n"
        "def late():\n"
        "    from app.llm.client import complete\n"
    )

    assert _app_packages_imported(source) == {"sim", "audit", "services", "llm"}


@pytest.mark.parametrize("package", sorted(ALLOWED))
def test_layer_imports_only_what_it_is_allowed_to(package: str) -> None:
    violations = [
        f"{path.relative_to(APP).as_posix()} imports app.{imported}"
        for path in sorted((APP / package).rglob("*.py"))
        for imported in sorted(
            _app_packages_imported(path.read_text(encoding="utf-8")) - ALLOWED[package]
        )
    ]

    assert not violations, "Import rule broken:\n  " + "\n  ".join(violations)
