"""Rows of the append-only audit log, and the payloads the system writes into them.

An event is a typed JSON payload plus its place in the hash chain. The chain rules are in
`app.audit.chain`; the storage is in `app.audit.store`.
"""

from collections.abc import Mapping
from enum import StrEnum
from typing import Any, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.models.application import Application
from app.models.claim import Claim
from app.models.params import Params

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

    # Assigned by the store: 1, 2, 3, ... with no gaps.
    seq: int = Field(ge=1)
    type: EventType
    payload: dict[str, Any]
    # The hash of the event before this one (64 zeros for the first event).
    prev_hash: str = Field(pattern=SHA256_HEX)
    # Covers prev_hash, seq, type, created_at and the payload.
    hash: str = Field(pattern=SHA256_HEX)
    # Stamped by the service that wrote the event.
    created_at: AwareDatetime


class ApplicationReceived(BaseModel):
    """Payload of APPLICATION_RECEIVED: the application and every claim collected for it.
    This is the complete input of a decision, which is what makes replay possible."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    application: Application
    claims: tuple[Claim, ...]

    @model_validator(mode="after")
    def _claims_belong_to_the_application(self) -> Self:
        application_id = self.application.application_id
        foreign = sorted(
            claim.id for claim in self.claims if claim.application_id != application_id
        )
        if foreign:
            raise ValueError(f"claims {foreign} do not belong to application {application_id!r}")
        ids = [claim.id for claim in self.claims]
        if len(set(ids)) != len(ids):
            raise ValueError("a source may state an attribute only once per application")
        return self


class ParamsUpdated(BaseModel):
    """Payload of PARAMS_UPDATED: one complete parameter version, including version 0."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    params: Params


# Where in its payload each event type carries the identifier it is looked up by. At most
# one event of a type may exist per identifier: an application is received once, a
# parameter version is written once, an application is decided once per version.
_KEY_PATHS: dict[EventType, tuple[str, ...]] = {
    EventType.APPLICATION_RECEIVED: ("application", "application_id"),
    EventType.PARAMS_UPDATED: ("params", "version"),
    EventType.DECISION_MADE: ("trace_id",),
}


def event_key(event_type: EventType, payload: Mapping[str, Any]) -> str | None:
    """The identifier an event is looked up by, or None for a type that has none.

    Raises `ValueError` when the payload of a keyed type does not contain its identifier.
    """
    path = _KEY_PATHS.get(event_type)
    if path is None:
        return None
    value: Any = payload
    for name in path:
        if not isinstance(value, Mapping) or name not in value:
            raise ValueError(f"{event_type.value} payload has no {'.'.join(path)}")
        value = value[name]
    if not isinstance(value, str) or not value:
        raise ValueError(f"{event_type.value} payload has an invalid {'.'.join(path)}: {value!r}")
    return value
