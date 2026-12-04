import pytest
from pydantic import ValidationError

from app.models.claim import Attribute, SourceType
from app.models.evidence import Reliability


def _reliability(alpha: float, beta: float) -> Reliability:
    return Reliability(
        source_type=SourceType.SALARY_SLIP,
        attribute=Attribute.MONTHLY_INCOME,
        alpha=alpha,
        beta=beta,
    )


def test_reliability_mean_and_interval() -> None:
    assert _reliability(9, 1).mean == pytest.approx(0.9)
    assert _reliability(3, 9).mean == pytest.approx(0.25)

    # Beta(1, 1) is uniform, so the 95% equal-tailed interval is (0.025, 0.975).
    assert _reliability(1, 1).credible_interval() == pytest.approx((0.025, 0.975))
    # Beta(a, 1) has CDF x^a, so its quantile function is q^(1/a).
    assert _reliability(9, 1).credible_interval() == pytest.approx(
        (0.025 ** (1 / 9), 0.975 ** (1 / 9))
    )
    # A 50% interval of the uniform is its two quartiles.
    assert _reliability(1, 1).credible_interval(0.5) == pytest.approx((0.25, 0.75))


def test_more_evidence_narrows_the_interval_without_moving_the_mean() -> None:
    few = _reliability(9, 1)
    many = _reliability(90, 10)
    few_low, few_high = few.credible_interval()
    many_low, many_high = many.credible_interval()

    assert many.mean == pytest.approx(few.mean)
    assert many_high - many_low < few_high - few_low
    assert few_low < few.mean < few_high
    assert many_low < many.mean < many_high


def test_prior_is_stated_as_a_mean_and_pseudo_counts() -> None:
    prior = Reliability.from_prior(
        SourceType.SELF_DECLARED, Attribute.TENURE_MONTHS, mean=0.6, pseudo_counts=10
    )

    assert (prior.alpha, prior.beta) == pytest.approx((6, 4))
    assert prior.mean == pytest.approx(0.6)


@pytest.mark.parametrize(("mean", "pseudo_counts"), [(0, 10), (1, 10), (1.2, 10), (0.6, 0)])
def test_prior_rejects_degenerate_beliefs(mean: float, pseudo_counts: float) -> None:
    # A mean of exactly 0 or 1 gives Beta a zero parameter: a belief no evidence can change.
    with pytest.raises(ValueError):
        Reliability.from_prior(
            SourceType.SELF_DECLARED, Attribute.TENURE_MONTHS, mean, pseudo_counts
        )


def test_reliability_validation() -> None:
    with pytest.raises(ValidationError):
        _reliability(0, 1)
    with pytest.raises(ValidationError):
        _reliability(1, -2)
    with pytest.raises(ValueError):
        _reliability(1, 1).credible_interval(1.0)
