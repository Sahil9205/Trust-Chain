import math

import numpy as np
import pytest

from app.learning.metrics import (
    adaptive_calibration_error,
    auc,
    bootstrap_metric,
    brier_score,
    decision_rates,
    expected_calibration_error,
    log_loss,
    paired_bootstrap_difference,
    reliability_bins,
)
from app.models.learning import Outcome
from app.models.trace import DecisionLabel

APPROVE, REFER, REJECT = DecisionLabel.APPROVE, DecisionLabel.REFER_TO_HUMAN, DecisionLabel.REJECT
REPAID, DEFAULTED = Outcome.REPAID, Outcome.DEFAULTED


def _outcomes(repaid: int, total: int) -> list[bool]:
    return [True] * repaid + [False] * (total - repaid)


# --- Calibration error -----------------------------------------------------------


def test_ece_known_values() -> None:
    # Calibrated: of ten applicants given 0.8, eight repaid; of ten given 0.2, two did.
    calibrated = ([0.8] * 10 + [0.2] * 10, _outcomes(8, 10) + _outcomes(2, 10))
    assert expected_calibration_error(*calibrated) == pytest.approx(0.0)

    # Miscalibrated: ten at 0.9 of whom six repaid (off by 0.3) and thirty at 0.3 of whom
    # twelve repaid (off by 0.1): 10/40 * 0.3 + 30/40 * 0.1 = 0.15.
    off = ([0.9] * 10 + [0.3] * 30, _outcomes(6, 10) + _outcomes(12, 30))
    assert expected_calibration_error(*off) == pytest.approx(0.15)


def test_a_prediction_on_a_bin_edge_goes_to_the_bin_above() -> None:
    bins = reliability_bins([0.0, 0.3, 0.3, 1.0], [False, True, False, True])

    assert len(bins) == 10
    assert [(round(group.lower, 1), group.n) for group in bins if group.n] == [
        (0.0, 1),
        (0.3, 2),
        (0.9, 1),  # 1.0 has no bin above it and belongs to the last one
    ]
    assert (bins[3].mean_predicted, bins[3].observed_rate) == pytest.approx((0.3, 0.5))
    # A bin nothing fell into is kept, with no rate rather than a rate of zero.
    assert (bins[5].n, bins[5].mean_predicted, bins[5].observed_rate) == (0, None, None)


def test_adaptive_ece_uses_bins_of_equal_count() -> None:
    probabilities, repaid = [0.1, 0.2, 0.3, 0.4], [False, False, True, True]

    # Two bins of two: (0.1, 0.2) predicts 0.15 and sees 0; (0.3, 0.4) predicts 0.35 and
    # sees 1. Mean gap = (0.15 + 0.65) / 2.
    assert expected_calibration_error(
        probabilities, repaid, bins=2, adaptive=True
    ) == pytest.approx(0.40)
    # Two bins of equal width put all four in [0, 0.5): predicts 0.25, sees 0.5.
    assert expected_calibration_error(probabilities, repaid, bins=2) == pytest.approx(0.25)


def test_adaptive_ece_with_fewer_predictions_than_bins() -> None:
    # Three predictions cannot fill ten bins; each is its own bin: (0.1 + 0.4 + 0.2) / 3.
    assert adaptive_calibration_error([0.1, 0.6, 0.8], [False, True, True]) == pytest.approx(
        0.7 / 3
    )


# --- Brier, log loss, AUC ----------------------------------------------------------


def test_brier_logloss_auc_known_values() -> None:
    probabilities, repaid = [0.9, 0.6, 0.4, 0.2], [True, False, True, False]

    # (0.1^2 + 0.6^2 + 0.6^2 + 0.2^2) / 4
    assert brier_score(probabilities, repaid) == pytest.approx(0.1925)
    # -(ln 0.9 + ln 0.4 + ln 0.4 + ln 0.8) / 4
    assert log_loss(probabilities, repaid) == pytest.approx(
        -(math.log(0.9) + 2 * math.log(0.4) + math.log(0.8)) / 4
    )
    assert log_loss(probabilities, repaid) == pytest.approx(0.54027, abs=1e-5)
    # Repaid 0.9 and 0.4 against defaulted 0.6 and 0.2: three of the four pairs are in order.
    assert auc(probabilities, repaid) == pytest.approx(0.75)


def test_auc_counts_a_tie_as_half_and_needs_both_outcomes() -> None:
    assert auc([0.5, 0.5], [True, False]) == pytest.approx(0.5)
    # 0.7 beats 0.3 and ties with 0.7: (1 + 0.5) / 2.
    assert auc([0.7, 0.7, 0.3], [True, False, False]) == pytest.approx(0.75)
    assert auc([0.9, 0.1], [False, True]) == pytest.approx(0.0)
    assert auc([0.9, 0.8], [True, True]) is None


def test_log_loss_of_a_certain_and_wrong_prediction_is_large_but_finite() -> None:
    loss = log_loss([1.0], [False])

    assert math.isfinite(loss)
    # The probability is held 1e-15 away from certainty: -ln(1e-15) = 34.54.
    assert loss == pytest.approx(34.54, abs=0.01)


@pytest.mark.parametrize(
    ("probabilities", "repaid", "message"),
    [
        ([0.2, 0.4], [True], "same length"),
        ([], [], "at least one prediction"),
        ([0.2, 1.01], [True, False], "between 0 and 1"),
        ([-0.1], [True], "between 0 and 1"),
    ],
)
def test_metrics_reject_input_that_is_not_probabilities_and_outcomes(
    probabilities: list[float], repaid: list[bool], message: str
) -> None:
    for metric in (expected_calibration_error, brier_score, log_loss, auc):
        with pytest.raises(ValueError, match=message):
            metric(probabilities, repaid)


# --- Decision rates ------------------------------------------------------------------


def test_rate_denominators() -> None:
    labels = [APPROVE, APPROVE, APPROVE, REFER, REJECT, REJECT]
    outcomes = [REPAID, DEFAULTED, REPAID, DEFAULTED, REPAID, DEFAULTED]

    rates = decision_rates(labels, outcomes)

    assert rates.n == 6
    assert (rates.approval.numerator, rates.approval.denominator) == (3, 6)
    assert rates.referral.value == pytest.approx(1 / 6)
    assert rates.rejection.value == pytest.approx(2 / 6)
    # D22: defaults among the approved over the approved, not over all applicants.
    assert (rates.bad_approval.numerator, rates.bad_approval.denominator) == (1, 3)
    assert rates.bad_approval.value == pytest.approx(1 / 3)
    # Repaid among the rejected over the rejected.
    assert (rates.good_rejection.numerator, rates.good_rejection.denominator) == (1, 2)
    assert rates.good_rejection.value == pytest.approx(0.5)


def test_a_rate_with_nothing_in_its_denominator_is_absent_not_zero() -> None:
    # Nobody approved: "0% bad approvals" would read as a perfect record.
    rates = decision_rates([REFER, REJECT], [DEFAULTED, DEFAULTED])

    assert (rates.bad_approval.denominator, rates.bad_approval.value) == (0, None)
    assert (rates.approval.numerator, rates.approval.value) == (0, 0.0)
    assert rates.good_rejection.value == 0.0

    nobody_rejected = decision_rates([APPROVE], [REPAID])
    assert nobody_rejected.good_rejection.value is None
    assert nobody_rejected.bad_approval.value == 0.0


def test_decision_rates_need_one_outcome_per_label() -> None:
    with pytest.raises(ValueError, match="same length"):
        decision_rates([APPROVE, REJECT], [REPAID])


# --- Bootstrap -----------------------------------------------------------------------


def _sample(size: int, seed: int) -> tuple[list[float], list[float], list[bool]]:
    """A forecast of 0.2 for everybody, a calibrated forecast between 0.5 and 0.95, and
    outcomes drawn from the calibrated one. About 72% repay, so the first is far off:
    its Brier score is near 0.47 against about 0.18."""
    generator = np.random.default_rng(seed)
    calibrated = generator.uniform(0.5, 0.95, size)
    repaid = generator.random(size) < calibrated
    return [0.2] * size, calibrated.tolist(), repaid.tolist()


def _rows(size: int, resamples: int, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).integers(0, size, size=(resamples, size))


def test_bootstrap_is_seeded() -> None:
    baseline, candidate, repaid = _sample(300, seed=21)

    first = paired_bootstrap_difference(
        brier_score, baseline, candidate, repaid, _rows(300, 200, seed=5)
    )
    again = paired_bootstrap_difference(
        brier_score, baseline, candidate, repaid, _rows(300, 200, seed=5)
    )
    other = paired_bootstrap_difference(
        brier_score, baseline, candidate, repaid, _rows(300, 200, seed=6)
    )

    assert first == again
    assert (first.ci_lo, first.ci_hi) != (other.ci_lo, other.ci_hi)
    assert first.resamples == 200
    # The point is the difference on the data as it is, candidate minus baseline.
    assert first.point == pytest.approx(
        brier_score(candidate, repaid) - brier_score(baseline, repaid)
    )
    assert first.ci_lo <= first.point <= first.ci_hi
    # The calibrated forecast is better by about 0.29, far more than resampling 300
    # applicants can move it (tolerance 0.10): the whole interval is negative.
    assert first.point == pytest.approx(-0.29, abs=0.10)
    assert first.ci_hi < 0
    assert first.excludes_zero


def test_bootstrap_of_the_data_itself_has_no_spread() -> None:
    probabilities, repaid = [0.9, 0.6, 0.4, 0.2], [True, False, True, False]
    # Every "resample" is the data in its own order.
    unchanged = np.tile(np.arange(4), (25, 1))

    estimate = bootstrap_metric(brier_score, probabilities, repaid, unchanged)

    assert (estimate.point, estimate.mean) == pytest.approx((0.1925, 0.1925))
    assert (estimate.ci_lo, estimate.ci_hi) == pytest.approx((0.1925, 0.1925))
    assert estimate.resamples == 25


def test_bootstrap_draws_the_rows_it_is_told_to() -> None:
    probabilities, repaid = [0.9, 0.6, 0.4, 0.2], [True, False, True, False]
    # Two resamples: the first row four times (error 0.01), the second four times (0.36).
    rows = [[0, 0, 0, 0], [1, 1, 1, 1]]

    estimate = bootstrap_metric(brier_score, probabilities, repaid, rows)

    assert estimate.mean == pytest.approx((0.01 + 0.36) / 2)
    assert estimate.ci_lo == pytest.approx(0.01 + 0.025 * 0.35)
    assert estimate.ci_hi == pytest.approx(0.36 - 0.025 * 0.35)


def test_paired_difference_of_identical_forecasts_is_zero_and_does_not_exclude_it() -> None:
    _, forecast, repaid = _sample(100, seed=22)

    estimate = paired_bootstrap_difference(
        expected_calibration_error, forecast, forecast, repaid, _rows(100, 50, seed=1)
    )

    assert (estimate.point, estimate.ci_lo, estimate.ci_hi) == (0.0, 0.0, 0.0)
    assert not estimate.excludes_zero


def test_paired_difference_is_candidate_minus_baseline() -> None:
    repaid = [True, False, True, False, True, True]
    coin_flip = [0.5] * 6
    perfect = [1.0 if outcome else 0.0 for outcome in repaid]

    # The coin flip has Brier 0.25 on any resample and the perfect forecast 0.
    better = paired_bootstrap_difference(
        brier_score, coin_flip, perfect, repaid, _rows(6, 40, seed=2)
    )
    worse = paired_bootstrap_difference(
        brier_score, perfect, coin_flip, repaid, _rows(6, 40, seed=2)
    )

    assert (better.point, better.ci_lo, better.ci_hi) == pytest.approx((-0.25, -0.25, -0.25))
    assert (worse.point, worse.ci_lo, worse.ci_hi) == pytest.approx((0.25, 0.25, 0.25))
    assert better.excludes_zero and worse.excludes_zero


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([[0, 1, 2]], "4 row numbers per resample"),
        ([0, 1, 2, 3], "4 row numbers per resample"),
        ([[0, 1, 2, 4]], "does not exist"),
        ([[0, 1, 2, -1]], "does not exist"),
    ],
)
def test_bootstrap_rejects_rows_that_do_not_fit_the_data(rows: list, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        bootstrap_metric(brier_score, [0.9, 0.6, 0.4, 0.2], [True, False, True, False], rows)
