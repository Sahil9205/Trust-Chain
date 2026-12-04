import pytest

from app.domain.loan import LoanDomainPack
from app.engine.conflicts import detect_conflicts
from app.engine.graph import build_claim_graph
from app.models.claim import Attribute, Claim, SourceType
from app.models.policy import ToleranceKind
from app.models.trace import ConflictRecord, Detector
from tests.conftest import make_claim

SELF = SourceType.SELF_DECLARED
SLIP = SourceType.SALARY_SLIP
ITR = SourceType.ITR
EMPLOYER = SourceType.EMPLOYER_VERIFICATION
BUREAU = SourceType.BUREAU_API


def _detect(claims: list[Claim], domain: LoanDomainPack) -> tuple[ConflictRecord, ...]:
    return detect_conflicts(claims, build_claim_graph(claims, domain), domain)


def test_agreeing_claims_are_not_a_conflict(loan_domain: LoanDomainPack) -> None:
    claims = [
        make_claim(SELF, Attribute.MONTHLY_INCOME, 80_000),
        make_claim(SLIP, Attribute.MONTHLY_INCOME, 80_500),
        make_claim(BUREAU, Attribute.BUREAU_SCORE, 760),
    ]

    assert _detect(claims, loan_domain) == ()


def test_contradiction_is_recorded_with_its_size_and_tolerance(
    loan_domain: LoanDomainPack,
) -> None:
    form = make_claim(SELF, Attribute.TENURE_MONTHS, 36)
    employer = make_claim(EMPLOYER, Attribute.TENURE_MONTHS, 8)

    (conflict,) = _detect([form, employer], loan_domain)

    assert conflict.attribute is Attribute.TENURE_MONTHS
    assert conflict.claim_ids == (form.id, employer.id)
    assert conflict.detector is Detector.NUMERIC
    # |36 - 8| = 28 months against an absolute tolerance of 6.
    assert (conflict.difference, conflict.difference_kind, conflict.tolerance) == (
        28,
        ToleranceKind.ABSOLUTE,
        6,
    )
    # Who wins is the resolution stage's business.
    assert (conflict.resolved_to, conflict.margin, conflict.ambiguous) == (None, None, False)


def test_one_record_per_attribute_with_the_largest_difference(
    loan_domain: LoanDomainPack,
) -> None:
    slip = make_claim(SLIP, Attribute.MONTHLY_INCOME, 80_000)
    itr = make_claim(ITR, Attribute.MONTHLY_INCOME, 81_000)
    form = make_claim(SELF, Attribute.MONTHLY_INCOME, 120_000)

    (conflict,) = _detect([slip, itr, form], loan_domain)

    assert conflict.claim_ids == (slip.id, itr.id, form.id)
    # slip vs form: 40,000 / 120,000 = 0.3333; itr vs form: 39,000 / 120,000 = 0.325.
    assert conflict.difference == pytest.approx(1 / 3)
    assert (conflict.difference_kind, conflict.tolerance) == (ToleranceKind.RELATIVE, 0.15)


def test_claim_that_agrees_with_everyone_is_not_part_of_the_conflict(
    loan_domain: LoanDomainPack,
) -> None:
    # form vs slip: 20,000 / 100,000 = 0.20, a contradiction. The ITR sits between them
    # and agrees with both (0.10 and 0.111), so it takes no side.
    form = make_claim(SELF, Attribute.MONTHLY_INCOME, 100_000)
    slip = make_claim(SLIP, Attribute.MONTHLY_INCOME, 80_000)
    itr = make_claim(ITR, Attribute.MONTHLY_INCOME, 90_000)

    (conflict,) = _detect([form, slip, itr], loan_domain)

    assert conflict.claim_ids == (form.id, slip.id)
    assert conflict.difference == pytest.approx(0.20)


def test_records_follow_attribute_order_not_claim_order(loan_domain: LoanDomainPack) -> None:
    claims = [
        make_claim(SELF, Attribute.EXISTING_EMI, 0),
        make_claim(BUREAU, Attribute.EXISTING_EMI, 5_000),
        make_claim(SELF, Attribute.MONTHLY_INCOME, 120_000),
        make_claim(SLIP, Attribute.MONTHLY_INCOME, 80_000),
    ]

    conflicts = _detect(claims, loan_domain)

    assert [conflict.attribute for conflict in conflicts] == [
        Attribute.MONTHLY_INCOME,
        Attribute.EXISTING_EMI,
    ]
    # One of the two EMI claims is zero: the relative difference is 1, with no division error.
    assert conflicts[1].difference == 1.0
