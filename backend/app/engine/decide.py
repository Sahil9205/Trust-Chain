"""Stage 12: the decision rule.

    1. Any HARD policy rule fails, or the calibrated probability of repayment is below
       theta_reject                                                   -> REJECT
    2. Otherwise, if all of these hold                                -> APPROVE
         - every rule could be evaluated and none failed
         - the probability is known and at least theta_approve
         - evidence confidence is at least c_min
         - no conflict is ambiguous
    3. Otherwise                                                      -> REFER_TO_HUMAN

A rule that could not be evaluated never rejects (nothing was shown to break policy) and
never approves (nothing was shown to satisfy it): it refers.

Every reason names the trace fields it rests on. This function is the only place a label
is chosen; no language model is involved.
"""

from collections.abc import Sequence

from app.engine.formatting import format_number
from app.models.policy import Thresholds
from app.models.trace import (
    CalibrationResult,
    ConflictRecord,
    Decision,
    DecisionLabel,
    EvidenceConfidence,
    Reason,
    ReasonCode,
    RuleResult,
    RuleStatus,
)

# Decimals shown in reason texts. Three, so that a value just past a threshold does not
# print as equal to it (0.451 against 0.45).
TEXT_DECIMALS = 3


def apply_decision_rule(
    policy: Sequence[RuleResult],
    calibration: CalibrationResult,
    confidence: EvidenceConfidence,
    conflicts: Sequence[ConflictRecord],
    thresholds: Thresholds,
) -> Decision:
    p_cal = calibration.p_cal
    failed = [rule for rule in policy if rule.status is RuleStatus.FAIL]

    reject_reasons = [_rule_reason(rule) for rule in failed if rule.hard]
    if p_cal is not None and p_cal < thresholds.theta_reject:
        reject_reasons.append(
            Reason(
                code=ReasonCode.LOW_REPAYMENT_PROBABILITY,
                text=(
                    f"The calibrated probability of repayment is {_number(p_cal)}, below the "
                    f"rejection threshold of {_number(thresholds.theta_reject)}."
                ),
                refs=("calibration.p_cal", "decision.thresholds.theta_reject"),
            )
        )
    if reject_reasons:
        return _decision(DecisionLabel.REJECT, reject_reasons, thresholds)

    blockers = [_rule_reason(rule) for rule in policy if rule.status is RuleStatus.NA]
    if p_cal is None:
        blockers.append(
            Reason(
                code=ReasonCode.RISK_NOT_COMPUTABLE,
                text=(
                    "The probability of repayment could not be computed because an input "
                    "of the risk model has no resolved value."
                ),
                refs=("risk.p_raw", "risk.features"),
            )
        )
    elif p_cal < thresholds.theta_approve:
        blockers.append(
            Reason(
                code=ReasonCode.PROBABILITY_BELOW_APPROVAL,
                text=(
                    f"The calibrated probability of repayment is {_number(p_cal)}, below the "
                    f"approval threshold of {_number(thresholds.theta_approve)}."
                ),
                refs=("calibration.p_cal", "decision.thresholds.theta_approve"),
            )
        )
    blockers.extend(_rule_reason(rule) for rule in failed if not rule.hard)
    blockers.extend(
        Reason(
            code=ReasonCode.AMBIGUOUS_EVIDENCE,
            text=(
                f"The two most reliable sources for {conflict.attribute.value} contradict "
                f"each other and their reliabilities differ by only "
                f"{_number(conflict.margin or 0.0)}, so neither can be preferred with confidence."
            ),
            refs=(f"conflicts.{conflict.attribute.value}",),
        )
        for conflict in conflicts
        if conflict.ambiguous
    )
    if confidence.score < thresholds.c_min:
        blockers.append(
            Reason(
                code=ReasonCode.LOW_EVIDENCE_CONFIDENCE,
                text=(
                    f"Evidence confidence is {_number(confidence.score)}, below the minimum "
                    f"of {_number(thresholds.c_min)} required to approve."
                ),
                refs=("evidence_confidence.score", "decision.thresholds.c_min"),
            )
        )
    if blockers:
        return _decision(DecisionLabel.REFER_TO_HUMAN, blockers, thresholds)

    # Reaching this point means p_cal is known: an unknown probability is a blocker above.
    assert p_cal is not None
    approval = Reason(
        code=ReasonCode.ALL_CONDITIONS_MET,
        text=(
            f"Every policy rule passes, the calibrated probability of repayment is "
            f"{_number(p_cal)} (at least {_number(thresholds.theta_approve)}), evidence "
            f"confidence is {_number(confidence.score)} (at least {_number(thresholds.c_min)}) "
            f"and no conflict in the evidence is ambiguous."
        ),
        refs=("policy", "calibration.p_cal", "evidence_confidence.score", "conflicts"),
    )
    return _decision(DecisionLabel.APPROVE, [approval], thresholds)


def _rule_reason(rule: RuleResult) -> Reason:
    refs = (f"policy.{rule.rule_id}",)
    requirement = f"{rule.feature} {rule.op.value} {_number(rule.threshold)}"
    if rule.status is RuleStatus.NA or rule.value is None:
        return Reason(
            code=ReasonCode.POLICY_NOT_EVALUABLE,
            text=(
                f"Policy rule {rule.rule_id} ({requirement}) could not be evaluated because "
                f"{rule.feature} has no resolved value."
            ),
            refs=refs,
        )
    return Reason(
        code=ReasonCode.POLICY_HARD_FAIL if rule.hard else ReasonCode.POLICY_SOFT_FAIL,
        text=(
            f"Policy rule {rule.rule_id} failed: {rule.feature} is {_number(rule.value)}, "
            f"and the rule requires {requirement}."
        ),
        refs=refs,
    )


def _decision(label: DecisionLabel, reasons: list[Reason], thresholds: Thresholds) -> Decision:
    return Decision(label=label, reasons=tuple(reasons), thresholds=thresholds)


def _number(value: float) -> str:
    return format_number(value, TEXT_DECIMALS)
