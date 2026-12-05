"""Constructed misses, decided under the hand-written risk model of `conftest.risk_model`:

    logit = 2.0 - (emi_ratio - 0.30) / 0.10 + (score - 700) / 50
                + 0.2 * (tenure - 36) / 30 - 0.1 * (loan_to_income - 4) / 2

Every applicant asks for 200,000 over 36 months at 14%, an EMI of 6,835.5.

"Meera" (`conftest.meera_case`) truly earns 40,000 a month, pays 8,000 in existing EMIs,
has a bureau score of 680 and 36 months of tenure: emi_ratio 0.37089, loan_to_income 5,
logit 0.8411, P(repay) 0.6987.
"""

import pytest

from app.learning.attribution import attribute_miss, is_confident_miss
from app.models.artifacts import CalibrationArtifact
from app.models.claim import Attribute, Claim, SourceType
from app.models.learning import Attribution, AttributionClass, Outcome
from app.models.params import Params
from app.services.decisions import decide
from tests.conftest import meera_case, rohan_case

SELF, SLIP, ITR = SourceType.SELF_DECLARED, SourceType.SALARY_SLIP, SourceType.ITR
EMPLOYER, BUREAU = SourceType.EMPLOYER_VERIFICATION, SourceType.BUREAU_API
INCOME, TENURE = Attribute.MONTHLY_INCOME, Attribute.TENURE_MONTHS
SCORE, EMI = Attribute.BUREAU_SCORE, Attribute.EXISTING_EMI
DEFAULTED, REPAID = Outcome.DEFAULTED, Outcome.REPAID

MEERA_TRUTH = {INCOME: 40_000.0, TENURE: 36.0, SCORE: 680.0, EMI: 8_000.0}
P_MEERA = 0.6987


def _claim_id(claims: tuple[Claim, ...], source: SourceType, attribute: Attribute) -> str:
    return next(
        claim.id for claim in claims if claim.source_type is source and claim.attribute is attribute
    )


def _delta(attribution: Attribution, attribute: Attribute) -> float:
    return next(item.delta_p for item in attribution.deltas if item.attribute is attribute)


# --- What counts as a miss -------------------------------------------------------


@pytest.mark.parametrize(
    ("p_cal", "outcome", "expected"),
    [
        (0.70, DEFAULTED, True),
        (0.69, DEFAULTED, False),
        (0.95, DEFAULTED, True),
        (0.30, REPAID, True),
        (0.31, REPAID, False),
        (0.05, REPAID, True),
        # Right with confidence is not a miss.
        (0.95, REPAID, False),
        (0.05, DEFAULTED, False),
        # No probability, no prediction.
        (None, DEFAULTED, False),
        (None, REPAID, False),
    ],
)
def test_miss_definition_boundaries(p_cal: float | None, outcome: Outcome, expected: bool) -> None:
    assert is_confident_miss(p_cal, outcome) is expected


# --- Irreducible -----------------------------------------------------------------


def test_attribution_irreducible(params_v0: Params) -> None:
    # Rohan with his tenure confirmed: every resolved value is the truth, and he defaulted.
    application, claims = rohan_case(employer_tenure=36)
    trace = decide(application, claims, params_v0)
    truth = {INCOME: 80_500.0, TENURE: 36.0, SCORE: 760.0, EMI: 5_100.0}

    attribution = attribute_miss(trace, truth, DEFAULTED, params_v0)

    assert attribution.attribution_class is AttributionClass.IRREDUCIBLE_RISK
    # logit = 2.0 + 1.5173 + 1.2 + 0.0758 = 4.7931
    assert attribution.p_used == pytest.approx(0.99178, abs=1e-4)
    assert attribution.p_oracle == pytest.approx(attribution.p_used)
    assert (attribution.culprit_attribute, attribution.culprit_claim_id) == (None, None)
    assert attribution.claim_ids == ()
    # The table still shows that no single correction would have changed anything.
    assert [item.attribute for item in attribution.deltas] == [INCOME, TENURE, SCORE, EMI]
    assert [item.delta_p for item in attribution.deltas] == pytest.approx([0, 0, 0, 0])
    assert (attribution.trace_id, attribution.params_version) == (trace.trace_id, "v0")


@pytest.mark.parametrize(
    ("true_score", "p_oracle"),
    [
        # A score 30 points lower moves the logit to 4.1931: an improvement of 0.007.
        (730.0, 0.98513),
        # A score 40 points higher makes a default look even less likely: logit 5.5931.
        (800.0, 0.99629),
    ],
)
def test_a_wrong_value_that_would_not_have_helped_is_irreducible(
    params_v0: Params, true_score: float, p_oracle: float
) -> None:
    application, claims = rohan_case(employer_tenure=36)
    trace = decide(application, claims, params_v0)
    truth = {INCOME: 80_500.0, TENURE: 36.0, SCORE: true_score, EMI: 5_100.0}

    attribution = attribute_miss(trace, truth, DEFAULTED, params_v0)

    assert attribution.p_oracle == pytest.approx(p_oracle, abs=1e-4)
    assert attribution.attribution_class is AttributionClass.IRREDUCIBLE_RISK
    assert attribution.culprit_attribute is None


# --- Evidence failures -------------------------------------------------------------


def test_attribution_missing_verification(params_v0: Params) -> None:
    # She wrote 60 months on the form, nobody asked her employer, and it was 2.
    application, claims = meera_case(income={SELF: 40_000, SLIP: 40_000}, tenure={SELF: 60})
    trace = decide(application, claims, params_v0)
    truth = MEERA_TRUTH | {TENURE: 2.0}

    attribution = attribute_miss(trace, truth, DEFAULTED, params_v0)

    # Used: logit 0.8411 + 0.2 * 24 / 30 = 1.0011. Truth: 0.8411 - 0.2 * 34 / 30 = 0.6144.
    assert attribution.p_used == pytest.approx(0.7313, abs=1e-3)
    assert attribution.p_oracle == pytest.approx(0.6489, abs=1e-3)
    assert attribution.attribution_class is AttributionClass.MISSING_VERIFICATION
    assert attribution.culprit_attribute is TENURE
    assert attribution.culprit_source_type is SELF
    assert attribution.culprit_claim_id == _claim_id(claims, SELF, TENURE)
    assert attribution.claim_ids == (_claim_id(claims, SELF, TENURE),)
    assert _delta(attribution, TENURE) == pytest.approx(-0.0824, abs=1e-3)
    assert _delta(attribution, INCOME) == pytest.approx(0)


def test_attribution_conflict_misresolved(params_v0: Params) -> None:
    # A forged slip (80,000) backs the form; the tax return says 40,000 and is right.
    # Under the priors the slip (0.90) beats the return (0.85).
    application, claims = meera_case(
        income={SELF: 80_000, SLIP: 80_000, ITR: 40_000}, tenure={SELF: 36, EMPLOYER: 36}
    )
    trace = decide(application, claims, params_v0)

    attribution = attribute_miss(trace, MEERA_TRUTH, DEFAULTED, params_v0)

    # At 80,000: emi_ratio 0.18544, loan_to_income 2.5, logit 2.8206.
    assert attribution.p_used == pytest.approx(0.9438, abs=1e-3)
    assert attribution.p_oracle == pytest.approx(P_MEERA, abs=1e-3)
    assert attribution.attribution_class is AttributionClass.CONFLICT_MISRESOLVED
    assert attribution.culprit_attribute is INCOME
    assert attribution.culprit_source_type is SLIP
    assert attribution.culprit_claim_id == _claim_id(claims, SLIP, INCOME)
    # Every claim about income, the one that was right included.
    assert attribution.claim_ids == tuple(
        _claim_id(claims, source, INCOME) for source in (SELF, SLIP, ITR)
    )
    assert _delta(attribution, INCOME) == pytest.approx(P_MEERA - 0.9438, abs=1e-3)


def test_attribution_unreliable_source(params_v0: Params) -> None:
    # The same forged slip, but no tax return: nothing in the file was near the truth.
    application, claims = meera_case(
        income={SELF: 80_000, SLIP: 80_000}, tenure={SELF: 36, EMPLOYER: 36}
    )
    trace = decide(application, claims, params_v0)

    attribution = attribute_miss(trace, MEERA_TRUTH, DEFAULTED, params_v0)

    assert attribution.attribution_class is AttributionClass.UNRELIABLE_SOURCE_USED
    assert attribution.culprit_attribute is INCOME
    assert attribution.culprit_source_type is SLIP
    assert attribution.culprit_claim_id == _claim_id(claims, SLIP, INCOME)


def test_attribution_stale_source(params_v0: Params) -> None:
    # Rohan's bureau report said 760. His score had fallen to 640.
    application, claims = rohan_case(employer_tenure=36)
    trace = decide(application, claims, params_v0)
    truth = {INCOME: 80_500.0, TENURE: 36.0, SCORE: 640.0, EMI: 5_100.0}

    attribution = attribute_miss(trace, truth, DEFAULTED, params_v0)

    # Truth: logit 4.7931 - 2.4 = 2.3931.
    assert attribution.p_oracle == pytest.approx(0.9163, abs=1e-3)
    assert attribution.attribution_class is AttributionClass.STALE_OR_NOISY_SOURCE
    assert attribution.culprit_attribute is SCORE
    assert attribution.culprit_source_type is BUREAU
    assert attribution.claim_ids == (_claim_id(claims, BUREAU, SCORE),)


def test_a_repayment_that_was_called_unlikely_is_attributed_too(params_v0: Params) -> None:
    # The bureau reported 560 for an applicant whose score was 700, and she repaid.
    application, claims = meera_case(
        income={SELF: 40_000, SLIP: 40_000}, tenure={SELF: 36, EMPLOYER: 36}, score=560
    )
    trace = decide(application, claims, params_v0)
    truth = MEERA_TRUTH | {SCORE: 700.0}

    attribution = attribute_miss(trace, truth, REPAID, params_v0)

    # Used: logit 2 - 0.7089 - 2.8 - 0.05 = -1.5589. Truth: 2 - 0.7089 - 0.05 = 1.2411.
    assert attribution.p_used == pytest.approx(0.1738, abs=1e-3)
    assert attribution.p_oracle == pytest.approx(0.7757, abs=1e-3)
    assert attribution.attribution_class is AttributionClass.STALE_OR_NOISY_SOURCE
    assert attribution.culprit_attribute is SCORE
    # Here the truth raises the probability: the evidence made her look worse than she was.
    assert _delta(attribution, SCORE) == pytest.approx(0.6019, abs=1e-3)


def test_the_culprit_is_the_attribute_whose_correction_helps_most(params_v0: Params) -> None:
    # Two wrong values: income (forged slip, 80,000 for 40,000) and tenure (60 for 2).
    application, claims = meera_case(
        income={SELF: 80_000, SLIP: 80_000, ITR: 40_000}, tenure={SELF: 60}
    )
    trace = decide(application, claims, params_v0)
    truth = MEERA_TRUTH | {TENURE: 2.0}

    attribution = attribute_miss(trace, truth, DEFAULTED, params_v0)

    # Used: logit 2.8206 + 0.16 = 2.9806. Income alone corrected: 1.0011. Tenure alone
    # corrected: 2.5939. Both: 0.6144.
    assert attribution.p_used == pytest.approx(0.9517, abs=1e-3)
    assert _delta(attribution, INCOME) == pytest.approx(0.7313 - 0.9517, abs=1e-3)
    assert _delta(attribution, TENURE) == pytest.approx(0.9305 - 0.9517, abs=1e-3)
    assert attribution.p_oracle == pytest.approx(0.6489, abs=1e-3)
    assert attribution.culprit_attribute is INCOME
    assert attribution.attribution_class is AttributionClass.CONFLICT_MISRESOLVED


def test_attribution_uses_the_calibration_the_decision_used(params_v0: Params) -> None:
    # A version whose calibration takes 0.1 off between 0.5 and 0.9 and is flat outside.
    calibration = CalibrationArtifact(
        method="isotonic",
        knots_x=(0.5, 0.9),
        knots_y=(0.4, 0.8),
        bin_total=(100,),
        bin_repaid=(80,),
        bin_ci_lo=(0.0,),
        bin_ci_hi=(1.0,),
        n_samples=100,
        n_repaid=80,
    )
    v1 = params_v0.model_copy(
        update={"version": "v1", "parent_version": "v0", "calibration": calibration}
    )
    application, claims = meera_case(
        income={SELF: 80_000, SLIP: 80_000}, tenure={SELF: 36, EMPLOYER: 36}
    )
    trace = decide(application, claims, v1)

    attribution = attribute_miss(trace, MEERA_TRUTH, DEFAULTED, v1)

    # Raw 0.9438 is above the last knot: 0.8. Raw 0.6987 becomes 0.5987.
    assert attribution.p_used == pytest.approx(0.8)
    assert attribution.p_oracle == pytest.approx(P_MEERA - 0.1, abs=1e-3)
    assert attribution.params_version == "v1"
    assert attribution.attribution_class is AttributionClass.UNRELIABLE_SOURCE_USED


# --- Inputs that cannot be attributed ---------------------------------------------------


def test_attribution_needs_the_version_the_decision_was_made_under(params_v0: Params) -> None:
    application, claims = rohan_case(employer_tenure=36)
    trace = decide(application, claims, params_v0)
    v1 = params_v0.model_copy(update={"version": "v1", "parent_version": "v0"})

    with pytest.raises(ValueError, match="decided under params v0, not v1"):
        attribute_miss(trace, MEERA_TRUTH, DEFAULTED, v1)


def test_attribution_needs_the_true_value_of_every_attribute(params_v0: Params) -> None:
    application, claims = rohan_case(employer_tenure=36)
    trace = decide(application, claims, params_v0)
    partial = {INCOME: 80_500.0, TENURE: 36.0, SCORE: 760.0}

    with pytest.raises(ValueError, match="no true value for: \\['existing_emi'\\]"):
        attribute_miss(trace, partial, DEFAULTED, params_v0)


def test_a_decision_without_a_probability_cannot_be_attributed(params_v0: Params) -> None:
    application, _ = rohan_case()
    trace = decide(application, (), params_v0)

    with pytest.raises(ValueError, match="no probability to attribute"):
        attribute_miss(trace, MEERA_TRUTH, DEFAULTED, params_v0)
