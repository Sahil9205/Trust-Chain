"""Natural-language contradiction judgment for text claims.

Only `employment_type` is judged (D19): the applicant's notes statement against the
employer verification. The label is SUPPORT, CONTRADICT or NEUTRAL.
"""

from collections.abc import Sequence
from enum import StrEnum
from typing import Any, NamedTuple

from pydantic import BaseModel, ConfigDict, ValidationError

from app.llm.cache import CachedLLM
from app.llm.client import PURPOSE_NLI
from app.llm.extract import NOTES_SOURCE_ID
from app.models.claim import Attribute, Claim, SourceType

_SYSTEM = (
    "Judge whether two short statements about employment type support, contradict, "
    "or are neutral to each other. Reply with one of SUPPORT, CONTRADICT, NEUTRAL "
    "and a one-line rationale. Do not decide a loan."
)

_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "label": {"type": "string", "enum": ["SUPPORT", "CONTRADICT", "NEUTRAL"]},
        "rationale": {"type": "string"},
    },
    "required": ["label", "rationale"],
}


class NliLabel(StrEnum):
    SUPPORT = "SUPPORT"
    CONTRADICT = "CONTRADICT"
    NEUTRAL = "NEUTRAL"


class NliJudgment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    label: NliLabel
    rationale: str


class NliResult(NamedTuple):
    """Judgments as `(claim_id_a, claim_id_b, label)` ready for the evidence graph."""

    judgments: tuple[tuple[str, str, str], ...]


def judge_employment(claims: Sequence[Claim], llm: CachedLLM) -> NliResult:
    """Compare notes employment_type with the employer verification, when both exist."""
    notes = _first(
        claim
        for claim in claims
        if claim.attribute is Attribute.EMPLOYMENT_TYPE
        and claim.source_id == NOTES_SOURCE_ID
        and claim.is_text
    )
    employer = _first(
        claim
        for claim in claims
        if claim.attribute is Attribute.EMPLOYMENT_TYPE
        and claim.source_type is SourceType.EMPLOYER_VERIFICATION
        and claim.is_text
    )
    if notes is None or employer is None:
        return NliResult(())

    prompt = (
        f"attribute: employment_type\nclaim_a: {notes.text_value}\nclaim_b: {employer.text_value}\n"
    )
    raw = llm.complete(PURPOSE_NLI, _SYSTEM, prompt, _SCHEMA)
    try:
        judgment = NliJudgment.model_validate(raw)
    except ValidationError:
        judgment = NliJudgment(label=NliLabel.NEUTRAL, rationale="Invalid model response.")
    return NliResult(((notes.id, employer.id, judgment.label.value),))


def _first(claims: object) -> Claim | None:
    for claim in claims:  # type: ignore[attr-defined]
        return claim
    return None
