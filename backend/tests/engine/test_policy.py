import pytest

from app.engine.policy import evaluate_policy
from app.models.policy import PolicyPack
from app.models.trace import RuleStatus

PASSING = {
    "total_emi_ratio": 0.30,
    "bureau_score": 760.0,
    "tenure_months": 36.0,
    "loan_to_income": 4.0,
}


@pytest.mark.parametrize(
    ("rule_id", "feature", "value", "status"),
    [
        # A value equal to the threshold passes, on both kinds of comparison.
        ("emi_ratio", "total_emi_ratio", 0.45, RuleStatus.PASS),
        ("emi_ratio", "total_emi_ratio", 0.4501, RuleStatus.FAIL),
        ("bureau_score", "bureau_score", 650, RuleStatus.PASS),
        ("bureau_score", "bureau_score", 649, RuleStatus.FAIL),
        ("tenure_months", "tenure_months", 12, RuleStatus.PASS),
        ("tenure_months", "tenure_months", 11, RuleStatus.FAIL),
        ("loan_to_income", "loan_to_income", 12, RuleStatus.PASS),
        ("loan_to_income", "loan_to_income", 12.01, RuleStatus.FAIL),
    ],
)
def test_policy_rules(
    policy_pack: PolicyPack, rule_id: str, feature: str, value: float, status: RuleStatus
) -> None:
    results = {
        result.rule_id: result
        for result in evaluate_policy(PASSING | {feature: value}, policy_pack.rules)
    }

    assert results[rule_id].status is status
    assert results[rule_id].value == value
    # The other three rules are unaffected.
    assert all(
        result.status is RuleStatus.PASS for name, result in results.items() if name != rule_id
    )


def test_rule_without_its_input_is_not_applicable(policy_pack: PolicyPack) -> None:
    # No bureau score was resolved: the rule neither passes nor fails.
    features = {name: value for name, value in PASSING.items() if name != "bureau_score"}

    results = {result.rule_id: result for result in evaluate_policy(features, policy_pack.rules)}

    assert results["bureau_score"].status is RuleStatus.NA
    assert results["bureau_score"].value is None
    assert results["emi_ratio"].status is RuleStatus.PASS


def test_results_carry_the_rule_as_the_pack_states_it(policy_pack: PolicyPack) -> None:
    results = evaluate_policy(PASSING, policy_pack.rules)

    assert [(result.rule_id, result.hard) for result in results] == [
        ("emi_ratio", True),
        ("bureau_score", True),
        ("tenure_months", False),
        ("loan_to_income", True),
    ]
    tenure = results[2]
    assert (tenure.feature, tenure.op.value, tenure.threshold) == ("tenure_months", ">=", 12)
