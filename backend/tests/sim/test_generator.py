import numpy as np
import pytest

from app.domain.loan import compute_emi
from app.models.claim import Attribute
from app.sim.generator import (
    NOISE_SD,
    ApplicantTruth,
    SimConfig,
    default_logit,
    default_probability,
    sample_truth_batch,
    solve_b0,
)

SAMPLE_SIZE = 5_000


def test_default_logit_matches_the_specification() -> None:
    # EMI ratio 0.40 is 0.10 over the knee: 5.0 * 0.10 = 0.5. Score 640 is 60 under 700:
    # 0.015 * 60 = 0.9. Tenure 6 is under 12 months: 0.8. With b0 = -2: -2 + 2.2 = 0.2.
    assert default_logit(0.40, 640, 6, b0=-2.0) == pytest.approx(0.2)
    # Noise is added as is.
    assert default_logit(0.40, 640, 6, b0=-2.0, noise=0.3) == pytest.approx(0.5)


def test_default_logit_thresholds() -> None:
    # An EMI ratio at or below 0.30 adds nothing, and 12 months is not "short tenure".
    assert default_logit(0.30, 700, 12, b0=-2.0) == pytest.approx(-2.0)
    assert default_logit(0.10, 700, 12, b0=-2.0) == pytest.approx(-2.0)
    assert default_logit(0.30, 700, 11, b0=-2.0) == pytest.approx(-1.2)
    # A score above 700 lowers the risk: 0.015 * (700 - 800) = -1.5.
    assert default_logit(0.30, 800, 12, b0=-2.0) == pytest.approx(-3.5)


@pytest.mark.parametrize("target", [0.15, 0.10])
def test_b0_solver_hits_target(target: float) -> None:
    config = SimConfig(target_default_rate=target)
    b0 = solve_b0(config)

    # Checked on a sample the solver has not seen (different seed, different size).
    rng = np.random.default_rng(99)
    batch = sample_truth_batch(rng, 50_000, config)
    rate = default_probability(batch, b0, rng.normal(0, NOISE_SD, 50_000)).mean()

    assert rate == pytest.approx(target, abs=0.01)


def test_b0_rises_with_the_target_default_rate() -> None:
    assert solve_b0(SimConfig(target_default_rate=0.10)) < solve_b0(
        SimConfig(target_default_rate=0.20)
    )


def test_truth_batch_is_reproducible() -> None:
    config = SimConfig()
    first = sample_truth_batch(np.random.default_rng(3), 200, config)
    second = sample_truth_batch(np.random.default_rng(3), 200, config)
    other = sample_truth_batch(np.random.default_rng(4), 200, config)

    assert np.array_equal(first.monthly_income, second.monthly_income)
    assert np.array_equal(first.requested_amount, second.requested_amount)
    assert not np.array_equal(first.monthly_income, other.monthly_income)


def test_truth_batch_values_are_valid_applications() -> None:
    config = SimConfig()
    batch = sample_truth_batch(np.random.default_rng(11), SAMPLE_SIZE, config)

    assert batch.monthly_income.min() >= config.income_min
    assert batch.monthly_income.max() <= config.income_max
    assert batch.bureau_score.min() >= 300
    assert batch.bureau_score.max() <= 900
    assert batch.tenure_months.min() >= 0
    assert batch.existing_emi.min() >= 0
    # Whatever the Application model accepts: positive amounts in whole thousands, known tenors.
    assert batch.requested_amount.min() >= 1_000
    assert np.all(batch.requested_amount % 1_000 == 0)
    assert set(np.unique(batch.tenor_months)) <= set(config.tenors)


def test_truth_batch_follows_the_configured_distributions() -> None:
    config = SimConfig()
    batch = sample_truth_batch(np.random.default_rng(11), SAMPLE_SIZE, config)

    # Lognormal median 55,000: the sample median of 5,000 draws has a standard error
    # of about 0.9%, so 5% is a safe tolerance.
    assert np.median(batch.monthly_income) == pytest.approx(55_000, rel=0.05)
    # Bureau score Normal(700, 60): standard error of the mean is 60 / sqrt(5000) = 0.85.
    assert batch.bureau_score.mean() == pytest.approx(700, abs=5)
    # 35% have no existing EMI: standard error 0.007.
    assert (batch.existing_emi == 0).mean() == pytest.approx(0.35, abs=0.03)
    # Existing EMI is a share of income below 1 (Beta), so it never exceeds income.
    assert np.all(batch.existing_emi <= batch.monthly_income)


def test_truth_gives_a_value_for_every_attribute_a_claim_can_be_about() -> None:
    truth = ApplicantTruth(
        monthly_income=52_000.0, tenure_months=18, bureau_score=710, existing_emi=4_500.0
    )

    # An audit compares each claim with the truth for its attribute. An attribute missing
    # here would make that lookup fail; two values swapped would mark honest sources wrong.
    assert truth.values() == {
        Attribute.MONTHLY_INCOME: 52_000.0,
        Attribute.TENURE_MONTHS: 18.0,
        Attribute.BUREAU_SCORE: 710.0,
        Attribute.EXISTING_EMI: 4_500.0,
    }
    from app.models.claim import NUMERIC_ATTRIBUTES

    assert set(truth.values()) == set(NUMERIC_ATTRIBUTES)


def test_new_emi_uses_the_domain_formula() -> None:
    # The simulator and the engine must agree on the instalment, or truth and decisions
    # would be computed from different EMI ratios.
    config = SimConfig()
    batch = sample_truth_batch(np.random.default_rng(5), 50, config)

    for i in range(50):
        expected = compute_emi(
            float(batch.requested_amount[i]), config.annual_rate, int(batch.tenor_months[i])
        )
        assert batch.new_emi[i] == pytest.approx(expected)
        assert batch.total_emi_ratio[i] == pytest.approx(
            (batch.existing_emi[i] + expected) / batch.monthly_income[i]
        )
