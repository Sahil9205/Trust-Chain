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
    value: float = Field(ge=0, allow_inf_nan=False)
    unit: str
    # Which concrete source made the statement, for example "salary_slip" or "bureau_api".
    source_id: str = Field(min_length=1)
    source_type: SourceType
    observed_at: AwareDatetime
    # Pointer or snippet identifying where the value came from.
    raw_ref: str

    @model_validator(mode="after")
    def _id_matches_content(self) -> Self:
        expected = make_claim_id(self.application_id, self.source_id, self.attribute)
        if self.id != expected:
            raise ValueError(f"claim id {self.id!r} does not match its content ({expected!r})")
        return self

    @classmethod
    def create(
        cls,
        *,
        application_id: str,
        attribute: Attribute,
        value: float,
        unit: str,
        source_id: str,
        source_type: SourceType,
        observed_at: datetime,
        raw_ref: str,
    ) -> Self:
        """Build a claim with its id derived from its content."""
        return cls(
            id=make_claim_id(application_id, source_id, attribute),
            application_id=application_id,
            attribute=attribute,
            value=value,
            unit=unit,
            source_id=source_id,
            source_type=source_type,
            observed_at=observed_at,
            raw_ref=raw_ref,
        )
