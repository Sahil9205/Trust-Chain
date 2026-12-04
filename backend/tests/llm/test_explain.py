import pytest

from app.llm.explain import template_explanation
from app.models.trace import Decision, DecisionLabel, DecisionTrace, Reason, ReasonCode


def test_explanation_is_the_label_followed_by_the_engine_reasons(
    rohan_trace: DecisionTrace,
) -> None:
    explanation = template_explanation(rohan_trace.stages)

    # Word for word the engine's reason: the template adds no number of its own.
    assert explanation.text == (
        "Decision: refer to a human underwriter. "
        "Policy rule tenure_months failed: tenure_months is 8, "
        "and the rule requires tenure_months >= 12."
    )
    assert explanation.validated


@pytest.mark.parametrize(
    ("label", "opening"),
    [
        (DecisionLabel.APPROVE, "Decision: approve."),
        (DecisionLabel.REFER_TO_HUMAN, "Decision: refer to a human underwriter."),
        (DecisionLabel.REJECT, "Decision: reject."),
    ],
)
def test_opening_states_the_label_and_every_reason_follows(
    rohan_trace: DecisionTrace, label: DecisionLabel, opening: str
) -> None:
    reasons = (
        Reason(code=ReasonCode.POLICY_HARD_FAIL, text="First reason.", refs=("policy.a",)),
        Reason(code=ReasonCode.LOW_REPAYMENT_PROBABILITY, text="Second reason.", refs=("risk",)),
    )
    decision = Decision(
        label=label, reasons=reasons, thresholds=rohan_trace.stages.decision.thresholds
    )
    stages = rohan_trace.stages.model_copy(update={"decision": decision})

    assert template_explanation(stages).text == f"{opening} First reason. Second reason."
