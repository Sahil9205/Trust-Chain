"""Guard for the project rule: every module has a unit-test file that mirrors its path.

    app/engine/resolve.py   ->   tests/engine/test_resolve.py

A module without logic of its own may be exempt, but only with a stated reason.
This guard checks that a test file exists; whether the tests in it are worth having
is a review question (see "Testing rules" in AGENTS.md).
"""

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
APP = BACKEND / "app"
TESTS = BACKEND / "tests"

# module path relative to app/ -> why it has no test file of its own
EXEMPT: dict[str, str] = {
    "api/deps.py": "one-line lookup of app.state; exercised by every route test",
    "models/events.py": "data declaration only until Phase 3 adds the hash chain around it",
}


def _modules() -> list[str]:
    return sorted(
        path.relative_to(APP).as_posix() for path in APP.rglob("*.py") if path.name != "__init__.py"
    )


def _test_file_for(module: str) -> Path:
    relative = Path(module)
    return TESTS / relative.parent / f"test_{relative.name}"


def test_every_module_has_a_test_file_or_a_stated_reason() -> None:
    missing = [
        f"{module} -> expected {_test_file_for(module).relative_to(BACKEND).as_posix()}"
        for module in _modules()
        if module not in EXEMPT and not _test_file_for(module).exists()
    ]

    assert not missing, "Modules without a test file:\n  " + "\n  ".join(missing)


def test_exemptions_are_current() -> None:
    modules = set(_modules())
    stale = [module for module in EXEMPT if module not in modules]
    redundant = [module for module in EXEMPT if _test_file_for(module).exists()]

    assert not stale, f"Exempt modules that no longer exist: {stale}"
    assert not redundant, f"Exempt modules that now have a test file: {redundant}"
