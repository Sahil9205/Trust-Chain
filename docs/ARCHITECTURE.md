# TrustChain AI — Architecture

Status: revised through Phase 8 (5 Dec 2026). Throughput in section 11 measured on the demo machine.
Decision numbers (D5, D11, …) refer to `docs/PLAN.md` section 4.

## 1. What the system does

For each loan application the system collects claims from several sources, decides APPROVE / REFER_TO_HUMAN / REJECT with a deterministic engine, and writes a machine-readable trace of every step to a hash-chained event log. When repayment outcomes arrive it works out why wrong predictions were wrong, updates how much it trusts each source and how it calibrates probabilities, and publishes a new parameter version. Any past decision can be replayed against the parameter version it was made with.

## 2. System view

```mermaid
flowchart LR
    UI[Officer console<br/>Next.js] -->|REST| API[FastAPI routes]
    CLI[CLI and scripts] --> SVC
    API --> SVC[Services<br/>orchestration + I/O]
    SVC --> ENG[Engine<br/>pure stages on LangGraph]
    SVC --> LRN[Learning<br/>reliability, calibration, attribution]
    SVC --> AUD[(Event store<br/>SQLite, hash-chained)]
    SVC --> LLM[LLM client<br/>Mock or Anthropic + cache]
    SVC --> SIM[Simulator<br/>ground truth lives here only]
    ENG --> DOM[Domain pack<br/>loan rules, tolerances]
    LRN --> ENG
```

## 3. Layers and the dependency rule

| Layer | Package | May import | Does I/O |
|---|---|---|---|
| Data models | `app/models` | nothing in the app | no |
| Domain pack | `app/domain` | models | reads the policy YAML once at load |
| Engine | `app/engine` | models, domain | no |
| Learning | `app/learning` | models, domain, engine | no |
| Infrastructure | `app/audit`, `app/llm` | models (for `audit` this is checked by `tests/test_layers.py`); `llm/cache.py` uses the store in `audit` | yes (SQLite, network) |
| Simulator | `app/sim` | models, domain | writes cohort files |
| Services | `app/services` | everything above | yes |
| Entry points | `app/api`, `app/cli.py`, `scripts/` | services, models | yes |

Two rules matter more than the rest:

1. `app/engine` and `app/learning` never import `audit`, `llm`, `sim`, `services` or `api`. Everything they need arrives as arguments. This is what makes replay and counterfactuals possible.
2. Ground truth exists only inside `app/sim`. The engine receives an `Application` and a list of `Claim`s and nothing else. Truth reaches the rest of the system only through `OUTCOME_RECORDED` and `VERIFICATION_RECORDED` events.

## 4. The decision pipeline

```mermaid
flowchart TD
    subgraph Boundary_in[Service boundary: I/O allowed]
        A[Load application] --> B[Collect claims from source adapters]
        B --> C[Resolve LLM inputs: extraction, NLI<br/>through the cache]
        C --> P[Load active Params snapshot]
    end
    subgraph Graph[LangGraph StateGraph: pure functions]
        S1[1 intake] --> S3[3 provenance] --> S4[4 graph] --> S5[5 conflicts] --> S6[6 resolve]
        S6 --> S7[7 missing] --> S8[8 policy] --> S9[9 risk] --> S10[10 calibrate] --> S11[11 confidence] --> S12[12 decide]
    end
    subgraph Boundary_out[Service boundary: I/O allowed]
        E[Generate and validate explanation] --> T[13 assemble trace]
        T --> W[Append DECISION_MADE event]
    end
    P --> S1
    S12 --> E
```

Stage 2 (evidence collection) and stage 13 (persistence) are I/O and sit outside the graph. Each node has the signature `(state) -> partial state update` and reads `state.params` for everything tunable. Nodes never read the clock, draw random numbers or create ids (D8).

### 4.1 Pipeline state

| Field | Set by | Content |
|---|---|---|
| `application` | boundary | Trusted form fields, `as_of`, untrusted `notes` |
| `claims` | boundary | All claims, including any extracted from notes |
| `params` | boundary | Immutable `Params` snapshot |
| `domain` | boundary | The `DomainPack` for the policy pack embedded in `params` (looked up in `domain/registry.py`) |
| `nli_judgments` | boundary | Pre-resolved text-contradiction tuples `(claim_id_a, claim_id_b, label)` from the NLI judge (D23). |
| `intake` | stage 1 | `new_emi` |
| `provenance` | stage 3 | Effective reliability and credible interval per claim |
| `graph` | stages 4, 6, 7, 8 | Nodes and edges (section 4.3) |
| `conflicts` | stages 5, 6 | Conflict records with margin and ambiguity |
| `resolution` | stage 6 | One resolved value per attribute, with the winning claim |
| `missing` | stage 7 | Missing verification items with penalties |
| `policy` | stage 8 | Pass / fail / na per rule |
| `risk` | stage 9 | Features and `p_raw` |
| `calibration` | stage 10 | `p_cal`, interval, bin size |
| `evidence_confidence` | stage 11 | Score and every component |
| `decision` | stage 12 | Label, reasons, thresholds used |

### 4.2 Stage rules in brief

| Stage | Rule |
|---|---|
| 1 Intake | EMI = P·r·(1+r)^n / ((1+r)^n − 1); when r = 0, EMI = P / n |
| 3 Provenance | Mean of Beta(α, β) for (source type, attribute), 95% credible interval, recency decay on bureau claims (D21) |
| 4 Graph | SUPPORTS when two claims on one attribute agree within tolerance, otherwise CONTRADICTS. Tolerances: income 15% relative, tenure 6 months, bureau score 30 points, existing EMI 20% relative. Relative difference is `|a − b| / max(|a|, |b|)`, and 0 when both are 0. |
| 5 Conflicts | One record per attribute with at least one CONTRADICTS edge. Numeric detector for numeric attributes, NLI judgment for text attributes. |
| 6 Resolve | Highest effective reliability wins. Margin = top − runner-up. Ambiguous when the top two contradict and margin < 0.10 (D9). Losing claims stay in the trace. |
| 7 Missing | Required: income verified by slip or ITR, tenure verified by employer, bureau score present |
| 8 Policy | Rules from the policy pack evaluated on resolved values; `na` when an input is absent |
| 9 Risk | Logistic regression on `total_emi_ratio`, `bureau_score`, `tenure_months`, `loan_to_income`; outputs `p_raw` = P(repay) |
| 10 Calibrate | Identity in v0; isotonic point estimate plus Beta-posterior interval per quantile bin afterwards (D12). As built in Phase 4: the curve is evaluated from the knots stored in the snapshot (linear between knots, flat outside, clipped to [0.01, 0.99] when fitted); the interval is the stored 95% Beta interval of the bin the raw probability falls in, widened if needed so that it contains the point estimate. |
| 11 Confidence | Coverage-weighted reliability minus conflict, ambiguity and missing penalties, clipped to [0, 1] (D13) |
| 12 Decide | Any HARD fail → REJECT; `p_cal` < 0.50 → REJECT; `p_cal` ≥ 0.80 and confidence ≥ 0.60 and no SOFT fail and no ambiguity → APPROVE; otherwise REFER_TO_HUMAN |

### 4.3 Evidence graph

All five edge types from the spec are used, and the graph connects evidence to the policy outcome:

| Node kind | Meaning |
|---|---|
| `claim` | One claim from one source |
| `resolved` | The value the engine settled on for an attribute |
| `rule` | One policy rule |
| `missing` | Placeholder for a verification source that was absent |

| Edge | From → to |
|---|---|
| SUPPORTS / CONTRADICTS | claim ↔ claim on the same attribute |
| DERIVED_FROM | resolved → the winning claim |
| SATISFIES / VIOLATES | resolved → rule |

The graph is built with networkx and stored in the trace as node and edge lists (D5).

## 5. Parameters and versioning

A `Params` snapshot contains everything that can change a decision:

- reliabilities: Beta(α, β) per (source type, attribute)
- the risk model as JSON (coefficients, intercept, feature scaling)
- the calibration model as JSON (isotonic knots, bin edges, per-bin repaid and total counts)
- decision thresholds
- the full policy pack content
- `version`, `parent_version`, `created_at`

As built in Phase 2, `Params` holds all of the above. The risk model is a `RiskModelArtifact` (feature names, coefficients, intercept, means, scales, and the sample counts it was fitted on). The calibration model is a `CalibrationArtifact`: the identity in v0, and since Phase 4 an isotonic form holding the curve's knots, the bin edges, and per bin the outcome count, the repaid count and the 95% Beta interval computed when it was fitted. A snapshot whose calibration is inconsistent (unsorted knots, counts that do not add up, numbers on an identity) fails to load. Both are plain data in `models/artifacts.py`; the code that fits and evaluates them is in `engine/risk.py` and `engine/calibrate.py`. No separate pack hash is stored: the whole snapshot, pack included, is hashed when it is written as a `PARAMS_UPDATED` event (Phase 3), which covers the pack content.

Snapshots are immutable and are stored as `PARAMS_UPDATED` events, including `v0` (D11). Every trace records the `params_version` it used. Model inference uses numpy on the JSON artifact, so a snapshot does not depend on pickle files or on the YAML on disk.

## 6. Audit store

### 6.1 Tables (SQLite, behind the `EventStore` interface)

| Table | Role |
|---|---|
| `events` | The log: `seq`, `type`, `created_at`, `payload_json`, `prev_hash`, `hash`. Source of truth. Database triggers refuse `UPDATE` and `DELETE`. |
| `event_keys` | Projection: `(type, key) → seq`, unique. The key is the application id, the parameter version or the trace id; since Phase 4 every event type has one (an outcome: the application id; a verification: application id and reason; an attribution: the trace id). It makes lookups direct and guarantees one event per identifier. Rebuildable from `events`. |
| `decision_index` | Projection for the decisions list (label, `p_cal`, confidence, conflict and missing counts). Rebuildable from `events`. |
| `llm_cache` | `cache_id` (prompt hash), `purpose`, `model`, `response_json`, `response_hash` |

The `EventStore` interface exposes `append`, `get`, `head`, `find`, `iter_events`, `count`, `verify`, and `list_decisions` / `count_decisions` on the projection. It has no update or delete. A Postgres implementation would implement the same methods.

As built: `SqliteEventStore` opens one connection per operation in WAL mode. `append` reads the head, computes the hash and inserts the event and its projection rows in one `BEGIN IMMEDIATE` transaction, so two writers cannot give two events the same `seq` or fork the chain. The triggers stop accidental writes from any connection; they do not stop someone with access to the file, who can drop them. The hash chain is what exposes that.

### 6.2 Event types

| Event | Payload | Written by |
|---|---|---|
| `PARAMS_UPDATED` | Full `Params` snapshot, diff against parent | bootstrap, learn |
| `APPLICATION_RECEIVED` | Application and all collected claims | decisions service |
| `DECISION_MADE` | Trace without the `integrity` block | decisions service |
| `OUTCOME_RECORDED` | `application_id`, `trace_id`, repaid or defaulted | learning service |
| `VERIFICATION_RECORDED` | True attribute values, reason `RANDOM_AUDIT` or `MISS_INVESTIGATION` | learning service |
| `ATTRIBUTION_COMPUTED` | Culprit attribute, source, class, Δp, `trace_id` | learning service |

Past events are never modified. Outcomes and attributions reference a `trace_id`.

As built in Phase 4 (`models/events.py`, `models/learning.py`): `OUTCOME_RECORDED` holds `application_id`, `trace_id`, `outcome`, and is stored once per application. `VERIFICATION_RECORDED` holds `application_id`, `reason` and the true attribute values (the learning service records all four), once per application and reason, so an applicant can be audited at random and also investigated after a miss. `ATTRIBUTION_COMPUTED` holds the whole attribution record (trace, outcome, class, culprit attribute and source, `p_used`, `p_oracle`, the per-attribute Δp table, the claim ids involved), once per trace. A `PARAMS_UPDATED` event of a learned version carries the diff: outcomes and audits used, and per source and attribute the audited correct and wrong counts and the Beta parameters before and after, plus what happened to the calibration.

### 6.3 Hash chain

- Two JSON forms, both with sorted keys, no whitespace, UTF-8, and NaN and infinity rejected (`models/canonical.py`). `canonical_json` writes floats with six decimals and is used for the decision hash, which is recomputed on replay and must not depend on a machine's last floating-point bits. `exact_json` keeps every float exactly and is used for the event hash: stored data is read back, never recomputed, and changing a stored number in its seventh decimal must still break the chain.
- `hash = sha256(prev_hash + exact_json({seq, type, created_at, payload}))`; the first event uses 64 zeros as `prev_hash` (D7). `created_at` enters as its stored text: UTC, microseconds, trailing `Z`.
- `verify()` walks from seq 1 and, for each event, checks that `seq` is the previous one plus one, that `prev_hash` is the previous event's hash, and that the stored hash equals the recomputed one. It returns `ok`, the first broken seq, the reason (`SEQUENCE_GAP`, `PREV_HASH_MISMATCH`, `UNREADABLE_PAYLOAD`, `HASH_MISMATCH`), the number of events checked and the last good hash.
- The head hash is printed by `python -m app.cli verify`, exposed at `GET /api/audit/head` and shown in the UI footer.

Honest limit: the chain is tamper-evident, not tamper-proof. Someone who rewrites every event from the tampered one onward produces a chain that verifies internally, and so does someone who cuts events off the end. Both are detectable only if an earlier head hash was recorded somewhere else (`test_rewriting_the_whole_tail_verifies_but_changes_the_head_hash` pins this). The two projection tables are not covered by the chain; they are derived data and can be rebuilt from the events.

### 6.4 Replay

`replay(trace_id)` loads the application and claims from `APPLICATION_RECEIVED`, the `Params` snapshot for the recorded version and, from Phase 5, the cached LLM outputs listed in the trace. It re-runs the pure stages and compares them with the stored ones (D6). The result is a match only when the recomputed hash equals the stored `decision_hash` and no stage value differs; the second condition catches a stored trace whose stages were edited while its hash was left alone. On a mismatch it lists every differing field with its stage and path. It never falls back to the currently active parameters: if the recorded version is not in the log, replay fails with an explicit error.

## 7. Learning loop

```mermaid
flowchart TD
    L[Cohort L decided in shadow mode under v_n] --> O[OUTCOME_RECORDED for every applicant]
    O --> RA[Random 30% audit<br/>VERIFICATION_RECORDED: RANDOM_AUDIT]
    O --> MI[Every confident miss investigated<br/>VERIFICATION_RECORDED: MISS_INVESTIGATION]
    RA --> REL[Update Beta reliabilities]
    MI --> ATT[Attribution<br/>ATTRIBUTION_COMPUTED]
    REL --> RS[Re-score L under new reliabilities]
    RS --> CAL[Fit calibration]
    REL --> NEW[Params v_n+1<br/>PARAMS_UPDATED]
    CAL --> NEW
    NEW --> H[Evaluate v_n and v_n+1 on held-out H]
```

- Shadow mode: cohort L is decided and logged, and the outcome of every applicant is observed, including those the engine would have rejected. This removes reject-inference bias from the experiment. It is an assumption of the simulation and is stated in the README and UI.
- Reliability updates use only the random audit, which is drawn independently of outcomes: a claim within tolerance of the truth adds 1 to α, otherwise 1 to β.
- Attribution, for each confident miss (`p_cal` ≥ 0.70 and defaulted, or ≤ 0.30 and repaid): recompute the probability with all true attribute values (`p_oracle`). If it moves by less than 0.05 the miss is IRREDUCIBLE_RISK. Otherwise substitute the truth one attribute at a time; the attribute with the largest |Δp| is the culprit, classified as UNRELIABLE_SOURCE_USED, CONFLICT_MISRESOLVED, MISSING_VERIFICATION or STALE_OR_NOISY_SOURCE. As built, both steps look at the direction: what counts is how far the truth moves the probability toward what actually happened (DEV-38).
- Evaluation is on cohort H, which is never used for fitting or threshold tuning: v0 versus v1, a calibration-only and a reliability-only ablation, bootstrap 95% intervals (1,000 resamples) on the ECE and Brier differences, and a learning curve at 0, 25, 50, 100, 200, 300 outcomes.

As built in Phase 4:

| Layer | Module | Role |
|---|---|---|
| Pure | `learning/reliability.py`, `attribution.py`, `learn.py`, `metrics.py`; `engine/calibrate.fit_calibration` | Everything that computes. They receive records, truths, row indices and timestamps as arguments. |
| I/O | `services/learning.py` | Writes outcomes, audits, investigations and attributions as events; reads them back; stores the learned version. Refuses cohort H. A learning run uses only audits recorded after its parent version. |
| I/O | `services/evaluation.py` | Scores cohorts in memory, draws the seeded bootstrap rows, computes metrics, differences, the learning curve and the diagnostics. |
| I/O | `services/experiment.py` | The eight steps in order on an empty log; assembles and writes `results/experiment.json`. |
| I/O | `services/wow_pair.py`, `app/report.py` | The illustration-pair search; the printed summary. |

When no calibration can be fitted, a learning step keeps its parent's calibration and records why in the diff. The measured result of the first experiment, including that learning did not improve the held-out metrics, is in `docs/EVALUATION.md`.

## 8. LLM boundary

The LLM has three jobs: extract claims from free text, judge whether two text claims contradict, and write the officer-facing explanation. It never computes a probability, evaluates a policy rule or chooses the label.

- `LLMClient` protocol with `MockLLM` (deterministic, default, needs no key or network) and `AnthropicLLM` (model name from `LLM_MODEL`).
- Every call goes through the cache, keyed by a hash of purpose, model and prompt. The trace lists the cache ids and response hashes (D5).
- Outputs are validated against Pydantic schemas. Claims extracted from application notes carry the provenance of the notes (SELF_DECLARED), so text cannot raise its own trust.
- The explanation is checked after generation: every claim id it mentions must exist in the trace and every number must match a trace value. If not, a template explanation is used and `validated` is false.
- Text in documents is data. No stage reads thresholds, policy or the label from LLM output.

## 9. API and frontend

- FastAPI, routes grouped as applications, decisions, learning, metrics, audit. Routes validate input, call a service, and return a Pydantic response model. The contract is exported to `docs/openapi.json` in Phase 6.
- Next.js 15 (app router, TypeScript, Tailwind), React Flow for the evidence graph, Recharts for charts, plus Excel/PDF decision-report export (`xlsx`, `jspdf`). API types are generated from `docs/openapi.json`. Pages: `/`, `/decisions`, `/decisions/[id]`, `/learning`, `/audit`, `/architecture`, `/about`.
- The API holds no in-memory state between requests; all state is in the event store and the experiment results file.

## 10. Repository layout

```text
hack/                              repository root (D1)
├── AGENTS.md  CLAUDE.md  README.md  Makefile  tasks.ps1  .env.example  railway.toml
├── docs/        ARCHITECTURE.md  EVALUATION.md  TRACE_SCHEMA.md  DEMO_SCRIPT.md
│                openapi.json  examples/  (+ local git-ignored working notes)
├── policy_packs/  loan_v1.yaml  insurance_stub.yaml
├── backend/
│   ├── pyproject.toml  requirements.lock  Dockerfile  docker-entrypoint.sh
│   ├── app/
│   │   ├── main.py  config.py  cli.py  report.py
│   │   ├── models/     application.py claim.py evidence.py policy.py trace.py params.py events.py
│   │   │               canonical.py artifacts.py learning.py
│   │   ├── domain/     base.py loan.py registry.py insurance_stub.py
│   │   ├── engine/     pipeline.py intake.py provenance.py graph.py conflicts.py resolve.py
│   │   │               missing.py policy.py risk.py calibrate.py confidence.py decide.py
│   │   │               formatting.py counterfactual.py replay.py
│   │   ├── learning/   reliability.py attribution.py learn.py metrics.py
│   │   ├── audit/      store.py chain.py
│   │   ├── llm/        client.py cache.py extract.py nli.py explain.py
│   │   ├── sim/        generator.py sources.py cohorts.py
│   │   ├── services/   bootstrap.py decisions.py applications.py learning.py evaluation.py
│   │   │               experiment.py wow_pair.py contract.py
│   │   └── api/        deps.py errors.py routes_health.py routes_applications.py
│   │                   routes_decisions.py routes_learning.py routes_metrics.py routes_audit.py
│   ├── scripts/        run_experiment.py find_wow_pair.py bench_throughput.py
│   └── tests/
├── frontend/           app/ components/ lib/ hooks/ types/
├── scripts/tasks.py    task runner: install, dev (both servers), test, and CLI forwarding
├── data/               generated cohorts and SQLite files (not in git)
└── results/experiment.json
```

Additions to the layout in the spec: `models/application.py`, `models/policy.py` (the policy-pack schema; it lives in `models` so that `Params` can embed a pack without `models` importing `domain`), `models/canonical.py`, `models/artifacts.py` (the fitted numbers of the risk and calibration models), `domain/registry.py` (policy pack → domain implementation), `engine/formatting.py` (one number format for reason texts and graph labels), `sim/sources.py`, `services/`, `api/deps.py`, `scripts/tasks.py`, `tasks.ps1`, `AGENTS.md`, `docs/phases/`, `docs/PROGRESS.md`, `docs/MODULES.md`, `docs/fixtures/`.

## 11. Scalability notes (Phase 8)

- A second domain is a new `DomainPack` plus a policy YAML; the pipeline code does not change. The insurance stub (`policy_packs/insurance_stub.yaml`, `domain/insurance_stub.py`) registers under `insurance_stub` and reuses the loan feature math.
- The API is stateless: no request-scoped memory beyond the store and the results file. Several API processes can share one SQLite file only if the host serialises writers; for horizontal scale, swap the `EventStore` implementation.
- `EventStore` is the persistence boundary; SQLite is the implementation used here. Postgres (or another append store) would replace `audit/store.py` without touching `engine` or `learning`.
- Policy packs are embedded whole in every `Params` snapshot, so a past decision replays against the pack it was made with even if the YAML on disk changed.
- Reproducibility: cohort seeds, audit seed, bootstrap seed and code commit are in `results/experiment.json` meta; `decision_hash` covers the deterministic stages; LLM outputs are cached by prompt hash for replay.
- Throughput measured by `backend/scripts/bench_throughput.py` (warmup 5, samples 50, cohort H applications, pure pipeline with `use_graph=False`, and pipeline plus SQLite persistence via `submit` + `run_decision`):

| Path | Decisions/s | Median latency | Machine |
|---|---:|---:|---|
| Pure pipeline | 1219.9 | 0.8 ms | Windows 11, AMD64 Family 25 Model 80 (AuthenticAMD), Python 3.13.5 |
| Pipeline + store | 10.4 | 92.9 ms | same |

Persistence dominates: the pure engine is about two orders of magnitude faster than a round trip that appends to the hash-chained SQLite log.
