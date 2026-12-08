# TrustChain AI

**A self-auditing decision engine for unsecured personal-loan underwriting** (Hackathon challenge **SNH-AI-05**).

**Live Officer Console:** [trust-chain-sandy.vercel.app](https://trust-chain-sandy.vercel.app/)

<p align="center">
  <a href="https://trust-chain-sandy.vercel.app/"><kbd>&nbsp;🌐 Live App&nbsp;</kbd></a>
  <a href="#quick-start"><kbd>&nbsp;Quick Start&nbsp;</kbd></a>
  <a href="#core-design-principles"><kbd>&nbsp;Design Principles&nbsp;</kbd></a>
  <a href="#architecture-and-decision-pipeline"><kbd>&nbsp;Architecture &amp; Pipeline&nbsp;</kbd></a>
  <a href="#officer-console"><kbd>&nbsp;Officer Console&nbsp;</kbd></a>
  <a href="#measured-evaluation"><kbd>&nbsp;Evaluation&nbsp;</kbd></a>
  <a href="#testing-cli-and-benchmarks"><kbd>&nbsp;Tests &amp; CLI&nbsp;</kbd></a>
  <a href="#repository-structure"><kbd>&nbsp;Repo Structure&nbsp;</kbd></a>
  <a href="#configuration-and-deployment"><kbd>&nbsp;Config &amp; Deploy&nbsp;</kbd></a>
  <a href="#documentation"><kbd>&nbsp;Docs&nbsp;</kbd></a>
  <a href="#demo-video-and-limitations"><kbd>&nbsp;Demo &amp; Limits&nbsp;</kbd></a>
</p>

TrustChain AI collects multi-source evidence for each loan application, detects and resolves contradictions using learned source reliability, applies declarative policy rules and a calibrated risk model, and records every step in a tamper-evident, hash-chained SQLite audit log. Repayments and random verification audits feed an offline learning loop—and a held-out evaluation cohort measures honestly whether learning helped or hurt.

> **Synthetic Data Notice:** All applicants, documents, claims, and repayment outcomes in this repository are synthetic ([`backend/app/sim`](backend/app/sim)). Measured metrics describe the simulator, not a real-world loan portfolio.

---

## Quick Start

**Offline, zero API key.** Requires **Python 3.11+** and **Node.js 20+** (`LLM_PROVIDER=mock`).

```bash
python scripts/tasks.py install   # creates backend/.venv and installs backend + frontend deps
python scripts/tasks.py demo      # seeds cohorts, runs fast experiment, starts API (:8000) & UI (:3000)
```

On Windows PowerShell, `.\tasks.ps1 demo` runs the same command (or `make demo` on Unix).

| Surface | URL |
|---|---|
| Live Officer Console (Vercel) | https://trust-chain-sandy.vercel.app/ |
| Local Officer Console (Next.js) | http://localhost:3000 |
| Local API Docs (FastAPI Swagger) | http://localhost:8000/docs |

**UI-only fixture mode** (no backend needed):

```bash
cd frontend
NEXT_PUBLIC_USE_FIXTURES=1 npm run dev
```

---

## Core Design Principles

- **LLM proposes; deterministic engine decides.** An LLM may extract claims from free-text notes, run NLI contradiction checks on `employment_type`, and draft officer explanations—with strict post-validation against trace claim IDs and numbers. It never computes probabilities, evaluates policy, or picks `APPROVE` / `REFER_TO_HUMAN` / `REJECT`.
- **Probability vs. Evidence Confidence are separate.** Repayment probability (`p_cal`) and evidence quality (`evidence_confidence.score`) are computed and thresholded independently: a high repayment score still refers to a human if verification is missing or top sources contradict closely (`margin < 0.10`).
- **Pure core, strict layer boundaries.** `app/engine` and `app/learning` contain pure functions with no clock, randomness, file, DB, or network access—enforced automatically by `tests/test_layers.py`.
- **Tamper-evident audit log & deterministic replay.** Decisions are stored as `DECISION_MADE` events in an append-only SQLite log (`events`) protected by a SHA-256 hash chain (`prev_hash` + `exact_json` envelope) and `UPDATE`/`DELETE` triggers. Any past decision can be replayed from its stored inputs and `Params` snapshot and verified against its `decision_hash`.
- **Evaluation firewall.** Cohort `S` (800) trains the baseline risk model (`v0`). Cohort `L` (300) drives shadow-mode learning (`v1`) from outcomes and a 30% `RANDOM_AUDIT`. Held-out Cohort `H` (300) is never used for fitting or threshold tuning.

---

## Architecture and Decision Pipeline

```mermaid
flowchart LR
    UI["Officer Console (Next.js)"] -->|REST| API["FastAPI Routes"]
    CLI["CLI & Tasks"] --> SVC
    API --> SVC["Services (Orchestration & I/O)"]
    SVC --> ENG["Pure Engine (LangGraph)"]
    SVC --> LRN["Pure Learning & Attribution"]
    SVC --> AUD[("Hash-Chained SQLite")]
    SVC --> LLM["Cached LLM (Mock / Anthropic)"]
    ENG --> DOM["Domain Pack (policy_packs/loan_v1.yaml)"]
```

Every decision runs 11 pure stages inside a LangGraph `StateGraph` (between I/O evidence collection and trace persistence):

1. **Intake** — computes `new_emi` from requested amount, tenor, and rate.
2. **Provenance** — looks up Beta `(α, β)` reliability per `(source_type, attribute)` and applies recency decay to `BUREAU_API` claims.
3. **Evidence Graph** — builds a `networkx` graph linking claims (`SUPPORTS` / `CONTRADICTS`), resolved values (`DERIVED_FROM`), policy rules (`SATISFIES` / `VIOLATES`), and missing verifications.
4. **Conflict Detection** — compares numeric claims against pack tolerances and text claims (`employment_type`) via cached NLI.
5. **Resolution** — picks the highest-reliability claim per attribute (keeping losing claims in the trace) and flags ambiguity when the top two contradicting numeric claims differ by less than `0.10` in reliability.
6. **Missing Verification** — records absent required proofs (`income_verified`, `tenure_verified`, `bureau_score_present`) and their confidence penalties.
7. **Policy Rules** — evaluates declarative HARD/SOFT rules (`emi_ratio`, `bureau_score`, `tenure_months`, `loan_to_income`); missing inputs yield `na` and refer rather than reject.
8. **Risk Model** — runs logistic regression on standardized features (`total_emi_ratio`, `bureau_score`, `tenure_months`, `loan_to_income`) to produce `p_raw`.
9. **Calibration** — identity in `v0`; isotonic regression knots + per-bin 95% Beta intervals in `v1`.
10. **Evidence Confidence** — computes coverage-weighted reliability minus conflict, ambiguity, and missing penalties.
11. **Decision & Counterfactuals** — applies deterministic label thresholds (`theta_reject = 0.50`, `theta_approve = 0.80`, `c_min = 0.60`), plus pure counterfactual search for the smallest changes that flip a decision.

---

## Officer Console

| Route | What it provides |
|---|---|
| `/` | Overview KPIs (`v0 → v1` ECE, Brier, bad-approval rate, referral rate), before/after chart, and pipeline actions |
| `/decisions` | Filterable decision list (`label`, `conflict`, `low_confidence`, search) with batch **Excel / PDF** export |
| `/decisions/[id]` | Five-tab inspection: **Summary**, **Evidence graph** (React Flow), **Trace**, **Counterfactuals**, and **Replay & integrity** |
| `/learning` | `v0` vs `v1` comparison, reliability diagram, learning curve, ablations, miss attribution breakdown, and illustration-pair search |
| `/audit` | Live chain verification, head hash, event history, and dev-only tamper demonstration (`APP_ENV=dev`) |
| `/architecture` & `/about` | Interactive walkthrough of system layers, pipeline flow, and design limits |

---

## Measured Evaluation

Results from [`results/experiment.json`](results/experiment.json) (1,000 paired bootstrap resamples on held-out Cohort `H`, `n = 300`, cohorts `S=800 / L=300 / H=300`):

| Metric on held-out `H` | `v0` | `v1` | `Δ (v1 − v0)` | 95% Bootstrap CI excludes 0? |
|---|---:|---:|---:|---|
| ECE | 0.0328 | 0.0317 | −0.0011 | **No** (`[−0.0286, +0.0207]`) |
| Brier | 0.0942 | 0.1036 | +0.0094 | **Yes (worse)** (`[+0.0022, +0.0161]`) |
| AUC | 0.7775 | 0.7346 | — | — |

### Honest Diagnosis (Why `v1` did not improve `H`)

- **Reliability learning worked as designed:** From 90 random audits on `L`, `ITR` (`0.850 → 0.967`, 36/36 correct) and `EMPLOYER_VERIFICATION` (`0.850 → 0.976`, 53/53 correct) rose above `SALARY_SLIP` (`0.900 → 0.901`, 73/81 correct, matching the 10% simulated forgery rate).
- **Isotonic calibration overfit on 300 outcomes:** `v0` was already well calibrated (`S` trained on 800 verified records), and fitting a non-parametric isotonic curve on 300 `L` outcomes (40 defaults) collapsed raw probabilities into flat steps—raising Brier and lowering AUC. Ablations (`reliability_only` vs `calibration_only`) and 5-fold cross-validation inside `L` isolate the regression to the calibration step alone.
- **Miss attribution on `L`:** `35/300` confident misses — `31` `IRREDUCIBLE_RISK`, `3` `MISSING_VERIFICATION`, `1` `STALE_OR_NOISY_SOURCE`. No illustration `"wow-pair"` met the strict criteria on `H` because all 7 `v0` approve-that-defaulted cases were `IRREDUCIBLE_RISK`.
- **Key caveats:** Synthetic data only; shadow-mode learning observes outcomes for rejected applicants (unavailable to a live lender); naive initial priors; hash chain is tamper-evident, not tamper-proof (a full rewrite is caught only by comparing against an externally anchored head hash).

---

## Testing, CLI, and Benchmarks

### Run Tests & Quality Gates

```bash
python scripts/tasks.py test
```

Runs 6 checks: `pytest` (unit, layer/purity, layout guard, and integration tests), `ruff check`, `ruff format --check`, ESLint, `tsc --noEmit`, and Vitest.

### Task Runner & Backend CLI

```bash
python scripts/tasks.py dev                  # start API (:8000) + UI (:3000)
python scripts/tasks.py seed                 # generate S / L / H cohorts under data/cohorts/
python scripts/tasks.py experiment --reset   # full experiment → results/experiment.json
```

From `backend/` with `.venv` active:

```bash
python -m app.cli decide H-0001              # run & store a single decision trace
python -m app.cli verify                     # verify full hash chain and print head hash
python -m app.cli verify --expect <HASH>     # fail if log head differs from external anchor
python -m app.cli replay --all               # recompute and verify all stored decisions
python -m app.cli report                     # print summary from results/experiment.json
python -m app.cli wow-pair                   # search H for an illustration pair
```

### Measured Throughput

Measured with [`backend/scripts/bench_throughput.py`](backend/scripts/bench_throughput.py) (Windows 11, Python 3.13.5, 50 Cohort `H` samples):

| Path | Decisions/s | Median latency |
|---|---:|---:|
| Pure pipeline (`use_graph=False`) | 1,219.9 | 0.8 ms |
| Pipeline + SQLite hash-chained store | 10.4 | 92.9 ms |

---

## Repository Structure

```text
├── README.md                 Project overview, evaluation summary & quick start
├── AGENTS.md / CLAUDE.md     Engineering rules & test invariants
├── Makefile / tasks.ps1      Cross-platform wrappers around scripts/tasks.py
├── railway.toml              Railway Docker build config
├── policy_packs/             Declarative domain packs (loan_v1.yaml, insurance_stub.yaml)
├── backend/
│   ├── Dockerfile            Container image (seeds demo DB on first start)
│   ├── app/
│   │   ├── models/           Pydantic v2 schemas, canonical/exact JSON, trace & event models
│   │   ├── domain/           DomainPack protocol, loan math, domain registry, insurance stub
│   │   ├── engine/           11 pure decision stages (LangGraph), replay, counterfactuals
│   │   ├── learning/         Beta reliability updates, miss attribution, metrics, learning loop
│   │   ├── audit/            SHA-256 hash chain & append-only SQLite EventStore
│   │   ├── llm/              MockLLM / AnthropicLLM, prompt-hash cache, extract, NLI, explain
│   │   ├── sim/              Synthetic applicant generator, 5 noisy sources, cohorts S/L/H
│   │   ├── services/         I/O orchestration (decisions, learning, evaluation, experiment)
│   │   └── api/              Stateless FastAPI routes & structured error handlers
│   ├── scripts/              run_experiment.py, find_wow_pair.py, bench_throughput.py
│   └── tests/                Mirrored unit tests, layer/purity/layout guards, integration tests
├── frontend/                 Next.js 15 Officer Console (App Router, React Flow, Recharts, Vitest)
├── results/experiment.json   Committed evaluation output
└── docs/                     Architecture, trace schema, evaluation report, demo script, OpenAPI
```

---

## Configuration and Deployment

Defaults work offline with no `.env` file. Copy [`.env.example`](.env.example) (backend) or [`frontend/.env.example`](frontend/.env.example) (frontend) to override:

| Variable | Default | Meaning |
|---|---|---|
| `APP_ENV` | `dev` | `prod` disables `/api/audit/tamper-demo` |
| `LLM_PROVIDER` | `mock` | `anthropic` requires `ANTHROPIC_API_KEY`, `LLM_MODEL`, and `pip install -e ".[llm]"` |
| `DB_PATH` | `data/trustchain.db` | SQLite audit database path |
| `CORS_ORIGINS` | `http://localhost:3000` | Allowed browser origin(s) |
| `POLICY_PACK_PATH` | `policy_packs/loan_v1.yaml` | Active domain policy pack |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | Backend base URL baked into frontend build |

### Container / Cloud Deployment

- **Backend (Docker / Railway):** [`railway.toml`](railway.toml) builds [`backend/Dockerfile`](backend/Dockerfile) from the repository root (`APP_ENV=prod`, `LLM_PROVIDER=mock`, `CORS_ORIGINS=<frontend-url>`). Mount a volume at `/app/data` to persist `trustchain.db` across restarts (if empty, [`backend/docker-entrypoint.sh`](backend/docker-entrypoint.sh) seeds the demo database on startup).
- **Frontend (Vercel):** Deployed at [trust-chain-sandy.vercel.app](https://trust-chain-sandy.vercel.app/). Set Root Directory to `frontend` and configure `NEXT_PUBLIC_API_URL` (HTTPS, no trailing slash) before building.

```bash
# Local Docker smoke test (from repo root)
docker build -f backend/Dockerfile -t trustchain-api .
docker run --rm -p 8000:8000 -e APP_ENV=prod -e CORS_ORIGINS=http://localhost:3000 \
  -v trustchain-data:/app/data trustchain-api
```

---

## Documentation

| Document | Contents |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Layer dependency rules, LangGraph pipeline, hash chain, scalability & throughput |
| [`docs/TRACE_SCHEMA.md`](docs/TRACE_SCHEMA.md) | Complete `DecisionTrace` schema (`1.0`), `decision_hash`, and integrity fields |
| [`docs/EVALUATION.md`](docs/EVALUATION.md) | Simulator distributions, learning protocol, ablations, and full `cli report` output |
| [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md) | Three-minute demo walkthrough |
| [`docs/openapi.json`](docs/openapi.json) | Exported OpenAPI specification for the FastAPI backend |

## Demo Video and Limitations

- **Demo walkthrough:** Follow [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md). **Video link:** _add public recording URL here before submission_.
- **Multi-domain extensibility:** [`policy_packs/insurance_stub.yaml`](policy_packs/insurance_stub.yaml) + `InsuranceDomainPack` registers a second domain through the unchanged decision pipeline.
- **Scope cuts & limitations:** Synthetic data only; live document OCR and automated evidence-acquisition loops are out of scope; the insurance pack is a structural stub.
