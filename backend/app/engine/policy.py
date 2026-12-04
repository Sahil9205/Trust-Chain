"""Stage 8: apply the policy rules to the resolved values.

Each rule says `feature op threshold`. The features come from the domain pack, computed
from resolved values, never from a single source's claim. A rule whose feature could not
be computed (an input has no resolved value) is `na`: not passed, and not failed either.
"""

from collections.abc import Mapping, Sequence

from app.domain.base import rule_satisfied
from app.models.policy import PolicyRule, Severity
from app.models.trace import RuleResult, RuleStatus


def evaluate_policy(
    features: Mapping[str, float], rules: Sequence[PolicyRule]
) -> tuple[RuleResult, ...]:
    """One result per rule, in policy-pack order."""
    results = []
    for rule in rules:
        value = features.get(rule.feature)
        if value is None:
            status = RuleStatus.NA
        elif rule_satisfied(rule, value):
            status = RuleStatus.PASS
        else:
            status = RuleStatus.FAIL
        results.append(
            RuleResult(
                rule_id=rule.id,
                description=rule.description,
                feature=rule.feature,
                op=rule.op,
                threshold=rule.threshold,
                hard=rule.severity is Severity.HARD,
                status=status,
                value=value,
            )
        )
    return tuple(results)
