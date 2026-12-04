"""Params: one immutable, versioned snapshot of everything that can change a decision."""

from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.models.artifacts import CalibrationArtifact, RiskModelArtifact
from app.models.claim import Attribute, SourceType
from app.models.evidence import Reliability
from app.models.policy import PolicyPack, Thresholds


class Params(BaseModel):
    """Every decision records the version it used, and replay loads exactly that snapshot."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: str = Field(pattern=r"^v\d+$")
    parent_version: str | None = None
    created_at: AwareDatetime
    reliabilities: tuple[Reliability, ...]
    risk_model: RiskModelArtifact
    calibration: CalibrationArtifact
    # Start as the pack's thresholds; a learned version may carry tuned ones.
    thresholds: Thresholds
    # The whole pack, not a file path: replay must not depend on the YAML on disk.
    policy_pack: PolicyPack

    @model_validator(mode="after")
    def _one_reliability_per_source_and_attribute(self) -> Self:
        keys = [(item.source_type, item.attribute) for item in self.reliabilities]
        duplicates = sorted({key for key in keys if keys.count(key) > 1})
        if duplicates:
            raise ValueError(f"more than one reliability for: {duplicates}")
        return self

    def reliability_for(self, source_type: SourceType, attribute: Attribute) -> Reliability:
        for item in self.reliabilities:
            if item.source_type == source_type and item.attribute == attribute:
                return item
        raise KeyError(
            f"params {self.version} has no reliability for {source_type.value}/{attribute.value}"
        )
