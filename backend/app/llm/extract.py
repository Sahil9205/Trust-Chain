"""Claim extraction from application notes.

The notes field is untrusted. The model may only return known attributes; every accepted
claim is tagged SELF_DECLARED from `application_notes`. Out-of-range numbers are dropped.
"""

from collections.abc import Sequence
from typing import Any, NamedTuple

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.domain.loan import ATTRIBUTE_UNITS
from app.llm.cache import CachedLLM
from app.llm.client import PURPOSE_EXTRACT
from app.models.application import Application
from app.models.claim import (
    NUMERIC_ATTRIBUTES,
    TEXT_ATTRIBUTES,
    Attribute,
    Claim,
    SourceType,
)

NOTES_SOURCE_ID = "application_notes"

_SYSTEM = (
    "Extract structured claims from applicant notes. "
    "Return only attributes from the allowed list. Do not invent sources or decisions."
)

_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "attribute": {"type": "string"},
                    "value": {},
                    "unit": {"type": "string"},
                    "snippet": {"type": "string"},
                },
                "required": ["attribute", "value", "unit", "snippet"],
            },
        }
    },
    "required": ["claims"],
}

# Range checks for numeric attributes extracted from free text.
_NUMERIC_RANGE: dict[Attribute, tuple[float, float | None]] = {
    Attribute.MONTHLY_INCOME: (0.0, None),  # must be > 0
    Attribute.TENURE_MONTHS: (0.0, None),
    Attribute.BUREAU_SCORE: (300.0, 900.0),
    Attribute.EXISTING_EMI: (0.0, None),
}


class ExtractedClaimDraft(BaseModel):
    model_config = ConfigDict(extra="ignore")

    attribute: str
    value: float | str | int
    unit: str = ""
    snippet: str = Field(min_length=1)


class ExtractResult(NamedTuple):
    claims: tuple[Claim, ...]
    dropped: int


def extract_claims(application: Application, llm: CachedLLM) -> ExtractResult:
    """Notes → validated SELF_DECLARED claims, or an empty result when there are no notes.

    Records one cache ref on `llm` when notes are present. The caller collects refs via
    `llm.take_calls()` after all LLM steps for the decision.
    """
    if not application.notes or not application.notes.strip():
        return ExtractResult((), 0)

    prompt = (
        f"application_id: {application.application_id}\n"
        f"allowed_attributes: {', '.join(attribute.value for attribute in Attribute)}\n"
        f"notes:\n{application.notes.strip()}\n"
    )
    raw = llm.complete(PURPOSE_EXTRACT, _SYSTEM, prompt, _SCHEMA)
    drafts = raw.get("claims", [])
    if not isinstance(drafts, list):
        drafts = []

    accepted: list[Claim] = []
    dropped = 0
    seen_attributes: set[Attribute] = set()
    for item in drafts:
        claim, reject = _to_claim(application, item)
        if reject or claim is None:
            dropped += 1
            continue
        if claim.attribute in seen_attributes:
            dropped += 1
            continue
        seen_attributes.add(claim.attribute)
        accepted.append(claim)

    return ExtractResult(tuple(accepted), dropped)


def merge_claims(source_claims: Sequence[Claim], extracted: Sequence[Claim]) -> tuple[Claim, ...]:
    """Source claims first, then extracted claims whose (source_id, attribute) is new."""
    keys = {(claim.source_id, claim.attribute) for claim in source_claims}
    merged = list(source_claims)
    for claim in extracted:
        key = (claim.source_id, claim.attribute)
        if key in keys:
            continue
        keys.add(key)
        merged.append(claim)
    return tuple(merged)


def _to_claim(application: Application, item: object) -> tuple[Claim | None, bool]:
    """Build one claim, or `(None, True)` when the draft is dropped."""
    try:
        draft = ExtractedClaimDraft.model_validate(item)
        attribute = Attribute(draft.attribute)
    except (ValidationError, ValueError, TypeError):
        return None, True

    snippet = draft.snippet.strip()[:200] or "notes"
    if attribute in TEXT_ATTRIBUTES:
        text = str(draft.value).strip()
        if not text:
            return None, True
        return (
            Claim.create(
                application_id=application.application_id,
                attribute=attribute,
                text_value=text,
                unit=ATTRIBUTE_UNITS[attribute],
                source_id=NOTES_SOURCE_ID,
                source_type=SourceType.SELF_DECLARED,
                observed_at=application.as_of,
                raw_ref=snippet,
            ),
            False,
        )

    if attribute not in NUMERIC_ATTRIBUTES:
        return None, True
    try:
        number = float(draft.value)
    except (TypeError, ValueError):
        return None, True
    if not _in_range(attribute, number):
        return None, True
    return (
        Claim.create(
            application_id=application.application_id,
            attribute=attribute,
            value=number,
            unit=ATTRIBUTE_UNITS[attribute],
            source_id=NOTES_SOURCE_ID,
            source_type=SourceType.SELF_DECLARED,
            observed_at=application.as_of,
            raw_ref=snippet,
        ),
        False,
    )


def _in_range(attribute: Attribute, value: float) -> bool:
    low, high = _NUMERIC_RANGE[attribute]
    if attribute is Attribute.MONTHLY_INCOME:
        return value > low
    if high is None:
        return value >= low
    return low <= value <= high
