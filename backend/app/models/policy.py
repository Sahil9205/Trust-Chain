"""Schema of a policy pack: everything about a decision that is configured, not coded.

A pack is loaded from YAML (`policy_packs/*.yaml`) by `app.domain.base.load_policy_pack` and
embedded whole in every `Params` snapshot, so a past decision can be replayed without the file.
"""

from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.claim import NUMERIC_ATTRIBUTES, Attribute, SourceType

WEIGHT_SUM_TOLERANCE = 1e-9


class _Strict(BaseModel):
    # Unknown keys are errors, so a misspelled setting in the YAML fails instead of being ignored.
    model_config = ConfigDict(frozen=True, extra="forbid")


class Severity(StrEnum):
    HARD = "HARD"  # failing it rejects
    SOFT = "SOFT"  # failing it forbids APPROVE and forces a referral


class Comparison(StrEnum):
    LE = "<="
    GE = ">="


class PolicyRule(_Strict):
    """`feature op threshold` must hold. Features are computed by the domain pack."""

    id: str = Field(min_length=1)
    description: str
    feature: str = Field(min_length=1)
    op: Comparison
    threshold: float = Field(allow_inf_nan=False)
    severity: Severity


class Thresholds(_Strict):
    """Decision thresholds. May be tuned on cohort L, never on cohort H."""

    theta_reject: float = Field(ge=0, le=1)
    theta_approve: float = Field(ge=0, le=1)
    c_min: float = Field(ge=0, le=1)
    ambiguity_margin: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _reject_below_approve(self) -> Self:
        if self.theta_reject >= self.theta_approve:
            raise ValueError("theta_reject must be below theta_approve")
        return self


class ToleranceKind(StrEnum):
    RELATIVE = "relative"  # |a - b| / max(|a|, |b|)
    ABSOLUTE = "absolute"  # |a - b|


class Tolerance(_Strict):
    """How far apart two values of an attribute may be and still agree."""

    kind: ToleranceKind
    value: float = Field(gt=0, allow_inf_nan=False)


class ConfidenceConfig(_Strict):
    """Inputs of the evidence-confidence score."""

    weights: dict[Attribute, float]
    conflict_penalty: float = Field(ge=0, le=1)
    ambiguity_penalty: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _weights_cover_numeric_attributes_and_sum_to_one(self) -> Self:
        # Text attributes (employment_type) are not risk inputs; they only affect confidence
        # through the conflict penalty when the NLI judge finds a contradiction.
        missing = NUMERIC_ATTRIBUTES - set(self.weights)
        if missing:
            raise ValueError(f"confidence weights missing for: {sorted(missing)}")
        extra = set(self.weights) - NUMERIC_ATTRIBUTES
        if extra:
            raise ValueError(
                f"confidence weights are only for numeric attributes, not {sorted(extra)}"
            )
        if any(weight < 0 for weight in self.weights.values()):
            raise ValueError("confidence weights must not be negative")
        if abs(sum(self.weights.values()) - 1) > WEIGHT_SUM_TOLERANCE:
            raise ValueError("confidence weights must sum to 1")
        return self


class RequiredVerification(_Strict):
    """A verification the decision expects. Its absence is recorded and costs confidence."""

    id: str = Field(min_length=1)
    attribute: Attribute
    any_of: list[SourceType] = Field(min_length=1)
    penalty: float = Field(ge=0, le=1)
    why_it_matters: str = Field(min_length=1)


class SourceConfig(_Strict):
    """Which attributes a source type states, and the initial trust placed in it."""

    attributes: list[Attribute] = Field(min_length=1)
    prior_mean: float = Field(gt=0, lt=1)


class RecencyConfig(_Strict):
    """Reliability decays for old observations: mean * exp(-rate * max(0, age - grace) / 365)."""

    applies_to: list[SourceType]
    grace_days: int = Field(ge=0)
    rate_per_year: float = Field(ge=0, allow_inf_nan=False)


class PolicyPack(_Strict):
    pack_id: str = Field(min_length=1)
    domain: str = Field(min_length=1)
    description: str = ""
    rules: list[PolicyRule] = Field(min_length=1)
    thresholds: Thresholds
    tolerances: dict[Attribute, Tolerance]
    confidence: ConfidenceConfig
    required_verification: list[RequiredVerification]
    sources: dict[SourceType, SourceConfig]
    prior_pseudo_counts: float = Field(gt=0, allow_inf_nan=False)
    recency: RecencyConfig

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        for label, ids in (
            ("rule", [rule.id for rule in self.rules]),
            ("required_verification", [item.id for item in self.required_verification]),
        ):
            duplicates = sorted({item for item in ids if ids.count(item) > 1})
            if duplicates:
                raise ValueError(f"duplicate {label} ids: {duplicates}")

        without_tolerance = NUMERIC_ATTRIBUTES - set(self.tolerances)
        if without_tolerance:
            raise ValueError(f"tolerances missing for: {sorted(without_tolerance)}")
        extra_tolerance = set(self.tolerances) - NUMERIC_ATTRIBUTES
        if extra_tolerance:
            raise ValueError(
                f"tolerances are only for numeric attributes, not {sorted(extra_tolerance)}"
            )

        stated = {attribute for source in self.sources.values() for attribute in source.attributes}
        # Numeric attributes must be stated. Text attributes (employment_type) may be omitted
        # so packs stored before Phase 5 still load; the NLI path then stays idle.
        unstated_numeric = NUMERIC_ATTRIBUTES - stated
        if unstated_numeric:
            raise ValueError(f"no source states: {sorted(unstated_numeric)}")
        return self
