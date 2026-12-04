"""The explanation shown to a loan officer.

For now this is the template explanation only: fixed sentences built from the decision's
own reasons, with no language model involved. Phase 5 adds a model-written explanation
that is checked against the trace, and keeps this template as the fallback when that
check fails or no model is available.
"""

from app.models.trace import DecisionLabel, DeterministicStages, Explanation

_OPENING = {
    DecisionLabel.APPROVE: "Decision: approve.",
    DecisionLabel.REFER_TO_HUMAN: "Decision: refer to a human underwriter.",
    DecisionLabel.REJECT: "Decision: reject.",
}


def template_explanation(stages: DeterministicStages) -> Explanation:
    """An explanation made only of the decision label and the engine's reason texts.

    It is marked validated because every sentence is copied from the trace, so it cannot
    state a number or a claim the trace does not contain.
    """
    decision = stages.decision
    sentences = [_OPENING[decision.label], *(reason.text for reason in decision.reasons)]
    return Explanation(text=" ".join(sentences), validated=True)
