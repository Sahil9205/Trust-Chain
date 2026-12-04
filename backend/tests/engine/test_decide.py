import pytest

from app.engine.decide import apply_decision_rule
from app.models.claim import Attribute
from app.models.policy import Comparison, PolicyPack, ToleranceKind
from app.models.trace import (
    CalibrationResult,
    ConfidenceComponents,
    ConflictRecord,
    Decision,
    DecisionLabel,
    Detector,
    EvidenceConfidence,
    ReasonCode,
    RuleResult,
    RuleStatus,
)

APPROVE = DecisionLabel.APPROVE
REFER = DecisionLabel.REFER_TO_HUMAN
REJECT = DecisionLabel.REJECT

PASS = RuleStatus.PASS
FAIL = RuleStatus.FAIL
NA = RuleStatus.NA

# The four rules of the shipped pack: (id, feature, op, threshold, hard, passing value,
# failing value).
RULES = (
    ("emi_ratio", "total_emi_ratio", Comparison.LE, 0.45, True, 0.30, 0.4514),
    ("bureau_score", "bureau_score", Comparison.GE, 650, True, 760, 610),
    ("tenure_months", "tenure_months", Comparison.GE, 12, False, 36, 8),
    ("loan_to_income", "loan_to_income", Comparison.LE, 12, True, 4, 14),
)


def _policy(**statuses: RuleStatus) -> tuple[RuleResult, ...]:
    """All four rules passing, except those named in `statuses`."""
    results = []
    for rule_id, feature, op, threshold, hard, passing, failing in RULES:
        status = statuses.get(rule_id, PASS)
        value = {PASS: passing, FAIL: failing, NA: None}[status]
        results.append(
            RuleResult(
                rule_id=rule_id,
                description="",
                feature=feature,
                op=op,
                threshold=threshold,
                hard=hard,
                status=status,
                value=value,
            )
        )
    return tuple(results)


def _conflict(*, ambiguous: bool) -> ConflictRecord:
    return ConflictRecord(
        attribute=Attribute.MONTHLY_INCOME,
        claim_ids=("clm_000000000000", "clm_111111111111"),
        detector=Detector.NUMERIC,
        difference=0.33,
        difference_kind=ToleranceKind.RELATIVE,
        tolerance=0.15,
        resolved_to="clm_000000000000",
        margin=0.05 if ambiguous else 0.30,
        ambiguous=ambiguous,
    )


def _decide(
    policy_pack: PolicyPack,
    *,
    policy: tuple[RuleResult, ...] | None = None,
    p_cal: float | None = 0.90,
    confidence: float = 0.80,
    conflicts: tuple[ConflictRecord, ...] = (),
) -> Decision:
    known = p_cal is not None
    return apply_decision_rule(
        _policy() if policy is None else policy,
        CalibrationResult(
            p_cal=p_cal, ci_lo=0.0 if known else None, ci_hi=1.0 if known else None, bin_n=0
        ),
        EvidenceConfidence(
            score=confidence,
            components=ConfidenceComponents(
                coverage={},
                coverage_weighted_reliability=confidence,
                conflict_penalty=0,
                ambiguity_penalty=0,
                missing_penalty=0,
            ),
        ),
        conflicts,
        policy_pack.thresholds,
    )


# Thresholds of the shipped pack: theta_reject 0.50, theta_approve 0.80, c_min 0.60.
@pytest.mark.parametrize(
    ("case", "label", "codes"),
    [
        # --- APPROVE: every condition holds, each one at its boundary -----------------
        ({}, APPROVE, ["ALL_CONDITIONS_MET"]),
        ({"p_cal": 0.80}, APPROVE, ["ALL_CONDITIONS_MET"]),
        ({"confidence": 0.60}, APPROVE, ["ALL_CONDITIONS_MET"]),
        # A conflict that was settled clearly does not block an approval.
        ({"conflicts": (_conflict(ambiguous=False),)}, APPROVE, ["ALL_CONDITIONS_MET"]),
        # --- REJECT ---------------------------------------------------------------------
        # A HARD failure rejects however likely repayment looks.
        ({"policy": _policy(emi_ratio=FAIL), "p_cal": 0.99}, REJECT, ["POLICY_HARD_FAIL"]),
        ({"p_cal": 0.49}, REJECT, ["LOW_REPAYMENT_PROBABILITY"]),
        (
            {"policy": _policy(bureau_score=FAIL, loan_to_income=FAIL), "p_cal": 0.30},
            REJECT,
            ["POLICY_HARD_FAIL", "POLICY_HARD_FAIL", "LOW_REPAYMENT_PROBABILITY"],
        ),
        # Once rejected, weaker problems are not listed as reasons.
        (
            {
                "policy": _policy(emi_ratio=FAIL, tenure_months=FAIL),
                "confidence": 0.20,
                "conflicts": (_conflict(ambiguous=True),),
            },
            REJECT,
            ["POLICY_HARD_FAIL"],
        ),
        # A rule that could not be evaluated does not shield one that failed.
        (
            {"policy": _policy(bureau_score=NA, loan_to_income=FAIL), "p_cal": None},
            REJECT,
            ["POLICY_HARD_FAIL"],
        ),
        # --- REFER_TO_HUMAN ---------------------------------------------------------------
        # Exactly at the rejection threshold is not below it.
        ({"p_cal": 0.50}, REFER, ["PROBABILITY_BELOW_APPROVAL"]),
        ({"p_cal": 0.79}, REFER, ["PROBABILITY_BELOW_APPROVAL"]),
        # A SOFT failure forbids approval and nothing more.
        ({"policy": _policy(tenure_months=FAIL), "p_cal": 0.99}, REFER, ["POLICY_SOFT_FAIL"]),
        ({"confidence": 0.59}, REFER, ["LOW_EVIDENCE_CONFIDENCE"]),
        ({"conflicts": (_conflict(ambiguous=True),)}, REFER, ["AMBIGUOUS_EVIDENCE"]),
        # D20: a HARD rule with no input refers. Nothing was shown to break policy.
        (
            {"policy": _policy(bureau_score=NA), "p_cal": None},
            REFER,
            ["POLICY_NOT_EVALUABLE", "RISK_NOT_COMPUTABLE"],
        ),
        ({"policy": _policy(tenure_months=NA)}, REFER, ["POLICY_NOT_EVALUABLE"]),
        # Every blocker is listed, so the officer sees all of what stands in the way.
        (
            {
                "policy": _policy(tenure_months=FAIL),
                "p_cal": 0.70,
                "confidence": 0.40,
                "conflicts": (_conflict(ambiguous=True),),
            },
            REFER,
            [
                "PROBABILITY_BELOW_APPROVAL",
                "POLICY_SOFT_FAIL",
                "AMBIGUOUS_EVIDENCE",
                "LOW_EVIDENCE_CONFIDENCE",
            ],
        ),
    ],
)
def test_decision_rule_table(
    policy_pack: PolicyPack, case: dict, label: DecisionLabel, codes: list[str]
) -> None:
    decision = _decide(policy_pack, **case)

    assert decision.label is label
    assert [reason.code.value for reason in decision.reasons] == codes


def test_reasons_state_the_numbers_and_point_into_the_trace(policy_pack: PolicyPack) -> None:
    decision = _decide(policy_pack, policy=_policy(emi_ratio=FAIL), p_cal=0.4321)

    rule_reason, probability_reason = decision.reasons
    # Three decimals, so 0.4514 does not print as equal to the 0.45 it exceeds.
    assert rule_reason.text == (
        "Policy rule emi_ratio failed: total_emi_ratio is 0.451, "
        "and the rule requires total_emi_ratio <= 0.45."
    )
    assert rule_reason.refs == ("policy.emi_ratio",)
    assert probability_reason.text == (
        "The calibrated probability of repayment is 0.432, below the rejection threshold of 0.5."
    )
    assert probability_reason.refs == ("calibration.p_cal", "decision.thresholds.theta_reject")


def test_reason_refs_name_the_conflict_and_the_rule_they_rest_on(
    policy_pack: PolicyPack,
) -> None:
    decision = _decide(
        policy_pack, policy=_policy(tenure_months=NA), conflicts=(_conflict(ambiguous=True),)
    )

    refs = {reason.code: reason.refs for reason in decision.reasons}
    assert refs == {
        ReasonCode.POLICY_NOT_EVALUABLE: ("policy.tenure_months",),
        ReasonCode.AMBIGUOUS_EVIDENCE: ("conflicts.monthly_income",),
    }


def test_decision_records_the_thresholds_it_was_made_with(policy_pack: PolicyPack) -> None:
    # Thresholds can be re-tuned in a later parameter version; the trace must show the
    # ones that applied.
    assert _decide(policy_pack).thresholds == policy_pack.thresholds
