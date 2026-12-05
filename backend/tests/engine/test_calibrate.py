import numpy as np
import pytest
from sklearn.isotonic import IsotonicRegression

from app.engine.calibrate import MIN_OUTCOMES, calibrate, fit_calibration
from app.models.artifacts import CalibrationArtifact


@pytest.mark.parametrize("p_raw", [0.0, 0.73, 1.0])
def test_identity_calibration_v0(p_raw: float) -> None:
    result = calibrate(p_raw, CalibrationArtifact())

    assert result.p_cal == p_raw
    # No outcome has been seen yet: the honest interval is the whole range, backed by
    # zero observations.
    assert (result.ci_lo, result.ci_hi, result.bin_n) == (0.0, 1.0, 0)


def test_a_probability_that_could_not_be_computed_stays_unknown() -> None:
    result = calibrate(None, CalibrationArtifact())

    assert (result.p_cal, result.ci_lo, result.ci_hi, result.bin_n) == (None, None, None, 0)
    assert calibrate(None, _three_groups()).p_cal is None


def _three_groups() -> CalibrationArtifact:
    """Fitted on 60 outcomes: 20 applicants scored 0.2 of whom none repaid, 20 scored 0.5
    of whom 10 repaid, and 20 scored 0.8 who all repaid."""
    p_raw = [0.2] * 20 + [0.5] * 20 + [0.8] * 20
    repaid = [False] * 20 + [True, False] * 10 + [True] * 20
    return fit_calibration(p_raw, repaid)


def test_fitted_curve_is_the_clipped_isotonic_regression() -> None:
    model = _three_groups()

    # The observed shares 0, 0.5 and 1 are already increasing, so the curve passes
    # through them, except that 0 and 1 are clipped: no outcome is ever called certain.
    assert model.method == "isotonic"
    assert model.knots_x == pytest.approx((0.2, 0.5, 0.8))
    assert model.knots_y == pytest.approx((0.01, 0.5, 0.99))
    assert (model.n_samples, model.n_repaid) == (60, 30)

    assert calibrate(0.2, model).p_cal == pytest.approx(0.01)
    assert calibrate(0.5, model).p_cal == pytest.approx(0.5)
    # Halfway between two knots: 0.5 + (0.99 - 0.5) / 2.
    assert calibrate(0.65, model).p_cal == pytest.approx(0.745)
    # Flat outside the range it was fitted on.
    assert calibrate(0.05, model).p_cal == pytest.approx(0.01)
    assert calibrate(0.97, model).p_cal == pytest.approx(0.99)


def test_interval_is_the_beta_posterior_of_the_bin() -> None:
    model = _three_groups()

    # Sixty values in ten groups of six: the groups end at 0.2, 0.2, 0.2, 0.5, 0.5, 0.5,
    # 0.8, ... so the distinct edges below the maximum are 0.2 and 0.5.
    assert model.bin_edges == pytest.approx((0.2, 0.5))
    assert model.bin_total == (20, 20, 20)
    assert model.bin_repaid == (0, 10, 20)

    # 0 of 20 repaid: Beta(1, 21), whose quantile q is 1 - (1 - q)^(1/21).
    low = calibrate(0.2, model)
    assert low.bin_n == 20
    assert low.ci_lo == pytest.approx(1 - 0.975 ** (1 / 21))
    assert low.ci_hi == pytest.approx(1 - 0.025 ** (1 / 21))
    # 20 of 20 repaid: Beta(21, 1), whose quantile q is q^(1/21).
    high = calibrate(0.8, model)
    assert high.ci_lo == pytest.approx(0.025 ** (1 / 21))
    assert high.ci_hi == pytest.approx(0.975 ** (1 / 21))
    # 10 of 20 repaid: Beta(11, 11) is symmetric around one half.
    middle = calibrate(0.5, model)
    assert middle.ci_lo + middle.ci_hi == pytest.approx(1.0)
    assert 0.25 < middle.ci_lo < 0.35


def test_a_value_on_a_bin_edge_belongs_to_the_bin_below_it() -> None:
    model = _three_groups()

    # 0.2 was fitted in the first bin (0 of 20 repaid), anything above it is in the second.
    assert calibrate(0.2, model).ci_hi == pytest.approx(1 - 0.025 ** (1 / 21))
    assert calibrate(0.2001, model).ci_hi == pytest.approx(calibrate(0.5, model).ci_hi)
    assert calibrate(0.5, model).ci_hi < 0.75
    assert calibrate(0.5001, model).ci_hi == pytest.approx(0.975 ** (1 / 21))


def test_calibration_interval_contains_point() -> None:
    model = _three_groups()

    for step in range(101):
        result = calibrate(step / 100, model)
        assert result.ci_lo <= result.p_cal <= result.ci_hi

    # 0.35 lies in the middle bin, whose own interval starts near 0.30, while the curve
    # there says 0.01 + 0.49 / 2 = 0.255. The interval is widened to hold the point.
    between = calibrate(0.35, model)
    assert between.p_cal == pytest.approx(0.255)
    assert between.ci_lo == pytest.approx(0.255)
    assert between.ci_hi == pytest.approx(calibrate(0.5, model).ci_hi)


def test_interval_is_wider_for_a_smaller_bin() -> None:
    # 50 applicants at 0.3 (20 repaid) and 10 at 0.7 (6 repaid): one edge, at 0.3.
    p_raw = [0.3] * 50 + [0.7] * 10
    repaid = [True] * 20 + [False] * 30 + [True] * 6 + [False] * 4
    model = fit_calibration(p_raw, repaid)

    large, small = calibrate(0.3, model), calibrate(0.7, model)

    assert (large.bin_n, small.bin_n) == (50, 10)
    assert (large.p_cal, small.p_cal) == pytest.approx((0.4, 0.6))
    assert small.ci_hi - small.ci_lo > large.ci_hi - large.ci_lo


def _noisy_outcomes(size: int, seed: int) -> tuple[list[float], list[bool]]:
    """Raw probabilities that overstate repayment: the true probability is p squared."""
    generator = np.random.default_rng(seed)
    p_raw = generator.uniform(0.05, 0.95, size)
    repaid = generator.random(size) < p_raw**2
    return p_raw.tolist(), repaid.tolist()


def test_calibration_monotonic() -> None:
    p_raw, repaid = _noisy_outcomes(400, seed=11)
    model = fit_calibration(p_raw, repaid)
    grid = [step / 200 for step in range(201)]

    calibrated = [calibrate(value, model).p_cal for value in grid]

    assert all(later >= earlier for earlier, later in zip(calibrated, calibrated[1:], strict=False))
    assert all(0.01 <= value <= 0.99 for value in calibrated)
    # The stored knots reproduce scikit-learn's own prediction, so a decision can be
    # recomputed from the parameter snapshot without the fitted object.
    reference = IsotonicRegression(y_min=0.01, y_max=0.99, out_of_bounds="clip").fit(p_raw, repaid)
    assert calibrated == pytest.approx(reference.predict(grid).tolist(), abs=1e-12)


def test_calibration_json_roundtrip() -> None:
    p_raw, repaid = _noisy_outcomes(300, seed=12)
    model = fit_calibration(p_raw, repaid)

    restored = CalibrationArtifact.model_validate_json(model.model_dump_json())

    assert restored == model
    for step in range(101):
        assert calibrate(step / 100, restored) == calibrate(step / 100, model)


def test_calibration_fallback_small_n() -> None:
    p_raw, repaid = _noisy_outcomes(MIN_OUTCOMES, seed=13)
    assert {True, False} == set(repaid)

    # One outcome short of the minimum: nothing is fitted.
    too_few = fit_calibration(p_raw[:-1], repaid[:-1])
    assert too_few == CalibrationArtifact()
    result = calibrate(0.73, too_few)
    assert (result.p_cal, result.ci_lo, result.ci_hi, result.bin_n) == (0.73, 0.0, 1.0, 0)

    # Exactly the minimum is enough.
    assert fit_calibration(p_raw, repaid).method == "isotonic"


@pytest.mark.parametrize("outcome", [True, False])
def test_outcomes_of_one_kind_fit_nothing(outcome: bool) -> None:
    # A curve fitted on repayments alone would call every applicant a certain repayer.
    p_raw, _ = _noisy_outcomes(120, seed=14)

    assert fit_calibration(p_raw, [outcome] * 120) == CalibrationArtifact()


def test_fitting_rejects_input_that_is_not_probabilities_and_outcomes() -> None:
    with pytest.raises(ValueError, match="same length"):
        fit_calibration([0.2, 0.4], [True])
    with pytest.raises(ValueError, match="between 0 and 1"):
        fit_calibration([0.2, 1.2], [True, False])
