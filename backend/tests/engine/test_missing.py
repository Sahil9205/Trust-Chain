from app.domain.loan import LoanDomainPack
from app.engine.missing import find_missing
from app.models.application import Application
from app.models.claim import Attribute, Claim, SourceType
from tests.conftest import make_claim

SELF = SourceType.SELF_DECLARED


def test_missing_items(loan_domain: LoanDomainPack) -> None:
    # Only the applicant's own word: no slip or ITR, no employer check, no bureau report.
    claims = [
        make_claim(SELF, Attribute.MONTHLY_INCOME, 80_000),
        make_claim(SELF, Attribute.TENURE_MONTHS, 36),
        make_claim(SELF, Attribute.EXISTING_EMI, 5_000),
    ]

    missing = find_missing(claims, loan_domain)

    # In policy-pack order, each with the penalty the pack states.
    assert [(item.id, item.attribute, item.confidence_penalty) for item in missing] == [
        ("income_verified", Attribute.MONTHLY_INCOME, 0.15),
        ("tenure_verified", Attribute.TENURE_MONTHS, 0.10),
        ("bureau_score_present", Attribute.BUREAU_SCORE, 0.30),
    ]
    assert missing[0].expected_sources == (SourceType.SALARY_SLIP, SourceType.ITR)
    assert "Self-declared income" in missing[0].why_it_matters


def test_any_one_of_the_accepted_sources_is_enough(loan_domain: LoanDomainPack) -> None:
    # Income may be verified by a slip or an ITR; here only the ITR is present.
    claims = [
        make_claim(SourceType.ITR, Attribute.MONTHLY_INCOME, 80_000),
        make_claim(SourceType.EMPLOYER_VERIFICATION, Attribute.TENURE_MONTHS, 30),
    ]

    assert [item.id for item in find_missing(claims, loan_domain)] == ["bureau_score_present"]


def test_a_claim_from_the_wrong_source_or_about_another_attribute_does_not_count(
    loan_domain: LoanDomainPack,
) -> None:
    claims = [
        # The bureau reports the existing EMI but, in this case, no score.
        make_claim(SourceType.BUREAU_API, Attribute.EXISTING_EMI, 5_100),
        # The applicant quoting their own score is not a bureau report.
        make_claim(SELF, Attribute.BUREAU_SCORE, 800),
    ]

    assert "bureau_score_present" in [item.id for item in find_missing(claims, loan_domain)]


def test_nothing_is_missing_when_every_verification_arrived(
    loan_domain: LoanDomainPack, rohan: tuple[Application, tuple[Claim, ...]]
) -> None:
    _, claims = rohan

    assert find_missing(claims, loan_domain) == ()
