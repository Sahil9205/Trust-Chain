"""Claims: one statement about one attribute of an application, made by one source."""

import hashlib
from datetime import datetime
from enum import StrEnum
from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class SourceType(StrEnum):
    SELF_DECLARED = "SELF_DECLARED"
    SALARY_SLIP = "SALARY_SLIP"
    ITR = "ITR"
    EMPLOYER_VERIFICATION = "EMPLOYER_VERIFICATION"
    BUREAU_API = "BUREAU_API"


class Attribute(StrEnum):
    MONTHLY_INCOME = "monthly_income"
    TENURE_MONTHS = "tenure_months"
    BUREAU_SCORE = "bureau_score"
    EXISTING_EMI = "existing_emi"
    # Free text (D19). Appears in the evidence graph and can lower confidence; never a
    # risk-model or policy input.
    EMPLOYMENT_TYPE = "employment_type"


# Attributes whose claims carry a number. Policy tolerances, confidence weights and the
# risk model cover only these. Text attributes are compared by the NLI judge instead.
NUMERIC_ATTRIBUTES: frozenset[Attribute] = frozenset(
    {
        Attribute.MONTHLY_INCOME,
        Attribute.TENURE_MONTHS,
        Attribute.BUREAU_SCORE,
        Attribute.EXISTING_EMI,
    }
)
TEXT_ATTRIBUTES: frozenset[Attribute] = frozenset({Attribute.EMPLOYMENT_TYPE})


def make_claim_id(application_id: str, source_id: str, attribute: Attribute | str) -> str:
    """Deterministic id: the same source stating the same attribute always gets the same id.

    The value is deliberately not part of the id, so replaying a decision reproduces the ids.
    An attribute name that is not an `Attribute` raises `ValueError`.
    """
    name = Attribute(attribute).value
    digest = hashlib.sha256(f"{application_id}|{source_id}|{name}".encode()).hexdigest()
    return f"clm_{digest[:12]}"


class Claim(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    application_id: str = Field(min_length=1)
    attribute: Attribute
    # Exactly one of these is set, matching the attribute: a number for numeric attributes,
    # free text for text attributes (employment_type).
    value: float | None = Field(default=None, allow_inf_nan=False)
    text_value: str | None = Field(default=None, min_length=1)
    unit: str
    # Which concrete source made the statement, for example "salary_slip" or "bureau_api".
    source_id: str = Field(min_length=1)
    source_type: SourceType
    observed_at: AwareDatetime
    # Pointer or snippet identifying where the value came from.
    raw_ref: str

    @model_validator(mode="after")
    def _value_matches_attribute_and_id(self) -> Self:
        if self.attribute in TEXT_ATTRIBUTES:
            if self.text_value is None:
                raise ValueError(f"{self.attribute.value} claims need text_value")
            if self.value is not None:
                raise ValueError(f"{self.attribute.value} claims must not carry a numeric value")
        else:
            if self.value is None:
                raise ValueError(f"{self.attribute.value} claims need a numeric value")
            if self.value < 0:
                raise ValueError("numeric claim values must not be negative")
            if self.text_value is not None:
                raise ValueError(f"{self.attribute.value} claims must not carry text_value")

        expected = make_claim_id(self.application_id, self.source_id, self.attribute)
        if self.id != expected:
            raise ValueError(f"claim id {self.id!r} does not match its content ({expected!r})")
        return self

    @property
    def is_text(self) -> bool:
        return self.attribute in TEXT_ATTRIBUTES

    @property
    def numeric_value(self) -> float:
        """The number this claim states. Raises when the claim is a text claim."""
        if self.value is None:
            raise TypeError(f"claim {self.id} is text ({self.attribute.value}), not numeric")
        return self.value

    @classmethod
    def create(
        cls,
        *,
        application_id: str,
        attribute: Attribute,
        unit: str,
        source_id: str,
        source_type: SourceType,
        observed_at: datetime,
        raw_ref: str,
        value: float | None = None,
        text_value: str | None = None,
    ) -> Self:
        """Build a claim with its id derived from its content."""
        return cls(
            id=make_claim_id(application_id, source_id, attribute),
            application_id=application_id,
            attribute=attribute,
            value=value,
            text_value=text_value,
            unit=unit,
            source_id=source_id,
            source_type=source_type,
            observed_at=observed_at,
            raw_ref=raw_ref,
        )
