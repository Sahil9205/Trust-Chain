# Working rules for coding agents

TrustChain AI is a self-auditing loan-underwriting decision engine built for hackathon challenge SNH-AI-05. Read this file first, then the documents below.

## Read before changing anything

| Document | Read it for |
|---|---|
| `docs/PLAN.md` | The reconciled plan and the numbered design decisions (D1–D24). Where it disagrees with an older prompt, the plan wins. |
| `docs/ARCHITECTURE.md` | Layers, the import rule, the pipeline, the audit chain |
| `docs/phases/PHASE_N_*.md` | Scope, tests and acceptance gate of the phase you are asked to build |
| `docs/PROGRESS.md` | What is actually done and verified |
| `docs/MODULES.md` | What each module is for |

`docs/` is listed in `.gitignore` by the repository owner's choice: these are local working documents and are not committed. Do not link to them from files that are committed (such as `README.md`).

## Process

1. Work on one phase at a time, and only when the user starts it.
2. Inspect existing code before creating, changing or deleting files. The owner also commits to this repository directly, so re-check a file's current state right before overwriting it.
3. Keep the application runnable. Write tests alongside code.
4. At the end of a phase: run its acceptance gate, fix failures, update `docs/PROGRESS.md` and `docs/MODULES.md`, then report what was built, how to verify it, actual test results, deviations and known gaps.
5. If a task passes twice its estimate, stop and propose a cut (order in `docs/PLAN.md` section 7).
6. The repository owner makes every git commit and push. Never run `git commit` or `git push`. At the end of a phase, give the owner the exact commands to commit that phase, after checking with `git add -A --dry-run` what they would stage.

## Rules that must not be broken

- The deterministic engine decides. An LLM may extract claims, judge text contradictions and write explanations. It never computes a probability, applies policy or chooses the label.
- `app/engine` and `app/learning` are pure: no clock, no random numbers, no ids generated inside, no file, database or network access. They import only `app/models` and `app/domain` (`learning` may import `engine`). All I/O is in `audit`, `llm`, `sim`, `services` and the entry points.
- Ground truth exists only in `app/sim`. It reaches the rest of the system through outcome and verification events.
- Cohort H is never used for fitting or for tuning thresholds.
- The event log is append-only. Describe it as tamper-evident, never as immutable or as a blockchain.
- Every number shown anywhere is computed from data. Never type a metric by hand, and never report a test result, screenshot or deployment that did not happen.
- The application must run with no API key and no internet (`LLM_PROVIDER=mock`).
- No secrets, `.env` files or databases in git.

## Testing rules

Every module gets unit tests, and every test must be worth having.

Where tests live

- Tests mirror the source tree: `app/engine/resolve.py` → `tests/engine/test_resolve.py`. Write the test file in the same phase as the module.
- `tests/test_layout.py` fails if a module has no test file. A module with no logic of its own (pure data declarations, a one-line lookup) may be listed in its `EXEMPT` table with the reason. Do not add an exemption to avoid writing a test, and do not add an empty test file to satisfy the guard.
- Tests that cross several modules (HTTP round trips, the injection test, the experiment smoke run) go in `tests/integration/`.

What makes a test relevant

- It checks a behaviour the spec, a phase doc or a caller relies on, or a failure that could really happen: a boundary at a threshold, an invalid input, an invariant such as purity or determinism.
- Its expected value is worked out by hand or from the spec, never copied from the function's own output.
- It would fail if the behaviour broke. If you cannot name the bug a test catches, delete it.

What not to write

- Tests of the framework or library (that Pydantic stores a field, that FastAPI routes a path).
- Tests that restate the implementation, or assert a constant equals itself.
- Tests where everything is mocked, so they pass whatever the code does.
- One test per getter. One test per behaviour is the unit.

For each function with logic, cover the normal case, the boundary (both sides of every threshold or tolerance) and the invalid or missing-input case. Statistical tests use fixed seeds and a stated tolerance.

## Commands

Run from the repository root. `make <task>` and `.\tasks.ps1 <task>` are wrappers around the same script.

| Task | Command |
|---|---|
| Install everything | `python scripts/tasks.py install` |
| Start API (:8000) and UI (:3000) | `python scripts/tasks.py dev` |
| All checks | `python scripts/tasks.py test` |
| Backend tests only | `cd backend`, then `.venv\Scripts\python -m pytest` (Windows) or `.venv/bin/python -m pytest` |
| Backend CLI | `cd backend`, then `<venv python> -m app.cli <command>` |

## Code standards

- Python: type hints everywhere, Pydantic v2 models at every boundary, `ruff check` and `ruff format` clean (line length 100).
- Routes contain no business logic: parse, call a service, return a response model.
- Configuration comes only from `app/config.py` (environment variables).
- TypeScript: strict mode, `npm run lint` and `npm run typecheck` clean. No metric values typed into components.
- Development is on Windows with PowerShell; keep paths in `pathlib` and scripts cross-platform.
- The root `.gitignore` is the standard Python template. It ignores any folder named `lib`, `build`, `dist`, `var`, `parts`, `downloads`, `target` or `env`, and files such as `*.log` and `*.spec`. When adding a folder, confirm it is tracked with `git check-ignore -v <path>` (`frontend/lib` needed an explicit exception).
