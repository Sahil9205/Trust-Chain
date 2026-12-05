import pytest

from app.learning.reliability import (
    AuditCount,
    AuditedApplicant,
    claim_is_correct,
    count_audit_results,
    update_reliabilities,
)
from app.models.claim import Attribute, SourceType
from app.models.params import Params
from tests.conftest import make_claim, rohan_case

SELF, SLIP, ITR = SourceType.SELF_DECLARED, SourceType.SALARY_SLIP, SourceType.ITR
EMPLOYER, BUREAU = SourceType.EMPLOYER_VERIFICATION, SourceType.BUREAU_API
INCOME, TENURE = Attribute.MONTHLY_INCOME, Attribute.TENURE_MONTHS
SCORE, EMI = Attribute.BUREAU_SCORE, Attribute.EXISTING_EMI


def _audited() -> list[AuditedApplicant]:
    """Two audited applicants.

    The first is Rohan: everything he and his sources said is true except the 36 months
    of tenure on his form (the employer says 8, and 8 it is).

    The second has the same form and slip, but really earns 60,000 and pays 9,000 a month
    in EMIs, so the income on form and slip (80,000 and 80,500) and both EMI claims
    (5,000 and 5,100) are wrong. Tenure (36) and bureau score (600) are right.
    """
    _, first = rohan_case("T-0001")
    _, second = rohan_case("T-0002", employer_tenure=36, bureau_score=600)
    return [
        AuditedApplicant(first, {INCOME: 80_000, TENURE: 8, SCORE: 760, EMI: 5_100}),
        AuditedApplicant(second, {INCOME: 60_000, TENURE: 36, SCORE: 600, EMI: 9_000}),
    ]


def test_reliability_update_counts(params_v0: Params) -> None:
    tolerances = params_v0.policy_pack.tolerances

    updated = update_reliabilities(params_v0.reliabilities, _audited(), tolerances)

    alpha = {(item.source_type, item.attribute): item.alpha for item in updated}
    beta = {(item.source_type, item.attribute): item.beta for item in updated}
    # Priors are worth ten observations: 0.60 -> (6, 4), 0.90 -> (9, 1), 0.85 -> (8.5, 1.5).
    assert alpha == pytest.approx(
        {
            (SELF, INCOME): 7,  # right for Rohan, wrong for the second
            (SELF, TENURE): 7,  # wrong for Rohan, right for the second
            (SELF, EMI): 7,
            (SELF, Attribute.EMPLOYMENT_TYPE): 6,  # no text audit: prior unchanged
            (SLIP, INCOME): 10,
            (ITR, INCOME): 8.5,  # no ITR was audited: unchanged
            (EMPLOYER, TENURE): 10.5,  # right both times
            (EMPLOYER, Attribute.EMPLOYMENT_TYPE): 8.5,  # prior unchanged
            (BUREAU, SCORE): 11,
            (BUREAU, EMI): 10,
        }
    )
    assert beta == pytest.approx(
        {
            (SELF, INCOME): 5,
            (SELF, TENURE): 5,
            (SELF, EMI): 5,
            (SELF, Attribute.EMPLOYMENT_TYPE): 4,
            (SLIP, INCOME): 2,
            (ITR, INCOME): 1.5,
            (EMPLOYER, TENURE): 1.5,
            (EMPLOYER, Attribute.EMPLOYMENT_TYPE): 1.5,
            (BUREAU, SCORE): 1,
            (BUREAU, EMI): 2,
        }
    )
    # In the order they were given, and the input is left as it was.
    assert [(item.source_type, item.attribute) for item in updated] == [
        (item.source_type, item.attribute) for item in params_v0.reliabilities
    ]
    assert params_v0.reliability_for(SELF, INCOME).alpha == pytest.approx(6)


def test_a_claim_that_lost_its_conflict_is_counted_too(params_v0: Params) -> None:
    # Rohan's form tenure (36) lost to the employer (8) when he was decided. It still
    # counts against the form, and a losing claim that was right would count for it.
    counts = count_audit_results(_audited()[:1], params_v0.policy_pack.tolerances)

    assert counts[(SELF, TENURE)] == AuditCount(correct=0, wrong=1)
    assert counts[(EMPLOYER, TENURE)] == AuditCount(correct=1, wrong=0)


def test_reliability_ignores_unaudited(params_v0: Params) -> None:
    tolerances = params_v0.policy_pack.tolerances

    assert update_reliabilities(params_v0.reliabilities, [], tolerances) == params_v0.reliabilities
    # An audit that did not establish an attribute says nothing about claims on it.
    _, claims = rohan_case()
    only_income = [AuditedApplicant(claims, {INCOME: 80_000})]
    counts = count_audit_results(only_income, tolerances)
    assert set(counts) == {(SELF, INCOME), (SLIP, INCOME)}


@pytest.mark.parametrize(
    ("attribute", "source", "claimed", "truth", "expected"),
    [
        # Tenure agrees within 6 months.
        (TENURE, SELF, 36, 30, True),
        (TENURE, SELF, 37, 30, False),
        (TENURE, SELF, 24, 30, True),
        (TENURE, SELF, 23, 30, False),
        # Bureau score agrees within 30 points.
        (SCORE, BUREAU, 730, 700, True),
        (SCORE, BUREAU, 731, 700, False),
        # Income agrees within 15% of the larger value: 15,000 / 100,000 and 16,000 / 100,000.
        (INCOME, SLIP, 85_000, 100_000, True),
        (INCOME, SLIP, 84_000, 100_000, False),
        # Overstated: 15,000 / 115,000 = 13% and 20,000 / 120,000 = 16.7%.
        (INCOME, SLIP, 115_000, 100_000, True),
        (INCOME, SLIP, 120_000, 100_000, False),
        # Existing EMI agrees within 20%: 2,000 / 10,000 and 2,100 / 10,000.
        (EMI, BUREAU, 8_000, 10_000, True),
        (EMI, BUREAU, 7_900, 10_000, False),
    ],
)
def test_a_claim_is_correct_within_the_tolerance_of_its_attribute(
    params_v0: Params,
    attribute: Attribute,
    source: SourceType,
    claimed: float,
    truth: float,
    expected: bool,
) -> None:
    claim = make_claim(source, attribute, claimed)

    result = claim_is_correct(claim, {attribute: truth}, params_v0.policy_pack.tolerances)

    assert result is expected


def test_a_claim_about_an_unverified_attribute_is_neither_right_nor_wrong(
    params_v0: Params,
) -> None:
    claim = make_claim(SELF, TENURE, 36)

    assert claim_is_correct(claim, {INCOME: 80_000}, params_v0.policy_pack.tolerances) is None


def test_audited_claim_from_a_source_without_a_reliability_is_an_error(
    params_v0: Params,
) -> None:
    # Dropping it silently would lose audit evidence about a source the engine uses.
    without_bureau_score = tuple(
        item
        for item in params_v0.reliabilities
        if (item.source_type, item.attribute) != (BUREAU, SCORE)
    )

    with pytest.raises(ValueError, match="BUREAU_API/bureau_score"):
        update_reliabilities(without_bureau_score, _audited(), params_v0.policy_pack.tolerances)
