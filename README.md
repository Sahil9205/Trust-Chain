# TrustChain AI

A self-auditing decision engine for unsecured personal-loan underwriting, built for hackathon challenge SNH-AI-05. For every decision it records the evidence used, the conflicts found, the uncertainty, the policy checks and the outcome in a tamper-evident log, and it learns from outcomes.

**Status: under construction.** Built so far: the project scaffold (an API with a health endpoint and a UI page that checks it), the data models, the loan policy pack, the simulator that generates the synthetic applicants, the deterministic decision engine, which turns an application and its evidence into a decision with a complete trace, and the audit log: every application, decision and parameter version is an event in an append-only, hash-chained SQLite log that can be verified, and every stored decision can be replayed from its recorded inputs. Learning from outcomes is next. This README is completed in the final phase.

All data in this project is synthetic. Nothing here claims real-world lending performance.

## Requirements

- Python 3.11 or newer (developed on 3.13)
- Node.js 20 or newer

## Run it

```bash
python scripts/tasks.py install   # creates backend/.venv, installs backend and frontend dependencies
python scripts/tasks.py dev       # API on http://localhost:8000/docs, UI on http://localhost:3000
python scripts/tasks.py test      # backend tests and lint, frontend lint and type check
python scripts/tasks.py seed      # generates the three synthetic cohorts in data/cohorts/ and prints their statistics
```

`make <task>` (with GNU make) and `.\tasks.ps1 <task>` (PowerShell) run the same script.

After `seed`, decide applications from the command line (from `backend/`, using the Python in `backend/.venv`). Decisions are stored in the audit log, `data/trustchain.db`:

```bash
python -m app.cli decide H-0001                        # decides, stores and prints the full decision trace as JSON
python -m app.cli decide --cohort H --n 20 --summary   # a table of 20 decisions and the count of each label
python -m app.cli verify                               # checks the hash chain: ok, events checked, head hash
python -m app.cli replay <trace_id>                    # recomputes a stored decision and compares it with the log
python -m app.cli replay --all                         # the same for every stored decision
```

Deciding the same application again under the same parameter version returns the stored decision and adds nothing to the log. `verify` and `replay` exit with a non-zero code when the chain is broken or a replay does not match.

The log is tamper-evident, not tamper-proof: changing or removing a stored event is detected and located, but someone who rewrites every event from that point on produces a chain that verifies again. That is only detectable by comparing the head hash with a copy kept elsewhere.

No API key is needed. Configuration is optional; see [.env.example](.env.example).
