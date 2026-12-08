# TrustChain AI — Decision Trace Schema

Schema version `1.0`. Source of truth: `backend/app/models/trace.py`. If this document and the code disagree, the code is right and this document must be corrected.

A decision trace is the machine-readable record of one decision. It holds every input the engine used, the output of each stage, the label and the reasons. Someone who has the trace and the parameter version it names can recompute the decision and check that it matches.

A complete real trace (application `H-0001`, parameter version `v0`) is in `docs/examples/trace_H-0001.json`. It is the unedited output of `python -m app.cli decide H-0001`. The excerpts below are copied from it.

## 1. Rules that hold for every trace

| Rule | Detail |
|---|---|
| Strict | Every object rejects fields the schema does not define. A stored trace with an extra or missing field fails validation instead of being read with a guess. |
| No clock | The trace has no "created at" field. The only times in it are `intake.as_of` (the application's reference time) and each claim's `observed_at`. When the decision was recorded is a property of the audit event that stores the trace. |
| No ground truth | True attribute values and the loan outcome are never in a trace. They exist only in the simulator and reach the system later as outcome and verification events. |
| Deterministic ids | `trace_id` and every claim id are derived from content, not generated. Deciding the same application under the same parameter version gives the same ids. |
| Probabilities | Every probability and every reliability is a number in [0, 1]. A value outside that range fails validation. |
| Order | Lists have a defined order (stated per field below), so the same decision always serializes the same way. |

## 2. Top level

| Field | Type | Meaning |
|---|---|---|
| `trace_id` | string | `trc_` + the first 16 hex digits of SHA-256 of `application_id|params_version`. One decision per application and parameter version. |
| `schema_version` | string | `"1.0"` |
| `application_id` | string | The application decided |
| `params_version` | string | The `Params` snapshot used (`v0`, `v1`, …). Thresholds, reliabilities, the risk model, the calibration model and the policy pack all come from that snapshot. |
| `stages` | object | Sections 3 and 4 |
| `decision_hash` | string | SHA-256 (64 hex digits) of the canonical JSON of the deterministic stages. Section 5. |
| `integrity` | object or null | `{seq, prev_hash, hash}`: the position of the decision in the audit chain. It is attached when a stored trace is read back. It is `null` on a trace that has not been stored, and it is never part of the stored payload, because the chain hash covers that payload. |

## 3. Deterministic stages

These twelve fields of `stages` are computed by the pure engine and are covered by `decision_hash`.

### 3.1 `intake` (stage 1)

| Field | Type | Meaning |
|---|---|---|
| `requested_amount` | number | INR |
| `tenor_months` | integer | 12 to 60 |
| `annual_rate` | number | Fraction per year: 0.14 means 14% |
| `as_of` | date-time with zone | The decision's reference time. Claim ages are measured against it. |
| `new_emi` | number | Monthly instalment the requested terms imply: `P·r·(1+r)^n / ((1+r)^n − 1)` with `r = annual_rate / 12`; `P / n` when the rate is 0 |

### 3.2 `evidence` (stage 2)

Every claim the decision was given, in the order the sources supplied them. Claims that later lose a conflict stay in this list.

| Field | Type | Meaning |
|---|---|---|
| `id` | string | `clm_` + 12 hex digits of SHA-256 of `application_id|source_id|attribute` |
| `application_id` | string | Must equal the trace's application |
| `attribute` | enum | `monthly_income`, `tenure_months`, `bureau_score`, `existing_emi`, `employment_type` |
| `value` | number or null | ≥ 0 for numeric attributes; `null` for text attributes (`employment_type`) |
| `text_value` | string or null | Free text for `employment_type`; `null` for numeric attributes |
| `unit` | string | `INR/month`, `months`, `points`, or `text` |
| `source_id` | string | The concrete source, for example `salary_slip` |
| `source_type` | enum | `SELF_DECLARED`, `SALARY_SLIP`, `ITR`, `EMPLOYER_VERIFICATION`, `BUREAU_API` |
| `observed_at` | date-time with zone | When the source's information dates from |
| `raw_ref` | string | Pointer to where the value came from |

### 3.3 `provenance` (stage 3)

One record per claim, in evidence order: how much that claim is trusted under the parameter version in force.

| Field | Type | Meaning |
|---|---|---|
| `claim_id` | string | The claim |
| `source_type`, `attribute` | enum | Copied from the claim; together they select the reliability |
| `base_reliability` | number | Mean of the source's Beta(α, β) distribution for this attribute |
| `age_days` | number | `as_of − observed_at` in days; 0 if the claim is dated after `as_of` |
| `recency_factor` | number | 1 for most sources. For the source types the policy pack lists under `recency` (bureau reports): `exp(−rate_per_year × max(0, age_days − grace_days) / 365)` |
| `effective_reliability` | number | `base_reliability × recency_factor`. This is the number resolution and confidence use. |
| `reliability_ci` | [number, number] | 95% credible interval of the reliability, scaled by the same recency factor |

### 3.4 `graph` (stage 4, extended by stages 6, 7 and 8)

The evidence graph as plain lists.

`nodes`, in this order: claims (evidence order), resolved values, missing verification, policy rules.

| Field | Type | Meaning |
|---|---|---|
| `id` | string | Claim: the claim id. Resolved value: `res_<attribute>`. Rule: `rule_<rule id>`. Missing verification: `missing_<requirement id>`. |
| `kind` | enum | `claim`, `resolved`, `rule`, `missing` |
| `attribute` | enum or null | The attribute the node concerns; `null` for rule nodes |
| `label` | string | Short text for display, for example `SALARY_SLIP: 69,869 INR/month` |

`edges`: `{src_id, dst_id, type}`.

| `type` | From → to | Meaning |
|---|---|---|
| `SUPPORTS` | claim → claim | Two claims on one attribute agree within the attribute's tolerance |
| `CONTRADICTS` | claim → claim | They differ by more than the tolerance |
| `DERIVED_FROM` | resolved → claim | The resolved value was taken from this claim |
| `SATISFIES` | resolved → rule | The rule passed, and this value is an input of its feature |
| `VIOLATES` | resolved → rule | The rule failed, and this value is an input of its feature |

Claim-to-claim edges run from the earlier claim to the later one in evidence order. A missing-verification node has no edges. A rule that could not be evaluated has a node and no edges.

### 3.5 `conflicts` (stages 5 and 6)

One record per attribute on which at least two claims contradict each other, in attribute order.

| Field | Type | Meaning |
|---|---|---|
| `attribute` | enum | The attribute in conflict |
| `claim_ids` | list of strings | The claims that take part in at least one contradiction, in evidence order. A claim that agrees with all the others is not listed. |
| `detector` | enum | `numeric` (tolerance comparison) or `nli` (text contradictions on `employment_type`). |
| `difference` | number | The largest difference between two contradicting claims |
| `difference_kind` | enum | `relative`: `|a − b| / max(|a|, |b|)`, a fraction. `absolute`: `|a − b|` in the attribute's unit. |
| `tolerance` | number | The tolerance that was exceeded, in the same terms |
| `resolved_to` | string | The claim the attribute was resolved to: the most reliable claim on the attribute. It is usually one of `claim_ids`, but not always. When the most reliable claim agrees with every other claim while two less reliable ones contradict each other, `resolved_to` names a claim outside `claim_ids`. |
| `margin` | number | That claim's effective reliability minus the runner-up's |
| `ambiguous` | boolean | True when the two most reliable claims contradict each other and `margin` is below `ambiguity_margin`. An ambiguous conflict blocks approval. |

```json
{
  "attribute": "monthly_income",
  "claim_ids": ["clm_13937ea5386f", "clm_1b1f7a2f3703", "clm_9947f59f9b43"],
  "detector": "numeric",
  "difference": 0.3100659806208762,
  "difference_kind": "relative",
  "tolerance": 0.15,
  "resolved_to": "clm_1b1f7a2f3703",
  "margin": 0.05,
  "ambiguous": true
}
```

In `H-0001` the salary slip (69,869, reliability 0.90) and the ITR (48,205, reliability 0.85) differ by 31% and are only 0.05 apart in reliability, so the conflict is ambiguous.

### 3.6 `resolution` (stage 6)

One record per attribute that has at least one claim, in attribute order. An attribute nobody made a claim about is absent.

| Field | Type | Meaning |
|---|---|---|
| `attribute` | enum | |
| `value` | number | The value the engine uses from here on |
| `resolved_from_claim_id` | string | The claim it came from |
| `source_type` | enum | That claim's source type |
| `effective_reliability` | number | That claim's effective reliability |
| `method` | enum | `single_source`: only one claim. `agreeing_sources`: several claims, no contradiction; the most reliable one supplies the value. `highest_reliability`: a conflict, settled for the most reliable claim. |
| `margin` | number or null | Winner's effective reliability minus the runner-up's; `null` with a single claim |

Equal reliabilities are broken in a fixed order (EMPLOYER_VERIFICATION, BUREAU_API, ITR, SALARY_SLIP, SELF_DECLARED), then by claim id.

### 3.7 `missing` (stage 7)

One record per verification the policy pack requires and no claim supplies, in policy-pack order.

| Field | Type | Meaning |
|---|---|---|
| `id` | string | The requirement: `income_verified`, `tenure_verified`, `bureau_score_present` |
| `attribute` | enum | The attribute left unverified |
| `expected_sources` | list of enums | Any one of these source types would have satisfied it |
| `why_it_matters` | string | From the policy pack |
| `confidence_penalty` | number | Subtracted from evidence confidence |

### 3.8 `policy` (stage 8)

One record per policy rule, in policy-pack order.

| Field | Type | Meaning |
|---|---|---|
| `rule_id`, `description` | string | From the policy pack |
| `feature` | string | The feature the rule tests: `total_emi_ratio`, `bureau_score`, `tenure_months`, `loan_to_income` |
| `op` | enum | `<=` or `>=` |
| `threshold` | number | |
| `hard` | boolean | True: failing rejects. False (SOFT): failing forbids approval and refers. |
| `status` | enum | `pass`, `fail`, or `na` when an input of the feature has no resolved value. A value equal to the threshold passes. |
| `value` | number or null | The feature value tested; `null` when `na` |

### 3.9 `risk` (stage 9)

| Field | Type | Meaning |
|---|---|---|
| `features` | object | Feature name → value, computed from the resolved values and the application terms. A feature whose inputs are missing is absent. |
| `p_raw` | number or null | P(repay) from the risk model. `null` when a feature the model needs is absent; no value is imputed. |

### 3.10 `calibration` (stage 10)

| Field | Type | Meaning |
|---|---|---|
| `p_cal` | number or null | Calibrated P(repay). In `v0` it equals `p_raw` (identity). Under a learned version it is the isotonic curve of that version at `p_raw`, between 0.01 and 0.99. `null` when `p_raw` is. |
| `ci_lo`, `ci_hi` | number or null | Interval for `p_cal`. In `v0` it is [0, 1]: no outcome has been observed yet. Under a learned version it is the 95% Beta interval of the bin `p_raw` falls in (ten bins of equal count over the outcomes the calibration was fitted on; a value equal to a bin edge belongs to the bin below), widened where needed so that `ci_lo ≤ p_cal ≤ ci_hi` always holds. |
| `bin_n` | integer | Number of observed outcomes in that bin; 0 in `v0` |

No field was added or renamed in Phase 4, so `SCHEMA_VERSION` stays 1.0. What changed is which values can occur: before Phase 4 every stored trace had the `v0` values.

### 3.11 `evidence_confidence` (stage 11)

How complete and trustworthy the evidence is. It is not a probability of repayment.

| Field | Type | Meaning |
|---|---|---|
| `score` | number | `clip(coverage_weighted_reliability − conflict_penalty − ambiguity_penalty − missing_penalty, 0, 1)` |
| `components.coverage` | object | Per attribute: the policy pack's weight × the effective reliability of the resolved claim; 0 when the attribute has no claim |
| `components.coverage_weighted_reliability` | number | Sum of `coverage` |
| `components.conflict_penalty` | number | The pack's conflict penalty × the number of attributes in conflict |
| `components.ambiguity_penalty` | number | The pack's ambiguity penalty, once, if any conflict is ambiguous |
| `components.missing_penalty` | number | Sum of the `confidence_penalty` of every missing item |

```json
{
  "score": 0.605,
  "components": {
    "coverage": {
      "monthly_income": 0.315,
      "tenure_months": 0.09,
      "bureau_score": 0.27,
      "existing_emi": 0.18000000000000002
    },
    "coverage_weighted_reliability": 0.855,
    "conflict_penalty": 0.05,
    "ambiguity_penalty": 0.1,
    "missing_penalty": 0.1
  }
}
```

0.855 − 0.05 − 0.10 − 0.10 = 0.605.

### 3.12 `decision` (stage 12)

| Field | Type | Meaning |
|---|---|---|
| `label` | enum | `APPROVE`, `REFER_TO_HUMAN`, `REJECT`. Nothing else validates. |
| `reasons` | list, at least one | Why. Each is `{code, text, refs}`. |
| `reasons[].code` | enum | See the table below |
| `reasons[].text` | string | One sentence stating the numbers involved |
| `reasons[].refs` | list of strings | The trace fields the reason rests on, for example `policy.tenure_months`, `conflicts.monthly_income`, `calibration.p_cal` |
| `thresholds` | object | The thresholds applied: `theta_reject`, `theta_approve`, `c_min`, `ambiguity_margin` |

The rule, applied in this order:

1. REJECT if any HARD rule failed, or `p_cal` is known and below `theta_reject`.
2. Otherwise REFER_TO_HUMAN if anything blocks approval: a rule with status `na`, an unknown `p_cal`, `p_cal` below `theta_approve`, a failed SOFT rule, an ambiguous conflict, or evidence confidence below `c_min`.
3. Otherwise APPROVE.

| Reason code | Label | Meaning |
|---|---|---|
| `POLICY_HARD_FAIL` | REJECT | A HARD rule failed |
| `LOW_REPAYMENT_PROBABILITY` | REJECT | `p_cal` < `theta_reject` |
| `POLICY_NOT_EVALUABLE` | REFER_TO_HUMAN | A rule's input has no resolved value |
| `RISK_NOT_COMPUTABLE` | REFER_TO_HUMAN | `p_cal` is unknown |
| `PROBABILITY_BELOW_APPROVAL` | REFER_TO_HUMAN | `theta_reject` ≤ `p_cal` < `theta_approve` |
| `POLICY_SOFT_FAIL` | REFER_TO_HUMAN | A SOFT rule failed |
| `AMBIGUOUS_EVIDENCE` | REFER_TO_HUMAN | A conflict is ambiguous |
| `LOW_EVIDENCE_CONFIDENCE` | REFER_TO_HUMAN | Evidence confidence < `c_min` |
| `ALL_CONDITIONS_MET` | APPROVE | Every condition for approval holds |

A rejection lists every HARD failure and, if it applies, the low probability. A referral lists every blocker. An approval has the single reason `ALL_CONDITIONS_MET`.

```json
{
  "label": "REFER_TO_HUMAN",
  "reasons": [
    {
      "code": "AMBIGUOUS_EVIDENCE",
      "text": "The two most reliable sources for monthly_income contradict each other and their reliabilities differ by only 0.05, so neither can be preferred with confidence.",
      "refs": ["conflicts.monthly_income"]
    }
  ],
  "thresholds": {
    "theta_reject": 0.5,
    "theta_approve": 0.8,
    "c_min": 0.6,
    "ambiguity_margin": 0.1
  }
}
```

`H-0001` has `p_cal` 0.949 and evidence confidence 0.605, both above their thresholds, and every rule passes. It is still referred, because the engine cannot tell which income figure to believe.

## 4. Stages outside the hash

| Field | Type | Meaning |
|---|---|---|
| `stages.llm_calls` | list | `{cache_id, purpose, response_hash}` for each cached language-model call the decision used (`extract_claims`, `nli_judgment`, `explain_decision`). |
| `stages.explanation.text` | string | Officer-facing explanation drafted by `explain_decision` (Mock or Anthropic) and checked against the trace, falling back to the engine reason-text template on validation failure. |
| `stages.explanation.validated` | boolean | `true` when the explanation mentions the matching decision label and every claim id and number in it exists in the trace; `false` when the model output failed validation and the template fallback was used. |

## 5. `decision_hash`

```text
decision_hash = SHA-256( canonical_json( the twelve deterministic stages ) )
```

Canonical JSON (`backend/app/models/canonical.py`): object keys sorted, no whitespace, UTF-8, floats written with exactly six decimals, NaN and infinity rejected.

- It covers `intake` through `decision`. It does not cover `llm_calls`, `explanation`, `trace_id`, `params_version` or `integrity`.
- Rewording an explanation leaves it unchanged. Any change to a stage output changes it.
- Six-decimal floats mean that the last bits of a floating-point result, which can differ between machines, do not change the hash. The JSON shown to people keeps full precision (which is why `0.18000000000000002` appears above), and the hash sees `0.180000`.
- Replay recomputes the stages from the stored application, claims and parameter version. It reports a match only when the recomputed hash equals this one and no stage value differs from the stored one, so editing a stored stage is caught even if this hash is left alone.

`decision_hash` says "the same decision was computed". It does not by itself protect the stored record from being edited; that is the job of the audit chain (`integrity`).

## 5a. How a trace is stored and read back

- A stored trace is the payload of a `DECISION_MADE` event in the audit log. The payload is the trace without `integrity`.
- Reading a trace attaches `integrity = {seq, prev_hash, hash}` from the event row: the event's position in the log, the hash of the event before it, and the event's own hash.
- The event hash is `SHA-256(prev_hash + exact_json({seq, type, created_at, payload}))`. Unlike the decision hash it keeps every float exactly, so changing any stored digit of a trace breaks the chain.
- When the decision was recorded is the event's `created_at`, not a field of the trace. The decisions list shows it.
- One application under one parameter version is stored once. Deciding it again returns the stored trace.

## 6. Changing the schema

A change to any field in sections 2 to 4 changes `SCHEMA_VERSION` in `models/trace.py` and this document together. Traces already stored keep the version they were written with.

## 7. Phase 8 check

Re-read against `backend/app/models/trace.py` on 5 Dec 2026. `SCHEMA_VERSION` is still
`1.0`. Top-level fields, deterministic stages, `llm_calls`, `explanation`, `decision_hash`
coverage and `integrity`-on-read match the code. No schema edits in Phase 8.
