# TrustChain AI

A self-auditing decision engine for unsecured personal-loan underwriting, built for hackathon challenge SNH-AI-05. For every decision it records the evidence used, the conflicts found, the uncertainty, the policy checks and the outcome in a tamper-evident log, and it learns from outcomes.

**Status: under construction.** Built so far: the project scaffold (an API with a health endpoint and a UI page that checks it), the data models, the loan policy pack, and the simulator that generates the synthetic applicants. The decision engine is next. This README is completed in the final phase.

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

No API key is needed. Configuration is optional; see [.env.example](.env.example).
