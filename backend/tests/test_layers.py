"""Guard for the import rule (AGENTS.md, "Rules that must not be broken").

    models    imports nothing else from the application
    domain    may import models
    engine    may import models and domain
    learning  may import models, domain and engine
    audit     may import models

So ground truth (`app.sim`) and all I/O packages are unreachable from the layers that decide,
and the audit log knows nothing about how decisions are made: it stores and verifies events.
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
    "audit": {"models", "audit"},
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


# The pure layers (engine, learning) may not reach for these: a clock, randomness, generated
# ids, the file system, the network or a database. Each would make a replayed decision
# differ from the original.
IMPURE_MODULES = {
    "time",
    "random",
    "secrets",
    "uuid",
    "os",
    "pathlib",
    "io",
    "shutil",
    "tempfile",
    "socket",
    "subprocess",
    "sqlite3",
    "urllib",
    "http",
    "requests",
    "httpx",
    "anthropic",
}
IMPURE_CALLS = {"now", "utcnow", "today", "open", "read_text", "write_text", "default_rng"}
PURE_PACKAGES = ("engine", "learning")


def _impurities(source: str) -> set[str]:
    """Names in the source that break purity: imported modules and called functions."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names if _is_impure_module(alias.name))
        elif isinstance(node, ast.ImportFrom) and node.module:
            if _is_impure_module(node.module):
                found.add(node.module)
        elif isinstance(node, ast.Call):
            function = node.func
            name = function.attr if isinstance(function, ast.Attribute) else None
            if isinstance(function, ast.Name):
                name = function.id
            if name in IMPURE_CALLS:
                found.add(f"{name}()")
        elif isinstance(node, ast.Attribute) and node.attr == "random":
            found.add(".random")
    return found


def _is_impure_module(name: str) -> bool:
    return name.split(".")[0] in IMPURE_MODULES


def test_purity_scanner_sees_clock_randomness_and_io() -> None:
    source = (
        "import uuid\n"
        "from pathlib import Path\n"
        "from datetime import datetime\n"
        "import numpy as np\n"
        "def stage(state):\n"
        "    stamp = datetime.now()\n"
        "    noise = np.random.normal()\n"
        "    return open('x').read()\n"
    )

    assert _impurities(source) == {"uuid", "pathlib", "now()", ".random", "open()"}
    # Importing the datetime type, or numpy, is not by itself impure.
    assert _impurities("from datetime import datetime\nimport numpy as np\n") == set()


@pytest.mark.parametrize("package", PURE_PACKAGES)
def test_pure_layers_have_no_clock_randomness_or_io(package: str) -> None:
    violations = [
        f"{path.relative_to(APP).as_posix()} uses {name}"
        for path in sorted((APP / package).rglob("*.py"))
        for name in sorted(_impurities(path.read_text(encoding="utf-8")))
    ]

    assert not violations, "Purity rule broken:\n  " + "\n  ".join(violations)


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
