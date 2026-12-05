"""The explanation shown to a loan officer.

A model may draft the text from a compact summary of the deterministic stages. The draft
is checked against the trace: every claim id, every number, and the decision label must
match. On any failure the template explanation is used and `validated` is false. The
template is built only from the engine's reason texts, so it always passes its own check.
"""

from __future__ import annotations

import re
from typing import Any

from app.engine.formatting import format_number
from app.llm.cache import CachedLLM
from app.llm.client import PURPOSE_EXPLAIN
from app.models.trace import (
    DecisionLabel,
    DeterministicStages,
    Explanation,
    Probability,
)

_OPENING = {
    DecisionLabel.APPROVE: "Decision: approve.",
    DecisionLabel.REFER_TO_HUMAN: "Decision: refer to a human underwriter.",
    DecisionLabel.REJECT: "Decision: reject.",
}

_CLAIM_ID = re.compile(r"\bclm_[0-9a-f]{12}\b")
# Integers or decimals, with optional thousands separators as in format_number.
_NUMBER = re.compile(
    r"(?<![A-Za-z0-9_])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![A-Za-z0-9_])"
)

_SYSTEM = (
    "Write a short explanation for a loan officer from the structured decision summary. "
    "Use only the facts given. Do not invent claim ids, numbers, or a different label."
)

_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
}


def template_explanation(stages: DeterministicStages) -> Explanation:
    """An explanation made only of the decision label and the engine's reason texts.

    It is marked validated because every sentence is copied from the trace, so it cannot
    state a number or a claim the trace does not contain.
    """
    decision = stages.decision
    sentences = [_OPENING[decision.label], *(reason.text for reason in decision.reasons)]
    return Explanation(text=" ".join(sentences), validated=True)


def explain_decision(stages: DeterministicStages, llm: CachedLLM) -> Explanation:
    """Ask the model for an explanation, validate it, and fall back to the template.

    Records one cache ref on `llm`. Raw application notes are never included in the prompt.
    """
    prompt = _summary_prompt(stages)
    raw = llm.complete(PURPOSE_EXPLAIN, _SYSTEM, prompt, _SCHEMA)
    text = raw.get("text") if isinstance(raw, dict) else None
    if isinstance(text, str) and text.strip() and explanation_is_valid(text, stages):
        return Explanation(text=text.strip(), validated=True)
    fallback = template_explanation(stages)
    return Explanation(text=fallback.text, validated=False)


def explanation_is_valid(text: str, stages: DeterministicStages) -> bool:
    """True when every claim id and number in `text` is in the trace, and the label matches."""
    if not _label_appears(text, stages.decision.label):
        return False

    known_ids = {claim.id for claim in stages.evidence}
    for claim_id in _CLAIM_ID.findall(text):
        if claim_id not in known_ids:
            return False

    allowed = _allowed_numbers(stages)
    for match in _NUMBER.finditer(text):
        if not _number_allowed(match.group(1), allowed):
            return False
    return True


def _label_appears(text: str, label: DecisionLabel) -> bool:
    lowered = text.lower()
    if label is DecisionLabel.APPROVE:
        return "approve" in lowered and "refer" not in lowered
    if label is DecisionLabel.REJECT:
        return "reject" in lowered
    return "refer" in lowered or "human" in lowered


def _summary_prompt(stages: DeterministicStages) -> str:
    decision = stages.decision
    reason_lines = "\n".join(f"- {reason.text}" for reason in decision.reasons)
    claim_ids = ", ".join(claim.id for claim in stages.evidence) or "(none)"
    numbers = sorted(_allowed_numbers(stages))
    number_lines = "\n".join(f"- {format_number(value)}" for value in numbers)
    p_cal = stages.calibration.p_cal
    p_cal_line = format_number(p_cal) if p_cal is not None else "null"
    return (
        f"label: {decision.label.value}\n"
        f"reasons:\n{reason_lines}\n"
        f"claim_ids: {claim_ids}\n"
        f"numbers:\n{number_lines}\n"
        f"p_cal: {p_cal_line}\n"
        f"confidence: {format_number(stages.evidence_confidence.score)}\n"
    )


def _allowed_numbers(stages: DeterministicStages) -> set[float]:
    """Every numeric value the explanation may mention, at full precision and as displayed."""
    values: set[float] = set()

    def add(value: float | Probability | int | None) -> None:
        if value is None:
            return
        number = float(value)
        values.add(number)
        displayed = format_number(number).replace(",", "")
        try:
            values.add(float(displayed))
        except ValueError:
            pass

    add(stages.intake.new_emi)
    add(stages.intake.requested_amount)
    add(stages.intake.tenor_months)
    add(stages.intake.annual_rate)
    for claim in stages.evidence:
        if not claim.is_text and claim.value is not None:
            add(claim.value)
    for item in stages.resolution:
        add(item.value)
        if item.margin is not None:
            add(item.margin)
    for conflict in stages.conflicts:
        add(conflict.difference)
        add(conflict.tolerance)
        if conflict.margin is not None:
            add(conflict.margin)
    for rule in stages.policy:
        add(rule.threshold)
        if rule.value is not None:
            add(rule.value)
    for feature_value in stages.risk.features.values():
        add(feature_value)
    add(stages.risk.p_raw)
    add(stages.calibration.p_cal)
    add(stages.evidence_confidence.score)
    components = stages.evidence_confidence.components
    add(components.coverage_weighted_reliability)
    add(components.conflict_penalty)
    add(components.ambiguity_penalty)
    add(components.missing_penalty)
    for coverage_value in components.coverage.values():
        add(coverage_value)
    thresholds = stages.decision.thresholds
    add(thresholds.theta_reject)
    add(thresholds.theta_approve)
    add(thresholds.c_min)
    add(thresholds.ambiguity_margin)
    return values


def _number_allowed(token: str, allowed: set[float]) -> bool:
    try:
        number = float(token.replace(",", ""))
    except ValueError:
        return False
    if number in allowed:
        return True
    for value in allowed:
        if abs(value - number) <= 5e-7:
            return True
        if format_number(value).replace(",", "") == format_number(number).replace(",", ""):
            return True
    return False
