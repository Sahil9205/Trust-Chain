"""Project task runner. Standard library only, so it runs before anything is installed.

    python scripts/tasks.py install      create backend/.venv, install backend and frontend deps
    python scripts/tasks.py dev          start the API (:8000) and the UI (:3000) together
    python scripts/tasks.py test         backend tests + lint, frontend lint + type check
    python scripts/tasks.py seed         generate cohorts            (Phase 1)
    python scripts/tasks.py experiment   run the evaluation pipeline (Phase 4)
    python scripts/tasks.py demo         prepare and launch the demo (Phase 8)

Options after `seed`, `experiment` or `demo` are passed on to the backend command line,
for example `python scripts/tasks.py experiment --fast --reset`.

`make <task>` and `.\\tasks.ps1 <task>` are thin wrappers around this file. With make,
options go in ARGS: `make experiment ARGS="--fast --reset"`.
"""

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND = REPO_ROOT / "backend"
FRONTEND = REPO_ROOT / "frontend"
IS_WINDOWS = os.name == "nt"
VENV_PYTHON = BACKEND / ".venv" / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")

API_PORT = 8000
UI_PORT = 3000


def _npm() -> str:
    npm = shutil.which("npm")
    if npm is None:
        sys.exit("npm was not found on PATH. Install Node.js 20 or newer.")
    return npm


def _run(cmd: list[str], cwd: Path) -> int:
    print(f"\n$ {' '.join(cmd)}    (in {cwd.relative_to(REPO_ROOT)})", flush=True)
    return subprocess.run(cmd, cwd=cwd, check=False).returncode


def _require_installed(frontend: bool = True) -> None:
    missing = []
    if not VENV_PYTHON.exists():
        missing.append("backend/.venv")
    if frontend and not (FRONTEND / "node_modules").exists():
        missing.append("frontend/node_modules")
    if missing:
        sys.exit(f"Missing {', '.join(missing)}. Run: python scripts/tasks.py install")


def install() -> int:
    if not VENV_PYTHON.exists():
        code = _run([sys.executable, "-m", "venv", ".venv"], BACKEND)
        if code != 0:
            return code
    steps = [
        ([str(VENV_PYTHON), "-m", "pip", "install", "--upgrade", "pip"], BACKEND),
        ([str(VENV_PYTHON), "-m", "pip", "install", "-e", ".[dev]"], BACKEND),
        ([_npm(), "ci" if (FRONTEND / "package-lock.json").exists() else "install"], FRONTEND),
    ]
    for cmd, cwd in steps:
        code = _run(cmd, cwd)
        if code != 0:
            return code
    return 0


def test() -> int:
    """Run every check and report all failures, instead of stopping at the first."""
    _require_installed()
    python, npm = str(VENV_PYTHON), _npm()
    checks = [
        ("backend tests", [python, "-m", "pytest"], BACKEND),
        ("backend lint", [python, "-m", "ruff", "check", "."], BACKEND),
        ("backend format", [python, "-m", "ruff", "format", "--check", "."], BACKEND),
        ("frontend lint", [npm, "run", "lint"], FRONTEND),
        ("frontend types", [npm, "run", "typecheck"], FRONTEND),
        ("frontend tests", [npm, "run", "test"], FRONTEND),
    ]
    failed = [name for name, cmd, cwd in checks if _run(cmd, cwd) != 0]
    print()
    if failed:
        print(f"FAILED: {', '.join(failed)}")
        return 1
    print(f"All {len(checks)} checks passed.")
    return 0


def cli(command: str, arguments: list[str]) -> int:
    """Forward a task and its options to the backend CLI (python -m app.cli <command> ...)."""
    _require_installed(frontend=False)
    return _run([str(VENV_PYTHON), "-m", "app.cli", command, *arguments], BACKEND)


def _spawn(cmd: list[str], cwd: Path) -> subprocess.Popen[bytes]:
    # Each server gets its own process group so Ctrl+C reaches only this script,
    # which then stops both process trees itself.
    if IS_WINDOWS:
        return subprocess.Popen(cmd, cwd=cwd, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    return subprocess.Popen(cmd, cwd=cwd, start_new_session=True)


def _stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    if IS_WINDOWS:
        # npm starts node as a child; /T ends the whole tree.
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False
        )
    else:
        os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()


def dev() -> int:
    _require_installed()
    api_cmd = [
        str(VENV_PYTHON), "-m", "uvicorn", "app.main:create_app", "--factory",
        "--reload", "--port", str(API_PORT),
    ]  # fmt: skip
    ui_cmd = [_npm(), "run", "dev", "--", "--port", str(UI_PORT)]

    print(f"API  http://localhost:{API_PORT}/docs")
    print(f"UI   http://localhost:{UI_PORT}")
    print("Press Ctrl+C to stop both.\n", flush=True)

    servers = {"api": _spawn(api_cmd, BACKEND), "ui": _spawn(ui_cmd, FRONTEND)}
    try:
        while True:
            for name, process in servers.items():
                code = process.poll()
                if code is not None:
                    # A dev server should never exit on its own, so this is always a failure.
                    print(f"\n{name} server exited with code {code}; stopping the other.")
                    return code or 1
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nStopping servers...")
        return 0
    finally:
        for process in servers.values():
            _stop(process)


def demo(forwarded: list[str]) -> int:
    """Install if needed, prepare the demo database, then start both servers."""
    if not VENV_PYTHON.exists() or not (FRONTEND / "node_modules").exists():
        code = install()
        if code != 0:
            return code
    code = cli("demo", forwarded)
    if code != 0:
        return code
    print("\nStarting API and UI...\n", flush=True)
    return dev()


def main() -> int:
    parser = argparse.ArgumentParser(description="TrustChain AI project tasks")
    parser.add_argument("task", choices=["install", "dev", "test", "seed", "experiment", "demo"])
    # Anything after the task goes to the backend CLI: `tasks.py experiment --fast --reset`.
    arguments, forwarded = parser.parse_known_args()
    task = arguments.task

    if task in ("install", "dev", "test"):
        if forwarded:
            parser.error(f"'{task}' takes no options: {' '.join(forwarded)}")
        return {"install": install, "dev": dev, "test": test}[task]()
    if task == "demo":
        return demo(forwarded)
    return cli(task, forwarded)


if __name__ == "__main__":
    sys.exit(main())
