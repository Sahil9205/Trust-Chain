"""What the learning loop records and produces: an outcome, the reason a verification was
ordered, the attribution of a miss, and how a parameter version differs from its parent.

These are plain records. The code that computes them is in `app.learning`.
"""

from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.claim import Attribute, SourceType
from app.models.trace import Probability


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Outcome(StrEnum):
    REPAID = "REPAID"
    DEFAULTED = "DEFAULTED"


class VerificationReason(StrEnum):
    # Drawn at random, without looking at the outcome. The only verifications that update
    # source reliabilities, because a sample chosen by outcome would bias them.
    RANDOM_AUDIT = "RANDOM_AUDIT"
    # Ordered because the decision was a confident miss. Used to attribute that miss, and
    # never to update reliabilities.
    MISS_INVESTIGATION = "MISS_INVESTIGATION"


class AttributionClass(StrEnum):
    # The decision would have been about the same with perfect information.
    IRREDUCIBLE_RISK = "IRREDUCIBLE_RISK"
    # The culprit value was only self-declared; nothing verified it.
    MISSING_VERIFICATION = "MISSING_VERIFICATION"
    # Sources contradicted each other and one that lost was right.
    CONFLICT_MISRESOLVED = "CONFLICT_MISRESOLVED"
    # A source that is normally accurate was wrong this time.
    STALE_OR_NOISY_SOURCE = "STALE_OR_NOISY_SOURCE"
    # The value came from a source that should not have been trusted this far.
    UNRELIABLE_SOURCE_USED = "UNRELIABLE_SOURCE_USED"


class AttributeDelta(_Record):
    """What the probability would have been had one attribute been known exactly."""

    attribute: Attribute
    resolved_value: float
    true_value: float
    # Calibrated P(repay) with this one attribute replaced by its true value.
    p_substituted: Probability
    # p_substituted - p_used. Negative: the value the decision used made the applicant
    # look safer than they were.
    delta_p: float


class Attribution(_Record):
    """Why a decision that turned out wrong was wrong, as far as the evidence can tell."""

    trace_id: str
    application_id: str
    params_version: str
    outcome: Outcome
    # The calibrated P(repay) recorded in the trace.
    p_used: Probability
    # The same model and parameters on the true value of every attribute.
    p_oracle: Probability
    attribution_class: AttributionClass
    # The attribute whose error moved the probability most. None for IRREDUCIBLE_RISK.
    culprit_attribute: Attribute | None = None
    # The claim the engine resolved that attribute to, and the kind of source it came from.
    culprit_claim_id: str | None = None
    culprit_source_type: SourceType | None = None
    # Every claim made about the culprit attribute, in evidence order.
    claim_ids: tuple[str, ...] = ()
    deltas: tuple[AttributeDelta, ...]

    @model_validator(mode="after")
    def _culprit_matches_class(self) -> Self:
        culprit = (self.culprit_attribute, self.culprit_claim_id, self.culprit_source_type)
        if self.attribution_class is AttributionClass.IRREDUCIBLE_RISK:
            if any(value is not None for value in culprit) or self.claim_ids:
                raise ValueError("an irreducible miss has no culprit")
        elif any(value is None for value in culprit) or not self.claim_ids:
            raise ValueError(f"{self.attribution_class.value} needs a culprit attribute and claim")
        return self


class ReliabilityChange(_Record):
    """One source reliability before and after a learning step."""

    source_type: SourceType
    attribute: Attribute
    # Audited claims found within tolerance of the truth, and found outside it.
    correct: int = Field(ge=0)
    wrong: int = Field(ge=0)
    alpha_before: float
    beta_before: float
    alpha_after: float
    beta_after: float
    mean_before: Probability
    mean_after: Probability


class ParamsDiff(_Record):
    """What a learning step changed, stored next to the new parameter version."""

    version: str
    parent_version: str
    # How many outcomes and how many random audits the step learned from.
    outcomes_used: int = Field(ge=0)
    audits_used: int = Field(ge=0)
    reliabilities: tuple[ReliabilityChange, ...]
    calibration_before: str
    calibration_after: str
    # Outcomes the calibration was fitted on (0 when it stayed the identity).
    calibration_outcomes: int = Field(ge=0)
    # Why the calibration was not fitted, when it was not.
    calibration_note: str | None = None
