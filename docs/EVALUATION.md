# TrustChain AI — Evaluation

What was measured, how, on what data, and what the numbers do and do not show.

Every number in section 4 is printed by `python -m app.cli report` from `results/experiment.json`; the block there is that command's output, unedited. The file is written by one command from an empty audit log (section 7). Numbers quoted in the text of the other sections are copied from that block or from the result file.

Run described here: regenerated 7 Dec 2026 (11:16 UTC), 1,000 bootstrap resamples, cohorts S/L/H = 800/300/300. The result file may still record `code_dirty: true` until leftover commits land and `experiment --reset` is run once more on a clean tree.

## 1. Summary

- Learning did not improve the held-out result. Under v1, expected calibration error on cohort H is practically unchanged (difference −0.0011, 95% interval [−0.0286, +0.0207], which contains zero), and the Brier score is worse (difference +0.0094, 95% interval [+0.0022, +0.0161], which excludes zero). Log loss and AUC are worse as well.
- The ablations locate the cause in the calibration step, not in the reliability update. With the reliabilities learned and the calibration left alone, no difference is distinguishable from zero. With the calibration learned and the reliabilities left alone, the Brier score is worse and the interval excludes zero.
- The reason, measured on cohort L alone: v0's probabilities are already well calibrated in aggregate (the risk model was trained on 800 verified records), and an isotonic curve fitted on 300 outcomes, 40 of them defaults, overfits. In five-fold cross-validation inside L the fitted calibration is worse than no calibration on every measure. Section 5 has the figures.
- What does work as designed: the audit moves each source's reliability toward how often that source was actually right; every confident miss is investigated and attributed; every step is in the audit log, the chain verifies, and all 900 stored decisions replay, including the 300 made with the learned calibration.
- Attribution on L: 35 confident misses in 300 outcomes. 31 are irreducible risk (the applicant's true values gave nearly the same probability), 3 are missing verification, 1 is a stale bureau report.
- No illustration pair exists under the stated criteria: none of the 7 applicants that v0 approved and that defaulted is an evidence failure.
- Nothing was changed after seeing these numbers: no threshold, prior, cohort size, seed or simulator parameter. Three possible next steps are listed in section 6 for the owner to decide.

## 2. Data: the simulator

All data is synthetic. Applicants, the five evidence sources and the outcomes come from `backend/app/sim`. The numbers below describe that simulator, not a loan portfolio.

### 2.1 Applicants (decision D14, `SimConfig` in `sim/generator.py`)

| Quantity | Distribution |
|---|---|
| Monthly income | Lognormal, median ₹55,000, sigma 0.5, clipped to ₹15,000–₹500,000, rounded to ₹100 |
| Tenure in the current job | Gamma(shape 1.5, scale 24) months |
| Bureau score | Normal(700, 60), clipped to 300–900 |
| Existing EMI | Zero with probability 0.35, otherwise income × Beta(2, 8) |
| Loan tenor | 12, 24, 36, 48 or 60 months with weights 0.05, 0.15, 0.30, 0.25, 0.25 |
| Requested amount | income × (1 + 13 × Beta(1, 3)), rounded to ₹1,000 |
| Interest rate | 14% a year |

### 2.2 Who defaults

`logit(P(default)) = b0 + 5.0 × max(0, EMI ratio − 0.30) + 0.015 × (700 − bureau score) + 0.8 × [tenure < 12 months] + N(0, 0.5)`, on the applicant's true values. `b0` is solved so that the expected default rate is 15%. The outcome is one draw from that probability.

The engine's risk model is a logistic regression on four standardised features (EMI ratio, bureau score, tenure in months, loan-to-income). It does not have the simulator's functional form (no knee at 0.30, no step at 12 months), so it is an approximation of the truth, not a copy of it.

### 2.3 Evidence sources (`sim/sources.py`)

| Source | Present | Noise |
|---|---|---|
| Self-declared (income, tenure, existing EMI) | Always | Income inflated by 15–60% with probability 0.35; tenure inflated by 6–36 months with probability 0.30; existing EMI understated (30–100% of it hidden) with probability 0.40; otherwise within 3% |
| Salary slip (income) | 85% | Forged, 20–50% too high, with probability 0.10; otherwise within 2% |
| Income-tax return (income) | 45% | Within 5%; 60–330 days old |
| Employer verification (tenure) | 55% | Exact |
| Credit bureau (score, existing EMI) | Always | Stale with probability 0.10: 180–540 days old, score = truth + N(0, 40), existing EMI = 40–100% of the truth; otherwise score within 10 points and EMI within 3% |

### 2.4 Cohorts

| Cohort | Size | Seed | Used for | Defaulted |
|---|---:|---:|---|---:|
| S | 800 | 5011 | History: the risk model of v0 is trained on it. Nothing else. | 120 |
| L | 300 | 5023 | Learning: decided in shadow mode under v0; its outcomes and audits produce v1. | 40 |
| H | 300 | 5039 | Held-out evaluation. Never used for fitting or for choosing anything. | 41 |

The cohorts follow each other in time and share nothing but the generator.

## 3. Protocol

One command runs these steps from an empty audit log. Steps 1 to 7 write events; step 8 only measures.

1. Train the risk model on S and store parameter version v0: the policy pack's prior reliabilities, that risk model, identity calibration.
2. Decide all of L under v0.
3. Record the outcome of every L applicant. This is shadow mode: outcomes are observed for everyone, including applicants the engine rejected or referred. A lender does not see those.
4. Draw the random audit: 30% of L (90 applicants), chosen by a generator seeded with 5059 that sees application ids only, never outcomes or decisions. The audit records each chosen applicant's true values.
5. Investigate every confident miss in L (a default at a recorded P(repay) of 0.70 or more, or a repayment at 0.30 or less): record the true values with the reason `MISS_INVESTIGATION`, and attribute the miss.
6. Learn v1. Reliabilities are updated from the random audit only: for each audited applicant, every claim within tolerance of the truth adds one to α of its (source, attribute), every other claim adds one to β. L is then scored again under the new reliabilities, and an isotonic calibration is fitted on those raw probabilities and the outcomes. Miss investigations never enter the reliabilities; they would bias them, because misses are not a random sample.
7. Decide all of H under v0 and under v1.
8. Measure on H, for four variants: v0, v1, and two ablations computed in memory (`calibration_only`: v0's reliabilities with a calibration fitted on L; `reliability_only`: the learned reliabilities with v0's identity calibration).

Measures. Probability quality on the applicants that have a probability: expected calibration error with ten equal-width bins (ECE), with ten equal-count bins (adaptive ECE), Brier score, log loss, AUC. Decision rates over all applicants: approvals, referrals, rejections, defaults among the approved (bad approvals), repayments among the rejected (good rejections), each with its counts. A rate with an empty denominator is reported as not available, never as zero.

Uncertainty. Differences from v0 are paired: the same 300 applicants are scored under both versions, and 1,000 bootstrap resamples of those applicants (seed 5077, the same resampled rows for every variant and metric) give the 2.5% and 97.5% quantiles of the difference. "Excludes zero" means the whole interval lies on one side of zero.

What keeps H out of learning. The learning service refuses an outcome or a verification whose application id belongs to cohort H. Tests check that every record passed to `learn` during an experiment, including the ablations and the learning curve, is from L, and that no outcome, verification or attribution event in the log belongs to H (`test_h_not_used_for_fitting`). The evaluation reads H's outcomes from the simulator's records in memory, for measurement only; they are not written to the log. The illustration-pair search also reads H's true values in memory, to describe cases, and feeds nothing back.

## 4. Results

Metrics below match `results/experiment.json` (and `python -m app.cli report` for that file).

```text
TrustChain AI experiment (synthetic data; see the caveat at the end)
  generated 2026-12-07T11:16:58+00:00 in 132.8 s, code 999f905 plus uncommitted changes, 1962 events in the audit log
  cohorts: S 800 (history, 15.0% defaulted), L 300 (learning, 13.3% defaulted), H 300 (held-out evaluation, 13.7% defaulted)
  seeds: cohorts S 5011, L 5023, H 5039; audit 5059 (30.0% of the learning cohort); bootstrap 5077 (1000 resamples)

Held-out cohort: 300 applicants. Probability metrics are over the n applicants with a probability; lower is better except for AUC.
  variant           n    ECE     adaptive ECE  Brier   log loss  AUC     approve  refer  reject  bad approvals  good rejections
  v0                300  0.0328  0.0489        0.0942  0.3236    0.7775  144      53     103     7/144 (4.9%)   75/103 (72.8%)
  v1                300  0.0317  0.0403        0.1036  0.3486    0.7346  141      59     100     7/141 (4.9%)   73/100 (73.0%)
  calibration_only  300  0.0467  0.0414        0.1016  0.3414    0.7551  144      53     103     7/144 (4.9%)   75/103 (72.8%)
  reliability_only  300  0.0359  0.0504        0.0946  0.3260    0.7701  143      57     100     7/143 (4.9%)   73/100 (73.0%)
  bad approvals: defaulted among the approved; good rejections: repaid among the rejected

Difference from v0 on the held-out cohort (variant minus v0; negative is better). Paired bootstrap, 1000 resamples.
  variant           metric        difference  95% interval        interval excludes zero
  v1                ECE           -0.0011     [-0.0286, +0.0207]  no
  v1                adaptive ECE  -0.0086     [-0.0399, +0.0279]  no
  v1                Brier         +0.0094     [+0.0022, +0.0161]  yes, worse
  calibration_only  ECE           +0.0139     [-0.0238, +0.0409]  no
  calibration_only  adaptive ECE  -0.0075     [-0.0358, +0.0273]  no
  calibration_only  Brier         +0.0074     [+0.0007, +0.0139]  yes, worse
  reliability_only  ECE           +0.0031     [-0.0075, +0.0134]  no
  reliability_only  adaptive ECE  +0.0014     [-0.0159, +0.0227]  no
  reliability_only  Brier         +0.0004     [-0.0018, +0.0028]  no

What learning changed (v0 -> v1), from 300 outcomes and 90 random audits
  source                 attribute       mean before  mean after  audited correct  wrong
  SELF_DECLARED          monthly_income  0.600        0.710       65               25
  SELF_DECLARED          tenure_months   0.600        0.700       64               26
  SELF_DECLARED          existing_emi    0.600        0.800       74               16
  SALARY_SLIP            monthly_income  0.900        0.901       73               8
  ITR                    monthly_income  0.850        0.967       36               0
  EMPLOYER_VERIFICATION  tenure_months   0.850        0.976       53               0
  BUREAU_API             bureau_score    0.900        0.930       84               6
  BUREAU_API             existing_emi    0.900        0.950       86               4
  calibration: identity -> isotonic; fitted on 300 outcomes (260 repaid), 14 knots, 10 interval bins

Learning curve: held-out ECE and Brier after learning from the first k outcomes
  outcomes  audits  calibration  ECE     95% interval      Brier   95% interval
  0         0       identity     0.0324  [0.0228, 0.0744]  0.0940  [0.0689, 0.1174]
  25        4       identity     0.0326  [0.0230, 0.0744]  0.0941  [0.0690, 0.1174]
  50        13      isotonic     0.0706  [0.0390, 0.1085]  0.1132  [0.0880, 0.1382]
  100       28      isotonic     0.0582  [0.0391, 0.0989]  0.1066  [0.0820, 0.1294]
  200       54      isotonic     0.0363  [0.0129, 0.0735]  0.1074  [0.0815, 0.1320]
  300       90      isotonic     0.0317  [0.0186, 0.0685]  0.1036  [0.0774, 0.1273]

Attribution of confident misses in the learning cohort: 35/300 (11.7%) of the recorded outcomes
  defaulted at P(repay) >= 0.70: 34; repaid at P(repay) <= 0.30: 1
  class                   misses  share
  IRREDUCIBLE_RISK        31      88.6%
  MISSING_VERIFICATION    3       8.6%
  CONFLICT_MISRESOLVED    0       0.0%
  STALE_OR_NOISY_SOURCE   1       2.9%
  UNRELIABLE_SOURCE_USED  0       0.0%
  class                  culprit attribute  source         misses
  MISSING_VERIFICATION   tenure_months      SELF_DECLARED  2
  MISSING_VERIFICATION   monthly_income     SELF_DECLARED  1
  STALE_OR_NOISY_SOURCE  bureau_score       BUREAU_API     1

Diagnostics (measurement only; nothing here is used for fitting)
  version on cohort       n    mean predicted  share repaid  ECE     Brier
  v0 on S                 800  0.8583          0.8500        0.0255  0.1094
  v0 on L                 300  0.8599          0.8667        0.0486  0.1167
  v0 on H                 300  0.8547          0.8633        0.0328  0.0942
  v1 on L (fitted on it)  300  0.8651          0.8667        0.0015  0.1073
  calibration cross-validated on the learning cohort alone (5 folds, n = 300):
                               ECE     Brier   log loss
    no calibration             0.0436  0.1177  0.3814
    fitted on the other folds  0.0520  0.1207  0.4021

Illustration pair on the held-out cohort (v0 against v1; similar means a distance of at most 1.00)
  approved by v0 and defaulted: 7; of those, evidence failures: 0; defaulted and held back by v1: 34
  No pair found. 7 applicants approved under the old version defaulted, and every one of those misses is attributed to IRREDUCIBLE_RISK: none is an evidence failure.
  Closest candidate:
    case A  H-0079 DEFAULTED: APPROVE at 0.831 -> APPROVE at 0.851
            attribution IRREDUCIBLE_RISK (P used 0.831, with the truth 0.820)
    case B  H-0193 DEFAULTED: REFER_TO_HUMAN at 0.786 -> REFER_TO_HUMAN at 0.750
            distance from A 0.66
    [x] a_approved_by_old_version
    [x] a_defaulted
    [ ] a_attributed_to_evidence
    [x] b_defaulted
    [x] b_referred_or_rejected_by_new_version
    [x] b_similar_to_a

Caveat: Every applicant, evidence source and outcome is synthetic, produced by the simulator in app/sim. Cohort L was decided in shadow mode: the outcome of every applicant is observed whatever the decision was, which a lender does not see for applicants it rejects. The numbers describe this simulator, not a real loan portfolio.
```

## 5. Reading the results

### 5.1 The held-out comparison

The quantity the project set out to improve is calibration on H. It did not improve: the ECE difference is −0.0011 with an interval that reaches from −0.0286 to +0.0207, far wider than the difference itself and on both sides of zero. The adaptive ECE difference (−0.0086) points the same way and is equally indistinguishable from zero.

The Brier score, which also rewards telling good applicants from bad ones, got worse by 0.0094, and that interval excludes zero. AUC fell from 0.7775 to 0.7346 and log loss rose from 0.3236 to 0.3486 (no intervals were computed for those two).

Decisions hardly moved: 141 approvals against 144, 59 referrals against 53, 100 rejections against 103. The same 7 approved applicants defaulted under both versions.

### 5.2 What the ablations show

| Variant | What it isolates | Result against v0 |
|---|---|---|
| `reliability_only` | The reliability update alone | Nothing distinguishable from zero: ECE +0.0031, Brier +0.0004, both intervals contain zero |
| `calibration_only` | The fitted calibration alone | Brier +0.0074, interval excludes zero (worse). ECE +0.0139, interval contains zero |
| v1 | Both | Brier +0.0094, interval excludes zero (worse). ECE −0.0011, interval contains zero |

So the damage comes with the calibration. The reliability update neither helps nor hurts measurably on 300 applicants.

### 5.3 The three checks the plan prescribes for this case

1. Is the reliability update hurting? No. See `reliability_only` above. The reliabilities that moved are in the "What learning changed" table; they moved toward the shares the audit observed (for example self-declared income was right for 65 of 90 audited applicants, and its mean went from the prior 0.600 to 0.710).
2. Do L and H look alike under v0? Yes. Mean predicted P(repay) is 0.8599 on L and 0.8547 on H; the shares that repaid are 0.8667 and 0.8633. There is no sign of a mismatch between the cohorts.
3. Is the isotonic fit overfitting? Yes. On L, where it was fitted, v1's ECE is 0.0015; on H it is 0.0317. And without touching H at all: in five-fold cross-validation inside L, fitting the calibration on four folds and scoring the fifth gives ECE 0.0520, Brier 0.1207 and log loss 0.4021, against 0.0436, 0.1177 and 0.3814 for the uncalibrated probabilities. On L's own evidence the fitted calibration should not have been adopted.

### 5.4 Why

- v0 has little miscalibration to remove. Its risk model was fitted on 800 verified records from the same generator. Mean predicted against observed: 0.8583 against 0.8500 on S, 0.8599 against 0.8667 on L, 0.8547 against 0.8633 on H. Its ECE on H is 0.0328 before any learning.
- 300 outcomes with 40 defaults are few for a non-parametric curve. The fitted curve has seven flat levels (0.50, 0.75, 0.85, 0.90, 0.91, 0.96, 0.99) joined by short ramps. Every raw probability between 0.42 and 0.81 becomes 0.75. Applicants the risk model could tell apart get the same number, which is what lowers AUC and raises the Brier score.
- The learning curve shows the same thing from the other side. With 0 or 25 outcomes the fallback keeps the identity and the result equals v0. At 50 outcomes the first fitted curve is the worst point (ECE 0.0706). More outcomes bring it back toward v0 (0.0317 at 300) but not past it.

### 5.5 What the learning step did get right

The audit-based reliabilities are the part of learning that can be checked against the simulator's known noise rates, and they agree with them: income-tax returns and employer verification were never wrong in the audit (36 of 36, 53 of 53) and both rose above the salary slip, which was wrong in 8 of 81 audited cases against a forgery rate of 10%. Under v0 the slip (0.90) outranked the return (0.85); under v1 the return (0.967) outranks the slip (0.901), so a forged slip that meets a return now loses the resolution. The gap between the two (0.066) is still below the ambiguity margin of 0.10, so such a conflict is referred to a human under v1 as it was under v0. On H this affects too few applicants to move an aggregate metric, as risk R1 in the plan expected.

### 5.6 Attribution

35 of the 300 L decisions were confident misses: 34 defaults at a recorded P(repay) of 0.70 or more, and 1 repayment at 0.30 or less. For 31 of them the applicant's true values give a probability within 0.05 of the one used, so better evidence would not have changed the prediction: with a 15% base default rate and noise in the outcome, most defaults among confident approvals are bad luck, not bad evidence. The remaining 4 are evidence failures: 3 where only a self-declared value existed (tenure twice, income once) and 1 stale bureau score.

Two classes, `CONFLICT_MISRESOLVED` and `UNRELIABLE_SOURCE_USED`, did not occur in L. They are exercised by constructed cases in the tests only.

### 5.7 Illustration pair

The search looks in H for an applicant that v0 approved, that defaulted, and whose miss is an evidence failure, and then for the nearest similar applicant that also defaulted and that v1 refers or rejects. None of the 7 approved-and-defaulted applicants is an evidence failure, so there is no pair. The closest candidate (H-0079 and H-0193, distance 0.66) meets every criterion except that one. The criteria were not loosened. This is risk R2 of the plan occurring as predicted.

## 6. Limitations and what was not done

- Synthetic data, one generator. The sources' noise is independent of the applicant's risk, which real misreporting is not.
- Shadow mode. Every outcome in L is observed. With outcomes for approved applicants only, calibration would have to deal with selection, which is not attempted here.
- One draw of each cohort, one audit seed. The bootstrap interval covers resampling of H's 300 applicants. It does not cover a different L, a different audit, or a different S.
- n = 300 with 41 defaults in H. A difference in ECE of the size seen here cannot be told from zero at this size.
- The bootstrap intervals of ECE itself (learning-curve table) are not centred on the point value: ECE is never negative and a resample adds noise to every bin, so resampled values lie above the point value more often than below. For the paired differences this should matter less, since both versions are resampled on the same rows; that expectation was not measured.
- No interval was computed for AUC, log loss or the decision rates.
- Attribution uses the simulator's true values. In a real setting an investigation would itself be an uncertain source.
- The thresholds of the decision rule were not tuned, on any cohort.
- Nothing in the simulator, the policy pack, the priors, the cohort sizes or the seeds was changed in this phase, on any cohort.

Options that were considered and deliberately not applied, because each is a design decision that should not be taken after seeing held-out numbers without saying so:

| | Option | Uses H? | Note |
|---|---|---|---|
| A | Keep the system as specified and report this result | — | What this document does |
| B | Acceptance guard: adopt a fitted calibration only if it beats the calibration in force in cross-validation on the learning cohort | No, L only | On this run the guard would have kept the identity, making v1 equal to `reliability_only`. It would have to be reported as added after the first look at H. |
| C | A larger additional held-out cohort from the same generator with a new seed, reported next to H | A new cohort | Narrows the intervals; it does not change what learning does. Risk R1 in the plan offered this as a supplement. |

## 7. Reproduce

From the repository root (PowerShell; `python scripts/tasks.py <task>` is the same thing):

```powershell
.\tasks.ps1 seed                 # only if data/cohorts/ does not exist yet
.\tasks.ps1 experiment --reset   # deletes the audit log, runs everything, writes results/experiment.json
cd backend
.venv\Scripts\python -m app.cli report      # prints the stored result again
.venv\Scripts\python -m app.cli verify      # ok: true, 1962 events
.venv\Scripts\python -m app.cli replay --all   # 900 decisions, all matched
.venv\Scripts\python -m app.cli wow-pair    # the illustration-pair search on the log
```

The run takes about two minutes. Metrics are the same on every run: the cohorts, the audit and the bootstrap are seeded, and the engine is deterministic. A trial run and the run reported here gave identical point values. What differs between runs is the time events were written, and with it the event hashes and the head hash of the audit log.

## 8. Notes on this run

- The result file records `code_commit: 999f905…` with `code_dirty: true`, because local changes were present when the run was made. Running `experiment --reset` again on a clean commit rewrites the file against that commit, with the same metrics.
- Audit log after the run: 1,962 events (2 parameter versions, 600 applications, 900 decisions, 300 outcomes, 125 verifications, 35 attributions); `verify` reports `ok: true`; `replay --all` matches 900 of 900.
- `H-0001` under v0 has the same decision hash as in Phases 2 and 3 (`86f2a871…def39`).

## 9. Phase 8 check

This document was re-read against the committed `results/experiment.json` on 5 Dec 2026
(Phase 8). Section 1 and the tables still match the file: ECE Δ CI includes zero; Brier Δ
CI excludes zero (worse under v1); wow_pair.pair is null. No numbers were hand-edited.
