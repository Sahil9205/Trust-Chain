"""Rows of the append-only audit log. The store and the hash chain arrive in Phase 3."""

from enum import StrEnum
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

SHA256_HEX = r"^[0-9a-f]{64}$"


class EventType(StrEnum):
    APPLICATION_RECEIVED = "APPLICATION_RECEIVED"
    DECISION_MADE = "DECISION_MADE"
    OUTCOME_RECORDED = "OUTCOME_RECORDED"
    VERIFICATION_RECORDED = "VERIFICATION_RECORDED"
    ATTRIBUTION_COMPUTED = "ATTRIBUTION_COMPUTED"
    PARAMS_UPDATED = "PARAMS_UPDATED"


class Event(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    seq: int = Field(ge=1)
    type: EventType
    payload: dict[str, Any]
    prev_hash: str = Field(pattern=SHA256_HEX)
    hash: str = Field(pattern=SHA256_HEX)
    created_at: AwareDatetime
