# TrustChain AI

A self-auditing decision engine for unsecured personal-loan underwriting (hackathon
challenge **SNH-AI-05**). For every application it collects multi-source evidence,
resolves conflicts with source reliability, applies policy and a calibrated risk
model, and stores a complete decision trace in a tamper-evident, hash-chained event
log. Outcomes feed a learning loop that updates reliabilities and calibration; a
held-out cohort measures whether that helped.

**All data is synthetic.** Results say nothing about real-world lending performance.

## Quick start

```bash
python scripts/tasks.py install   # once: backend/.venv + frontend deps
python scripts/tasks.py demo      # seed + experiment (fast) + API :8000 + UI :3000
```

On Windows, `.\tasks.ps1 demo` is the same. No API key and no network after install
(`LLM_PROVIDER=mock`).

| | |
|---|---|
| UI | http://localhost:3000 |
| API docs | http://localhost:8000/docs |

## What it does

```mermaid
flowchart LR
    UI[Officer console] --> API[FastAPI]
    API --> SVC[Services]
    SVC --> ENG[Pure engine]
    SVC --> LRN[Pure learning]
    SVC --> AUD[(Hash-chained SQLite)]
    SVC --> LLM[Mock or Anthropic]
    ENG --> DOM[Domain pack + policy YAML]
```

- **Deterministic engine decides.** An LLM may extract claims from notes, judge text
  contradictions, and write explanations. It never computes a probability, applies
  policy, or chooses APPROVE / REFER / REJECT.
- **Every decision is a trace**: evidence, provenance, conflicts, resolution, missing
  checks, policy, risk, calibration, confidence, reasons, optional LLM explanation.
- **Audit log** is append-only and hash-chained (tamper-evident, not a blockchain).
- **Learning** updates Beta source reliabilities and an isotonic calibrator from
  shadow-mode outcomes on cohort L; evaluation is only on held-out cohort H.

## Stack

| Layer | Choice |
|---|---|
| Engine / learning | Python 3.11+, Pydantic v2, LangGraph, scikit-learn |
| API | FastAPI + SQLite event store |
| UI | Next.js 15, TypeScript, Tailwind, SWR, React Flow, Recharts |
| LLM | Mock by default; optional Anthropic |

## Run, test, experiment

```bash
python scripts/tasks.py install
python scripts/tasks.py dev          # API + UI without re-running the experiment
python scripts/tasks.py test         # pytest, ruff, frontend lint/typecheck/vitest
python scripts/tasks.py seed         # cohorts S / L / H under data/cohorts/
python scripts/tasks.py experiment --reset   # full evaluation → results/experiment.json
```

`make <task>` and `.\tasks.ps1 <task>` wrap the same script. Options for seed /
experiment / demo go after the task (Make: `ARGS="--fast --reset"`).

From `backend/` with the venv:

```bash
python -m app.cli decide H-0001
python -m app.cli verify
python -m app.cli replay --all
python -m app.cli report
python -m app.cli wow-pair
```

## Environment

Copy [.env.example](.env.example) only if you need overrides. Defaults work offline.

| Variable | Default | Meaning |
|---|---|---|
| `APP_ENV` | `dev` | `prod` disables the audit tamper demo |
| `LLM_PROVIDER` | `mock` | `anthropic` needs key + `pip install -e ".[llm]"` |
| `DB_PATH` | `data/trustchain.db` | Audit log |
| `CORS_ORIGINS` | `http://localhost:3000` | Browser origin(s) |
| `POLICY_PACK_PATH` | `policy_packs/loan_v1.yaml` | Active domain pack |

Frontend: `frontend/.env.example` → `NEXT_PUBLIC_API_URL` (default `http://localhost:8000`).
Fixture-only UI: `NEXT_PUBLIC_USE_FIXTURES=1`.

## Evaluation (measured)

Numbers below are from the committed [`results/experiment.json`](results/experiment.json)
(generated 2026-12-05, 1,000 bootstrap resamples, cohorts S=800 / L=300 / H=300).
`make demo` uses a **fast** experiment (200 resamples) by default so the UI starts
sooner: **point estimates match** a full run; confidence intervals are wider. For
intervals that match this README exactly, run `python scripts/tasks.py experiment --reset`.

| Metric on held-out H | v0 | v1 | Δ (v1 − v0) | 95% CI excludes 0? |
|---|---:|---:|---:|---|
| ECE | 0.0324 | 0.0317 | −0.0007 | **No** (CI [−0.0282, +0.0212]) |
| Brier | 0.0940 | 0.1036 | +0.0095 | **Yes** (worse; CI [+0.0025, +0.0162]) |
| AUC | 0.778 | 0.735 | — | (no bootstrap CI in file) |

Learning did **not** improve the held-out result. Ablations point at the calibration
step overfitting on 300 L outcomes. Attribution on L: 35 confident misses; 31
irreducible risk, 3 missing verification, 1 stale bureau. **No wow-pair** met the
stated criteria (every v0 approve-that-defaulted miss was irreducible risk).

Caveats the judges should hear:

- Shadow-mode learning observes outcomes for every applicant; a production lender does
  not observe rejects.
- Initial reliability priors are deliberately naive (experimental design).
- The audit log is tamper-evident, not tamper-proof; a full consistent rewrite is
  caught only if a head hash was anchored elsewhere.
- Effect sizes are reported with intervals; where an interval includes zero, we say so.

## Demo video

Three-minute walkthrough: Overview KPIs (honest “learning did not help”) → decision
with conflict (Rohan / conflict row) → graph + counterfactuals → Learning page →
Audit verify (and tamper demo only in `APP_ENV=dev`). **Link:** _Sahil adds the
public URL after recording_ (video file stored outside this repository).

## Deployment

| Part | Target | Notes |
|---|---|---|
| Backend | Container host (e.g. Railway) via [`backend/Dockerfile`](backend/Dockerfile) | `APP_ENV=prod`, `LLM_PROVIDER=mock`, `CORS_ORIGINS` = frontend URL. Volume optional; without one the entrypoint seeds + fast-experiments on first start. |
| Frontend | Vercel | `NEXT_PUBLIC_API_URL` = backend URL |

**Status:** deployment account actions are owner-operated. **Fallback taken for
submission readiness:** local `make demo` + recorded video. Deploy when accounts and
a public remote are ready; until then the README states deployment is not completed.

```bash
# Backend image (from repo root)
docker build -f backend/Dockerfile -t trustchain-api .
docker run --rm -p 8000:8000 -e APP_ENV=prod -e CORS_ORIGINS=https://YOUR_UI \
  -v trustchain-data:/app/data trustchain-api
```

## Second domain (stub)

[`policy_packs/insurance_stub.yaml`](policy_packs/insurance_stub.yaml) plus
`InsuranceDomainPack` registers a second domain through the same pipeline. It is a
scalability demonstration, not a real insurance product.

## Limitations and cuts

- Synthetic data only; not a credit-decisioning product.
- Evidence acquisition loop and live document OCR were cut.
- Insurance pack is a stub.
- Throughput figures live in architecture notes after `backend/scripts/bench_throughput.py`
  is run on the demo machine.

## License / challenge

Built for SNH-AI-05. See challenge brief for submission rules.
