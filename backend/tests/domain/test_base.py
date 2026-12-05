from pathlib import Path
from typing import Any

import pytest
import yaml

from app.domain.base import (
    PolicyPackError,
    initial_reliabilities,
    load_policy_pack,
    rule_satisfied,
    value_difference,
    within_tolerance,
)
from app.models.claim import Attribute, SourceType
from app.models.policy import (
    Comparison,
    PolicyPack,
    PolicyRule,
    Severity,
    Tolerance,
    ToleranceKind,
)
from tests.conftest import SHIPPED_POLICY_PACK

RELATIVE_15 = Tolerance(kind=ToleranceKind.RELATIVE, value=0.15)
ABSOLUTE_6 = Tolerance(kind=ToleranceKind.ABSOLUTE, value=6)


def test_policy_pack_loads() -> None:
    """The shipped pack holds the values fixed by the specification (Phase 1 document)."""
    pack = load_policy_pack(SHIPPED_POLICY_PACK)

    rules = {rule.id: (rule.feature, rule.op, rule.threshold, rule.severity) for rule in pack.rules}
    assert rules == {
        "emi_ratio": ("total_emi_ratio", Comparison.LE, 0.45, Severity.HARD),
        "bureau_score": ("bureau_score", Comparison.GE, 650, Severity.HARD),
        "tenure_months": ("tenure_months", Comparison.GE, 12, Severity.SOFT),
        "loan_to_income": ("loan_to_income", Comparison.LE, 12, Severity.HARD),
    }
    assert pack.thresholds.model_dump() == {
        "theta_reject": 0.50,
        "theta_approve": 0.80,
        "c_min": 0.60,
        "ambiguity_margin": 0.10,
    }
    assert {attribute: (t.kind, t.value) for attribute, t in pack.tolerances.items()} == {
        Attribute.MONTHLY_INCOME: (ToleranceKind.RELATIVE, 0.15),
        Attribute.TENURE_MONTHS: (ToleranceKind.ABSOLUTE, 6),
        Attribute.BUREAU_SCORE: (ToleranceKind.ABSOLUTE, 30),
        Attribute.EXISTING_EMI: (ToleranceKind.RELATIVE, 0.20),
    }
    assert {source: config.prior_mean for source, config in pack.sources.items()} == {
        SourceType.SELF_DECLARED: 0.60,
        SourceType.SALARY_SLIP: 0.90,
        SourceType.ITR: 0.85,
        SourceType.EMPLOYER_VERIFICATION: 0.85,
        SourceType.BUREAU_API: 0.90,
    }
    assert pack.prior_pseudo_counts == 10
    assert {item.id: item.penalty for item in pack.required_verification} == {
        "income_verified": 0.15,
        "tenure_verified": 0.10,
        "bureau_score_present": 0.30,
    }
    assert (pack.recency.grace_days, pack.recency.rate_per_year) == (90, 0.25)
    assert pack.recency.applies_to == [SourceType.BUREAU_API]


def test_missing_policy_pack_is_reported_with_its_path(tmp_path: Path) -> None:
    missing = tmp_path / "nowhere.yaml"

    with pytest.raises(PolicyPackError, match="nowhere.yaml"):
        load_policy_pack(missing)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("rules: [unclosed", "not valid YAML"),
        ("- just\n- a list\n", "must be a YAML mapping"),
        ("", "must be a YAML mapping"),
    ],
)
def test_unreadable_policy_pack_is_rejected(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "pack.yaml"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(PolicyPackError, match=message):
        load_policy_pack(path)


def test_inconsistent_policy_pack_fails_fast_and_names_the_problem(
    tmp_path: Path, policy_pack_data: dict[str, Any]
) -> None:
    policy_pack_data["thresholds"]["theta_reject"] = 0.9  # above theta_approve (0.8)
    path = tmp_path / "pack.yaml"
    path.write_text(yaml.safe_dump(policy_pack_data), encoding="utf-8")

    with pytest.raises(PolicyPackError, match="theta_reject must be below theta_approve"):
        load_policy_pack(path)


def test_tolerance_both_sides() -> None:
    # Relative 15%: 50,000 vs 42,500 differ by 7,500 / 50,000 = 0.15, exactly on the limit.
    assert within_tolerance(RELATIVE_15, 50_000, 42_500)
    assert not within_tolerance(RELATIVE_15, 50_000, 42_400)
    # Absolute 6 months: 24 vs 30 is on the limit, 24 vs 31 is beyond it.
    assert within_tolerance(ABSOLUTE_6, 24, 30)
    assert not within_tolerance(ABSOLUTE_6, 24, 31)


def test_value_difference_is_symmetric_and_handles_zero() -> None:
    # Relative to the larger value: 60,000 vs 45,000 is 15,000 / 60,000 whichever comes first.
    assert value_difference(RELATIVE_15, 60_000, 45_000) == pytest.approx(0.25)
    assert value_difference(RELATIVE_15, 45_000, 60_000) == pytest.approx(0.25)
    assert value_difference(ABSOLUTE_6, 18, 30) == 12

    # "No existing EMI" from two sources is agreement, not a division by zero.
    assert value_difference(RELATIVE_15, 0, 0) == 0
    assert within_tolerance(RELATIVE_15, 0, 0)
    # Zero against anything else is the largest possible relative difference.
    assert value_difference(RELATIVE_15, 0, 8_000) == 1
    assert not within_tolerance(RELATIVE_15, 0, 8_000)


def test_rule_boundaries() -> None:
    at_most = PolicyRule(
        id="emi_ratio",
        description="",
        feature="total_emi_ratio",
        op=Comparison.LE,
        threshold=0.45,
        severity=Severity.HARD,
    )
    at_least = PolicyRule(
        id="bureau_score",
        description="",
        feature="bureau_score",
        op=Comparison.GE,
        threshold=650,
        severity=Severity.HARD,
    )

    assert rule_satisfied(at_most, 0.45)
    assert rule_satisfied(at_most, 0.20)
    assert not rule_satisfied(at_most, 0.4501)
    assert rule_satisfied(at_least, 650)
    assert rule_satisfied(at_least, 780)
    assert not rule_satisfied(at_least, 649)


def test_initial_reliabilities_follow_the_pack_priors(policy_pack: PolicyPack) -> None:
    reliabilities = {
        (item.source_type, item.attribute): item for item in initial_reliabilities(policy_pack)
    }

    # One per (source, attribute) the pack declares: 4 self-declared (incl. employment_type),
    # 1 slip, 1 ITR, 2 employer (tenure + employment_type), 2 bureau.
    assert len(reliabilities) == 10
    # Prior mean 0.90 worth 10 observations is Beta(9, 1); 0.60 is Beta(6, 4).
    slip = reliabilities[(SourceType.SALARY_SLIP, Attribute.MONTHLY_INCOME)]
    assert (slip.alpha, slip.beta) == pytest.approx((9, 1))
    for attribute in (
        Attribute.MONTHLY_INCOME,
        Attribute.TENURE_MONTHS,
        Attribute.EXISTING_EMI,
        Attribute.EMPLOYMENT_TYPE,
    ):
        declared = reliabilities[(SourceType.SELF_DECLARED, attribute)]
        assert (declared.alpha, declared.beta) == pytest.approx((6, 4))
    assert (SourceType.SALARY_SLIP, Attribute.BUREAU_SCORE) not in reliabilities
