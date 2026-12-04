"""The loan application form: the trusted inputs of a decision."""

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

MIN_TENOR_MONTHS = 12
MAX_TENOR_MONTHS = 60
DEFAULT_ANNUAL_RATE = 0.14


class Application(BaseModel):
    """What the applicant asks for. Carries no ground truth and no outcome."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # Restricted to URL-safe characters: the id appears in API paths and is hashed into claim
    # and trace ids with "|" as the separator.
    application_id: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    requested_amount: float = Field(gt=0, allow_inf_nan=False, description="INR")
    tenor_months: int = Field(ge=MIN_TENOR_MONTHS, le=MAX_TENOR_MONTHS)
    annual_rate: float = Field(
        default=DEFAULT_ANNUAL_RATE, ge=0, le=1, description="Fraction per year: 0.14 means 14%."
    )
    # The decision's reference time. Engine stages never read the clock; they use this.
    as_of: AwareDatetime
    # Free text from the applicant. Untrusted: only the LLM claim extractor reads it.
    notes: str | None = None
