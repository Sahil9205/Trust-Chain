import pytest

from app.engine.provenance import tag_provenance
from app.models.claim import Attribute, SourceType
from app.models.evidence import Reliability
from app.models.params import Params
from tests.conftest import AS_OF, make_claim


def _with_reliability(params: Params, replacement: Reliability) -> Params:
    """`params` with one (source, attribute) reliability replaced."""
    key = (replacement.source_type, replacement.attribute)
    others = tuple(
        item for item in params.reliabilities if (item.source_type, item.attribute) != key
    )
    return params.model_copy(update={"reliabilities": (*others, replacement)})


def test_provenance_uses_params(params_v0: Params) -> None:
    slip = make_claim(SourceType.SALARY_SLIP, Attribute.MONTHLY_INCOME, 80_500)
    form = make_claim(SourceType.SELF_DECLARED, Attribute.MONTHLY_INCOME, 80_000)

    slip_trust, form_trust = tag_provenance([slip, form], params_v0, AS_OF)

    # Pack priors: SALARY_SLIP 0.90, SELF_DECLARED 0.60.
    assert (slip_trust.claim_id, slip_trust.source_type) == (slip.id, SourceType.SALARY_SLIP)
    assert slip_trust.base_reliability == pytest.approx(0.90)
    assert slip_trust.effective_reliability == pytest.approx(0.90)
    assert form_trust.effective_reliability == pytest.approx(0.60)

    # What the learning loop does: after audits found slips wrong more often, the same
    # claim is trusted less. Beta(3, 1) has mean 0.75.
    learned = _with_reliability(
        params_v0,
        Reliability(
            source_type=SourceType.SALARY_SLIP,
            attribute=Attribute.MONTHLY_INCOME,
            alpha=3,
            beta=1,
        ),
    )
    (relearned,) = tag_provenance([slip], learned, AS_OF)
    assert relearned.effective_reliability == pytest.approx(0.75)


@pytest.mark.parametrize(
    ("age_days", "factor"),
    [
        (0, 1.0),
        (90, 1.0),  # the last day of the grace period
        (91, 0.999315),  # exp(-0.25 * 1 / 365)
        (400, 0.808699),  # exp(-0.25 * 310 / 365) = exp(-0.212329)
    ],
)
def test_recency_decay(params_v0: Params, age_days: int, factor: float) -> None:
    claim = make_claim(SourceType.BUREAU_API, Attribute.BUREAU_SCORE, 760, age_days=age_days)

    (trust,) = tag_provenance([claim], params_v0, AS_OF)

    assert trust.age_days == pytest.approx(age_days)
    assert trust.recency_factor == pytest.approx(factor, abs=1e-5)
    assert trust.base_reliability == pytest.approx(0.90)
    assert trust.effective_reliability == pytest.approx(0.90 * factor, abs=1e-5)


def test_recency_decay_applies_only_to_the_sources_the_pack_lists(params_v0: Params) -> None:
    # A 400-day-old salary slip is not decayed: the pack lists only BUREAU_API.
    claim = make_claim(SourceType.SALARY_SLIP, Attribute.MONTHLY_INCOME, 80_500, age_days=400)

    (trust,) = tag_provenance([claim], params_v0, AS_OF)

    assert trust.age_days == pytest.approx(400)
    assert trust.recency_factor == 1.0
    assert trust.effective_reliability == pytest.approx(0.90)


def test_credible_interval_brackets_the_reliability_and_decays_with_it(params_v0: Params) -> None:
    fresh = make_claim(SourceType.BUREAU_API, Attribute.BUREAU_SCORE, 760)
    old = make_claim(SourceType.BUREAU_API, Attribute.EXISTING_EMI, 5_100, age_days=400)

    fresh_trust, old_trust = tag_provenance([fresh, old], params_v0, AS_OF)

    low, high = fresh_trust.reliability_ci
    assert 0 < low < fresh_trust.effective_reliability < high <= 1
    # Both sources start from the same prior, so the old claim's interval is the fresh
    # one scaled by its recency factor.
    assert old_trust.reliability_ci == pytest.approx(
        (low * old_trust.recency_factor, high * old_trust.recency_factor)
    )


def test_a_claim_dated_after_the_decision_time_counts_as_fresh(params_v0: Params) -> None:
    # A negative age would make the decay factor exceed 1 and inflate the reliability.
    claim = make_claim(SourceType.BUREAU_API, Attribute.BUREAU_SCORE, 760, age_days=-30)

    (trust,) = tag_provenance([claim], params_v0, AS_OF)

    assert trust.age_days == 0
    assert trust.recency_factor == 1.0


def test_claim_from_a_source_with_no_reliability_is_an_error(params_v0: Params) -> None:
    # A salary slip does not state a bureau score, so params hold no trust level for it.
    claim = make_claim(SourceType.SALARY_SLIP, Attribute.BUREAU_SCORE, 800)

    with pytest.raises(ValueError, match="holds no reliability"):
        tag_provenance([claim], params_v0, AS_OF)
