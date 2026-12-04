import pytest

from app.domain.loan import LoanDomainPack
from app.engine.graph import (
    add_missing,
    add_policy,
    add_resolution,
    build_claim_graph,
    contradicting_pairs,
)
from app.models.claim import Attribute, Claim, SourceType
from app.models.evidence import EdgeType, EvidenceEdge
from app.models.policy import Comparison
from app.models.trace import (
    MissingItem,
    NodeKind,
    ResolutionMethod,
    ResolvedAttribute,
    RuleResult,
    RuleStatus,
)
from tests.conftest import make_claim

SELF = SourceType.SELF_DECLARED
SLIP = SourceType.SALARY_SLIP
ITR = SourceType.ITR
EMPLOYER = SourceType.EMPLOYER_VERIFICATION
BUREAU = SourceType.BUREAU_API


def _resolved(claim: Claim) -> ResolvedAttribute:
    return ResolvedAttribute(
        attribute=claim.attribute,
        value=claim.value,
        resolved_from_claim_id=claim.id,
        source_type=claim.source_type,
        effective_reliability=0.9,
        method=ResolutionMethod.SINGLE_SOURCE,
    )


def _rule_result(rule_id: str, feature: str, status: RuleStatus) -> RuleResult:
    return RuleResult(
        rule_id=rule_id,
        description="",
        feature=feature,
        op=Comparison.LE,
        threshold=0.45,
        hard=True,
        status=status,
        value=None if status is RuleStatus.NA else 0.4,
    )


@pytest.mark.parametrize(
    ("attribute", "sources", "first", "second", "edge"),
    [
        # monthly_income: relative 0.15. 15,000 / 100,000 = 0.15 still agrees.
        (Attribute.MONTHLY_INCOME, (SELF, SLIP), 100_000, 85_000, EdgeType.SUPPORTS),
        (Attribute.MONTHLY_INCOME, (SELF, SLIP), 100_000, 84_999, EdgeType.CONTRADICTS),
        # tenure_months: absolute 6.
        (Attribute.TENURE_MONTHS, (SELF, EMPLOYER), 36, 30, EdgeType.SUPPORTS),
        (Attribute.TENURE_MONTHS, (SELF, EMPLOYER), 36, 29, EdgeType.CONTRADICTS),
        # bureau_score: absolute 30.
        (Attribute.BUREAU_SCORE, (SELF, BUREAU), 760, 730, EdgeType.SUPPORTS),
        (Attribute.BUREAU_SCORE, (SELF, BUREAU), 760, 729, EdgeType.CONTRADICTS),
        # existing_emi: relative 0.20. 1,000 / 5,000 = 0.20 still agrees.
        (Attribute.EXISTING_EMI, (SELF, BUREAU), 5_000, 4_000, EdgeType.SUPPORTS),
        (Attribute.EXISTING_EMI, (SELF, BUREAU), 5_000, 3_999, EdgeType.CONTRADICTS),
    ],
)
def test_graph_supports_and_contradicts(
    loan_domain: LoanDomainPack,
    attribute: Attribute,
    sources: tuple[SourceType, SourceType],
    first: float,
    second: float,
    edge: EdgeType,
) -> None:
    earlier = make_claim(sources[0], attribute, first)
    later = make_claim(sources[1], attribute, second)

    graph = build_claim_graph([earlier, later], loan_domain)

    # One edge, from the earlier claim to the later one.
    assert graph.edges == (EvidenceEdge(src_id=earlier.id, dst_id=later.id, type=edge),)


@pytest.mark.parametrize(
    ("first", "second", "edge"),
    [
        (0, 0, EdgeType.SUPPORTS),  # two sources both say "no existing EMI"
        (0, 5_000, EdgeType.CONTRADICTS),  # one hides an EMI the bureau reports
        (5_000, 0, EdgeType.CONTRADICTS),
    ],
)
def test_relative_diff_zero_safe(
    loan_domain: LoanDomainPack, first: float, second: float, edge: EdgeType
) -> None:
    claims = [
        make_claim(SELF, Attribute.EXISTING_EMI, first),
        make_claim(BUREAU, Attribute.EXISTING_EMI, second),
    ]

    graph = build_claim_graph(claims, loan_domain)

    assert [item.type for item in graph.edges] == [edge]


def test_every_pair_on_an_attribute_gets_an_edge_and_other_pairs_none(
    loan_domain: LoanDomainPack,
) -> None:
    slip = make_claim(SLIP, Attribute.MONTHLY_INCOME, 80_000)
    itr = make_claim(ITR, Attribute.MONTHLY_INCOME, 81_000)
    form = make_claim(SELF, Attribute.MONTHLY_INCOME, 120_000)
    score = make_claim(BUREAU, Attribute.BUREAU_SCORE, 760)

    graph = build_claim_graph([slip, score, itr, form], loan_domain)

    assert [node.id for node in graph.nodes] == [slip.id, score.id, itr.id, form.id]
    assert {node.kind for node in graph.nodes} == {NodeKind.CLAIM}
    assert set(graph.edges) == {
        EvidenceEdge(src_id=slip.id, dst_id=itr.id, type=EdgeType.SUPPORTS),
        EvidenceEdge(src_id=slip.id, dst_id=form.id, type=EdgeType.CONTRADICTS),
        EvidenceEdge(src_id=itr.id, dst_id=form.id, type=EdgeType.CONTRADICTS),
    }
    assert contradicting_pairs(graph) == {
        frozenset((slip.id, form.id)),
        frozenset((itr.id, form.id)),
    }


def test_claim_node_says_who_claimed_what(loan_domain: LoanDomainPack) -> None:
    slip = make_claim(SLIP, Attribute.MONTHLY_INCOME, 80_500)

    (node,) = build_claim_graph([slip], loan_domain).nodes

    assert node.attribute is Attribute.MONTHLY_INCOME
    assert node.label == "SALARY_SLIP: 80,500 INR/month"


def test_resolution_is_linked_to_the_claim_it_came_from(loan_domain: LoanDomainPack) -> None:
    form = make_claim(SELF, Attribute.TENURE_MONTHS, 36)
    employer = make_claim(EMPLOYER, Attribute.TENURE_MONTHS, 8)
    claim_graph = build_claim_graph([form, employer], loan_domain)

    graph = add_resolution(claim_graph, [_resolved(employer)])

    node = graph.nodes[-1]
    assert (node.id, node.kind, node.label) == (
        "res_tenure_months",
        NodeKind.RESOLVED,
        "tenure_months = 8",
    )
    assert graph.edges[-1] == EvidenceEdge(
        src_id="res_tenure_months", dst_id=employer.id, type=EdgeType.DERIVED_FROM
    )
    # Stages do not change their inputs: the claim graph is as it was.
    assert len(claim_graph.nodes) == 2
    assert len(claim_graph.edges) == 1


def test_missing_verification_is_a_node_with_no_edges(loan_domain: LoanDomainPack) -> None:
    form = make_claim(SELF, Attribute.MONTHLY_INCOME, 80_000)
    item = MissingItem(
        id="income_verified",
        attribute=Attribute.MONTHLY_INCOME,
        expected_sources=(SLIP, ITR),
        why_it_matters="",
        confidence_penalty=0.15,
    )

    graph = add_missing(build_claim_graph([form], loan_domain), [item])

    node = graph.nodes[-1]
    assert (node.id, node.kind, node.attribute) == (
        "missing_income_verified",
        NodeKind.MISSING,
        Attribute.MONTHLY_INCOME,
    )
    assert node.label == "no SALARY_SLIP or ITR for monthly_income"
    assert graph.edges == ()


def test_rule_is_linked_from_every_resolved_value_it_uses(loan_domain: LoanDomainPack) -> None:
    income = make_claim(SLIP, Attribute.MONTHLY_INCOME, 80_500)
    emi = make_claim(BUREAU, Attribute.EXISTING_EMI, 5_100)
    tenure = make_claim(EMPLOYER, Attribute.TENURE_MONTHS, 8)
    resolved = add_resolution(
        build_claim_graph([income, emi, tenure], loan_domain),
        [_resolved(income), _resolved(tenure), _resolved(emi)],
    )
    policy = [
        _rule_result("emi_ratio", "total_emi_ratio", RuleStatus.PASS),
        _rule_result("tenure_months", "tenure_months", RuleStatus.FAIL),
        _rule_result("bureau_score", "bureau_score", RuleStatus.NA),
    ]

    graph = add_policy(resolved, policy, loan_domain)

    assert [node.id for node in graph.nodes if node.kind is NodeKind.RULE] == [
        "rule_emi_ratio",
        "rule_tenure_months",
        "rule_bureau_score",
    ]
    rule_edges = [edge for edge in graph.edges if edge.dst_id.startswith("rule_")]
    # The EMI ratio uses income and existing EMI; a rule that could not be evaluated has
    # no edge, because no value decided it.
    assert rule_edges == [
        EvidenceEdge(src_id="res_monthly_income", dst_id="rule_emi_ratio", type=EdgeType.SATISFIES),
        EvidenceEdge(src_id="res_existing_emi", dst_id="rule_emi_ratio", type=EdgeType.SATISFIES),
        EvidenceEdge(
            src_id="res_tenure_months", dst_id="rule_tenure_months", type=EdgeType.VIOLATES
        ),
    ]
    assert graph.nodes[-3].label == "emi_ratio: total_emi_ratio <= 0.45"
