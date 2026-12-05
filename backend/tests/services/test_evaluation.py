from datetime import timedelta

import numpy as np
import pytest

from app.engine.calibrate import fit_calibration
from app.engine.pipeline import raw_probability
from app.learning.learn import Audit, ShadowRecord, learn
from app.learning.metrics import brier_score, expected_calibration_error
from app.models.claim import Attribute, SourceType
from app.models.learning import Attribution, AttributionClass, Outcome
from app.models.params import Params
from app.models.trace import DecisionLabel
from app.services import evaluation
from app.services.decisions import decide
from app.services.evaluation import (
    Bootstrap,
    ScoredCase,
    attribution_breakdown,
    bootstrap_rows,
    cases_from_traces,
    cohort_fit,
    compare_variants,
    cross_validate_calibration,
    learning_curve,
    reliability_diagram,
    score_cohort,
    variant_metrics,
)
from app.sim.cohorts import COHORTS, CohortRecord, build_cohort
from tests.conftest import AS_OF

APPROVE, REFER, REJECT = DecisionLabel.APPROVE, DecisionLabel.REFER_TO_HUMAN, DecisionLabel.REJECT
REPAID, DEFAULTED = Outcome.REPAID, Outcome.DEFAULTED
LEARNED_AT = AS_OF + timedelta(days=30)
BOOTSTRAP = Bootstrap(resamples=50, seed=9)

# Four applicants with a probability and one without.
CASES = [
    ScoredCase("T-0001", APPROVE, 0.9, REPAID),
    ScoredCase("T-0002", APPROVE, 0.6, DEFAULTED),
    ScoredCase("T-0003", REFER, 0.4, REPAID),
    ScoredCase("T-0004", REJECT, 0.2, DEFAULTED),
    ScoredCase("T-0005", REFER, None, REPAID),
]


@pytest.fixture(scope="module")
def learning_records() -> list[CohortRecord]:
    return build_cohort(COHORTS["L"], size=120)


@pytest.fixture(scope="module")
def shadow(learning_records: list[CohortRecord]) -> list[ShadowRecord]:
    return [
        ShadowRecord(record.application, record.claims, record.outcome)
        for record in learning_records
    ]


@pytest.fixture(scope="module")
def audits(learning_records: list[CohortRecord]) -> list[Audit]:
    """Audits of every third applicant."""
    return [
        Audit(record.application.application_id, record.truth.values())
        for record in learning_records[::3]
    ]


@pytest.fixture(scope="module")
def held_out() -> list[CohortRecord]:
    return build_cohort(COHORTS["H"], size=60)


# --- Metrics of one version --------------------------------------------------------


def test_variant_metrics_on_known_cases() -> None:
    metrics = variant_metrics(CASES)

    # Probability metrics are over the four applicants that have one.
    assert (metrics.n, metrics.unscored) == (4, 1)
    # Each sits alone in its bin: (0.1 + 0.6 + 0.6 + 0.2) / 4.
    assert metrics.ece == pytest.approx(0.375)
    assert metrics.brier == pytest.approx(0.1925)
    assert metrics.auc == pytest.approx(0.75)
    # Decision rates are over all five: an applicant without a probability was decided too.
    rates = metrics.rates
    assert rates.n == 5
    assert (rates.approval.numerator, rates.referral.numerator, rates.rejection.numerator) == (
        2,
        2,
        1,
    )
    assert rates.bad_approval.value == pytest.approx(0.5)
    assert (rates.good_rejection.numerator, rates.good_rejection.denominator) == (0, 1)


def test_cohort_fit_shows_the_two_averages_calibration_compares() -> None:
    fit = cohort_fit(CASES)

    assert fit.mean_predicted == pytest.approx((0.9 + 0.6 + 0.4 + 0.2) / 4)
    assert fit.share_repaid == pytest.approx(0.5)
    assert fit.brier == pytest.approx(0.1925)


def test_reliability_diagram_covers_every_scored_applicant() -> None:
    bins = reliability_diagram(CASES)

    assert len(bins) == 10
    assert sum(group.n for group in bins) == 4
    assert (bins[9].mean_predicted, bins[9].observed_rate) == pytest.approx((0.9, 1.0))


def test_metrics_need_at_least_one_probability() -> None:
    with pytest.raises(ValueError, match="no applicant has a probability"):
        variant_metrics([ScoredCase("T-0005", REFER, None, REPAID)])


# --- Scoring -------------------------------------------------------------------------


def test_scoring_in_memory_agrees_with_the_decision_service(
    trained_params: Params, held_out: list[CohortRecord]
) -> None:
    records = held_out[:15]
    traces = [decide(record.application, record.claims, trained_params) for record in records]

    cases = score_cohort(trained_params, records)

    assert cases == cases_from_traces(traces, records)
    assert [case.application_id for case in cases] == [
        record.application.application_id for record in records
    ]
    assert [case.outcome for case in cases] == [record.outcome for record in records]
    assert [case.label for case in cases] == [trace.stages.decision.label for trace in traces]


def test_cases_follow_the_records_and_need_one_trace_each(
    trained_params: Params, held_out: list[CohortRecord]
) -> None:
    records = held_out[:4]
    traces = [decide(record.application, record.claims, trained_params) for record in records]

    # The traces may arrive in any order; the cases come back in cohort order.
    assert [case.application_id for case in cases_from_traces(traces[::-1], records)] == [
        "H-0001",
        "H-0002",
        "H-0003",
        "H-0004",
    ]
    with pytest.raises(ValueError, match="no trace for application 'H-0004'"):
        cases_from_traces(traces[:3], records)
    with pytest.raises(ValueError, match="more than one trace"):
        cases_from_traces([*traces, traces[0]], records)


# --- Differences ---------------------------------------------------------------------


def test_bootstrap_rows_are_seeded_and_refer_to_existing_rows() -> None:
    rows = bootstrap_rows(30, Bootstrap(resamples=200, seed=4))

    assert rows.shape == (200, 30)
    assert rows.min() >= 0 and rows.max() <= 29
    assert np.array_equal(rows, bootstrap_rows(30, Bootstrap(resamples=200, seed=4)))
    assert not np.array_equal(rows, bootstrap_rows(30, Bootstrap(resamples=200, seed=5)))
    # Drawn with replacement: a resample repeats some applicants and leaves others out.
    assert len(set(rows[0].tolist())) < 30
    for size, resamples in ((0, 10), (10, 0)):
        with pytest.raises(ValueError, match="at least one row and one resample"):
            bootstrap_rows(size, Bootstrap(resamples, seed=1))


def test_compare_variants_is_candidate_minus_baseline_on_shared_applicants() -> None:
    outcomes = [REPAID, DEFAULTED, REPAID, REPAID, DEFAULTED, REPAID]
    numbered = [(f"T-{number:04d}", outcome) for number, outcome in enumerate(outcomes, 1)]
    coin_flip = [ScoredCase(i, REFER, 0.5, outcome) for i, outcome in numbered]
    perfect = [
        ScoredCase(i, REFER, 1.0 if outcome is REPAID else 0.0, outcome) for i, outcome in numbered
    ]

    differences = compare_variants(coin_flip, perfect, BOOTSTRAP)

    # Brier 0.25 against 0 on every resample; lower is better, so the candidate wins.
    assert differences.n == 6
    assert (differences.brier.point, differences.brier.ci_lo, differences.brier.ci_hi) == (
        pytest.approx(-0.25),
        pytest.approx(-0.25),
        pytest.approx(-0.25),
    )
    assert differences.brier.excludes_zero
    assert differences.brier.resamples == 50

    same = compare_variants(coin_flip, coin_flip, BOOTSTRAP)
    assert (same.ece.point, same.adaptive_ece.point, same.brier.point) == (0, 0, 0)
    assert not same.ece.excludes_zero


def test_compare_variants_leaves_out_applicants_without_a_probability() -> None:
    baseline = CASES
    candidate = [case._replace(p_cal=None) if case.p_cal == 0.2 else case for case in CASES]

    # T-0004 has no probability under the candidate and T-0005 under neither.
    assert compare_variants(baseline, candidate, BOOTSTRAP).n == 3

    nothing = [case._replace(p_cal=None) for case in CASES]
    with pytest.raises(ValueError, match="no applicant has a probability under both"):
        compare_variants(baseline, nothing, BOOTSTRAP)


def test_compare_variants_needs_the_same_applicants_in_the_same_order() -> None:
    # Paired resampling would otherwise compare one applicant's forecast with another's.
    with pytest.raises(ValueError, match="not scored on the same applicants"):
        compare_variants(CASES, CASES[::-1], BOOTSTRAP)
    with pytest.raises(ValueError, match="not scored on the same applicants"):
        compare_variants(CASES, CASES[:4], BOOTSTRAP)


# --- Learning curve --------------------------------------------------------------------


def test_learning_curve_learns_from_the_first_k_and_measures_on_the_held_out_cohort(
    trained_params: Params,
    shadow: list[ShadowRecord],
    audits: list[Audit],
    held_out: list[CohortRecord],
) -> None:
    curve = learning_curve(
        trained_params, shadow, audits, held_out, (120, 0, 60, 500, 60), BOOTSTRAP, LEARNED_AT
    )

    # In order, without repeats, and without the point there is no data for.
    assert [point.outcomes for point in curve] == [0, 60, 120]
    # Every third applicant was audited.
    assert [point.audits for point in curve] == [0, 20, 40]

    def held_out_scores(params: Params) -> tuple[list[float], list[bool]]:
        cases = [case for case in score_cohort(params, held_out) if case.p_cal is not None]
        return [case.p_cal for case in cases], [case.outcome is REPAID for case in cases]

    # k = 0 is the parent version itself.
    start = curve[0]
    assert start.calibration == "identity"
    assert start.ece.point == pytest.approx(
        expected_calibration_error(*held_out_scores(trained_params))
    )
    assert {(item.source_type, item.attribute): item.mean for item in start.reliabilities} == {
        (item.source_type, item.attribute): item.mean for item in trained_params.reliabilities
    }
    # The last point is the full learning step.
    full = learn(trained_params, shadow, audits, created_at=LEARNED_AT).params
    assert curve[-1].calibration == full.calibration.method == "isotonic"
    assert curve[-1].brier.point == pytest.approx(brier_score(*held_out_scores(full)))
    assert curve[-1].brier.ci_lo <= curve[-1].brier.point <= curve[-1].brier.ci_hi
    assert curve[-1].brier.resamples == BOOTSTRAP.resamples


# --- Cross-validated calibration ---------------------------------------------------------


def test_cross_validation_never_calibrates_an_applicant_with_its_own_outcome(
    trained_params: Params, shadow: list[ShadowRecord], monkeypatch: pytest.MonkeyPatch
) -> None:
    scored = [
        (p_raw, record.outcome is REPAID)
        for record in shadow
        if (p_raw := raw_probability(record.application, record.claims, trained_params)) is not None
    ]
    fitted_on: list[list[tuple[float, bool]]] = []

    def spy(p_raw: list[float], repaid: list[bool]):
        fitted_on.append(list(zip(p_raw, repaid, strict=True)))
        return fit_calibration(p_raw, repaid)

    monkeypatch.setattr(evaluation, "fit_calibration", spy)

    result = cross_validate_calibration(trained_params, shadow, folds=4)

    # One fit per fold, each on exactly the applicants outside that fold.
    assert len(fitted_on) == 4
    for fold, training in enumerate(fitted_on):
        assert training == [item for index, item in enumerate(scored) if index % 4 != fold]
    assert (result.folds, result.raw.n, result.fitted.n) == (4, len(scored), len(scored))
    assert result.raw.brier == pytest.approx(
        brier_score([p for p, _ in scored], [y for _, y in scored])
    )


def test_cross_validation_with_too_little_to_fit_reports_the_raw_probabilities(
    trained_params: Params, shadow: list[ShadowRecord]
) -> None:
    # Forty applicants in five folds: every fit sees 32 outcomes, fewer than the 50 a
    # calibration needs, so each "fitted" value is the raw probability.
    result = cross_validate_calibration(trained_params, shadow[:40], folds=5)

    assert result.fitted == result.raw
    # Fewer applicants than folds, or a single fold, is no cross-validation at all.
    assert cross_validate_calibration(trained_params, shadow[:3], folds=5) is None
    assert cross_validate_calibration(trained_params, shadow, folds=1) is None


# --- Attribution breakdown ---------------------------------------------------------------


def _attribution(
    number: int,
    attribution_class: AttributionClass,
    culprit: tuple[Attribute, SourceType] | None = None,
    outcome: Outcome = DEFAULTED,
) -> Attribution:
    fields = {}
    if culprit is not None:
        fields = {
            "culprit_attribute": culprit[0],
            "culprit_source_type": culprit[1],
            "culprit_claim_id": f"clm_{number}",
            "claim_ids": (f"clm_{number}",),
        }
    return Attribution(
        trace_id=f"trc_{number:016x}",
        application_id=f"L-{number:04d}",
        params_version="v0",
        outcome=outcome,
        p_used=0.9 if outcome is DEFAULTED else 0.1,
        p_oracle=0.5,
        attribution_class=attribution_class,
        deltas=(),
        **fields,
    )


def test_attribution_breakdown_counts_every_class() -> None:
    tenure_form = (Attribute.TENURE_MONTHS, SourceType.SELF_DECLARED)
    bureau_score = (Attribute.BUREAU_SCORE, SourceType.BUREAU_API)
    attributions = [
        _attribution(1, AttributionClass.IRREDUCIBLE_RISK),
        _attribution(2, AttributionClass.STALE_OR_NOISY_SOURCE, bureau_score, outcome=REPAID),
        _attribution(3, AttributionClass.MISSING_VERIFICATION, tenure_form),
        _attribution(4, AttributionClass.IRREDUCIBLE_RISK),
        _attribution(5, AttributionClass.MISSING_VERIFICATION, tenure_form),
        _attribution(6, AttributionClass.IRREDUCIBLE_RISK),
    ]

    breakdown = attribution_breakdown(attributions, outcomes=50)

    assert (breakdown.misses.numerator, breakdown.misses.denominator) == (6, 50)
    assert breakdown.misses.value == pytest.approx(0.12)
    assert (
        breakdown.defaulted_despite_high_probability,
        breakdown.repaid_despite_low_probability,
    ) == (5, 1)
    # Every class is listed, the irreducible one and the empty ones included.
    assert [
        (item.attribution_class.value, item.share.numerator) for item in breakdown.by_class
    ] == [
        ("IRREDUCIBLE_RISK", 3),
        ("MISSING_VERIFICATION", 2),
        ("CONFLICT_MISRESOLVED", 0),
        ("STALE_OR_NOISY_SOURCE", 1),
        ("UNRELIABLE_SOURCE_USED", 0),
    ]
    assert breakdown.by_class[0].share.value == pytest.approx(0.5)
    assert all(item.share.denominator == 6 for item in breakdown.by_class)
    # Culprits, most frequent first; an irreducible miss has none.
    assert [(item.attribute, item.source_type, item.count) for item in breakdown.by_culprit] == [
        (*tenure_form, 2),
        (*bureau_score, 1),
    ]


def test_attribution_breakdown_without_misses_has_no_shares() -> None:
    breakdown = attribution_breakdown([], outcomes=50)

    assert breakdown.misses.value == 0.0
    # A share of zero misses is undefined, not 0%.
    assert all(item.share.value is None for item in breakdown.by_class)
    assert breakdown.by_culprit == ()
