import pytest

from app.domain.loan import LoanDomainPack
from app.engine.conflicts import detect_conflicts
from app.engine.graph import build_claim_graph
from app.engine.resolve import resolve_attributes, resolved_values
from app.models.claim import Attribute, Claim, SourceType
from app.models.trace import ClaimProvenance, ConflictRecord, ResolutionMethod, ResolvedAttribute
from tests.conftest import make_claim

SELF = SourceType.SELF_DECLARED
SLIP = SourceType.SALARY_SLIP
ITR = SourceType.ITR
EMPLOYER = SourceType.EMPLOYER_VERIFICATION
BUREAU = SourceType.BUREAU_API


def _resolve(
    trusted: list[tuple[Claim, float]], domain: LoanDomainPack
) -> tuple[dict[Attribute, ResolvedAttribute], dict[Attribute, ConflictRecord]]:
    """Run graph, conflict detection and resolution on claims with stated reliabilities."""
    claims = [claim for claim, _ in trusted]
    provenance = [
        ClaimProvenance(
            claim_id=claim.id,
            source_type=claim.source_type,
            attribute=claim.attribute,
            base_reliability=reliability,
            age_days=0,
            recency_factor=1,
            effective_reliability=reliability,
            reliability_ci=(0, 1),
        )
        for claim, reliability in trusted
    ]
    graph = build_claim_graph(claims, domain)
    conflicts = detect_conflicts(claims, graph, domain)
    resolution, completed = resolve_attributes(
        claims, provenance, graph, conflicts, domain.policy.thresholds
    )
    return (
        {item.attribute: item for item in resolution},
        {conflict.attribute: conflict for conflict in completed},
    )


def test_resolve_picks_highest_reliability(loan_domain: LoanDomainPack) -> None:
    form = make_claim(SELF, Attribute.TENURE_MONTHS, 36)
    employer = make_claim(EMPLOYER, Attribute.TENURE_MONTHS, 8)

    # The less reliable claim is listed first: order of arrival must not decide.
    resolution, conflicts = _resolve([(form, 0.60), (employer, 0.85)], loan_domain)

    tenure = resolution[Attribute.TENURE_MONTHS]
    assert (tenure.value, tenure.resolved_from_claim_id) == (8, employer.id)
    assert tenure.source_type is EMPLOYER
    assert tenure.effective_reliability == 0.85
    assert tenure.method is ResolutionMethod.HIGHEST_RELIABILITY
    assert tenure.margin == pytest.approx(0.25)

    conflict = conflicts[Attribute.TENURE_MONTHS]
    assert conflict.resolved_to == employer.id
    assert conflict.margin == pytest.approx(0.25)
    assert not conflict.ambiguous
    # The losing claim is still named in the record.
    assert conflict.claim_ids == (form.id, employer.id)


def test_method_says_how_the_value_was_settled(loan_domain: LoanDomainPack) -> None:
    score = make_claim(BUREAU, Attribute.BUREAU_SCORE, 760)
    form = make_claim(SELF, Attribute.MONTHLY_INCOME, 80_000)
    slip = make_claim(SLIP, Attribute.MONTHLY_INCOME, 80_500)

    resolution, conflicts = _resolve([(score, 0.90), (form, 0.60), (slip, 0.90)], loan_domain)

    assert conflicts == {}
    assert resolution[Attribute.BUREAU_SCORE].method is ResolutionMethod.SINGLE_SOURCE
    assert resolution[Attribute.BUREAU_SCORE].margin is None
    income = resolution[Attribute.MONTHLY_INCOME]
    # The two agree within tolerance, and the value still comes from the more reliable one.
    assert (income.method, income.value) == (ResolutionMethod.AGREEING_SOURCES, 80_500)
    assert income.margin == pytest.approx(0.30)
    # Attributes nobody made a claim about are simply absent.
    assert set(resolution) == {Attribute.BUREAU_SCORE, Attribute.MONTHLY_INCOME}


def test_ambiguity_requires_contradiction(loan_domain: LoanDomainPack) -> None:
    slip = make_claim(SLIP, Attribute.MONTHLY_INCOME, 80_000)

    # Slip and ITR are 0.05 apart in reliability. When they agree, that is not a problem.
    agreeing_itr = make_claim(ITR, Attribute.MONTHLY_INCOME, 81_000)
    _, conflicts = _resolve([(slip, 0.90), (agreeing_itr, 0.85)], loan_domain)
    assert conflicts == {}

    # When they contradict, the engine cannot honestly prefer either (D9).
    contradicting_itr = make_claim(ITR, Attribute.MONTHLY_INCOME, 120_000)
    resolution, conflicts = _resolve([(slip, 0.90), (contradicting_itr, 0.85)], loan_domain)
    assert conflicts[Attribute.MONTHLY_INCOME].ambiguous
    assert conflicts[Attribute.MONTHLY_INCOME].margin == pytest.approx(0.05)
    # A value is still resolved, so the rest of the trace can be computed and shown.
    assert resolution[Attribute.MONTHLY_INCOME].resolved_from_claim_id == slip.id


@pytest.mark.parametrize(
    ("runner_up_reliability", "ambiguous"),
    [
        (0.81, True),  # margin 0.09
        # Margin exactly 0.10 is not "below 0.10". In floating point 0.90 - 0.80 is
        # 0.09999999999999998, which must not tip it over.
        (0.80, False),
        (0.79, False),  # margin 0.11
    ],
)
def test_ambiguity_margin_boundary(
    loan_domain: LoanDomainPack, runner_up_reliability: float, ambiguous: bool
) -> None:
    slip = make_claim(SLIP, Attribute.MONTHLY_INCOME, 80_000)
    itr = make_claim(ITR, Attribute.MONTHLY_INCOME, 120_000)

    _, conflicts = _resolve([(slip, 0.90), (itr, runner_up_reliability)], loan_domain)

    assert conflicts[Attribute.MONTHLY_INCOME].ambiguous is ambiguous


def test_ambiguity_looks_only_at_the_two_most_reliable_claims(
    loan_domain: LoanDomainPack,
) -> None:
    # Slip and ITR agree and are the top two. The form contradicts both, which is a
    # conflict, but not an ambiguous one: the two best sources tell the same story.
    slip = make_claim(SLIP, Attribute.MONTHLY_INCOME, 80_000)
    itr = make_claim(ITR, Attribute.MONTHLY_INCOME, 80_500)
    form = make_claim(SELF, Attribute.MONTHLY_INCOME, 120_000)

    resolution, conflicts = _resolve([(form, 0.60), (itr, 0.85), (slip, 0.90)], loan_domain)

    income = resolution[Attribute.MONTHLY_INCOME]
    assert (income.value, income.method) == (80_000, ResolutionMethod.HIGHEST_RELIABILITY)
    assert income.margin == pytest.approx(0.05)
    assert not conflicts[Attribute.MONTHLY_INCOME].ambiguous


def test_conflict_may_be_resolved_to_a_claim_that_contradicts_nobody(
    loan_domain: LoanDomainPack,
) -> None:
    # The slip (90,000) is within 15% of both other claims. The ITR (80,000) and the form
    # (100,000) are 20% apart and contradict each other. The record lists the two that
    # contradict; the attribute is still resolved to the most reliable claim, the slip.
    slip = make_claim(SLIP, Attribute.MONTHLY_INCOME, 90_000)
    itr = make_claim(ITR, Attribute.MONTHLY_INCOME, 80_000)
    form = make_claim(SELF, Attribute.MONTHLY_INCOME, 100_000)

    resolution, conflicts = _resolve([(slip, 0.90), (itr, 0.85), (form, 0.60)], loan_domain)

    conflict = conflicts[Attribute.MONTHLY_INCOME]
    assert conflict.claim_ids == (itr.id, form.id)
    assert conflict.resolved_to == slip.id
    assert resolution[Attribute.MONTHLY_INCOME].value == 90_000
    # The two most reliable claims (slip and ITR) agree, so this is not ambiguous.
    assert not conflict.ambiguous


@pytest.mark.parametrize("employer_first", [True, False])
def test_equal_reliabilities_are_broken_by_the_fixed_source_order(
    loan_domain: LoanDomainPack, employer_first: bool
) -> None:
    form = make_claim(SELF, Attribute.TENURE_MONTHS, 36)
    employer = make_claim(EMPLOYER, Attribute.TENURE_MONTHS, 8)
    trusted = [(employer, 0.70), (form, 0.70)]

    resolution, conflicts = _resolve(trusted if employer_first else trusted[::-1], loan_domain)

    # EMPLOYER_VERIFICATION comes before SELF_DECLARED in the tie-break order.
    assert resolution[Attribute.TENURE_MONTHS].resolved_from_claim_id == employer.id
    assert resolution[Attribute.TENURE_MONTHS].margin == 0
    # A tie between contradicting claims is the clearest case of ambiguity.
    assert conflicts[Attribute.TENURE_MONTHS].ambiguous


def test_resolved_values_is_the_plain_attribute_table(loan_domain: LoanDomainPack) -> None:
    form = make_claim(SELF, Attribute.TENURE_MONTHS, 36)
    employer = make_claim(EMPLOYER, Attribute.TENURE_MONTHS, 8)
    score = make_claim(BUREAU, Attribute.BUREAU_SCORE, 760)

    resolution, _ = _resolve([(form, 0.60), (employer, 0.85), (score, 0.90)], loan_domain)

    assert resolved_values(list(resolution.values())) == {
        Attribute.TENURE_MONTHS: 8,
        Attribute.BUREAU_SCORE: 760,
    }
