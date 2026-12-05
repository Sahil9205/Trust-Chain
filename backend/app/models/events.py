"""Rows of the append-only audit log, and the payloads the system writes into them.

An event is a typed JSON payload plus its place in the hash chain. The chain rules are in
`app.audit.chain`; the storage is in `app.audit.store`.
"""

from collections.abc import Mapping
from enum import StrEnum
from typing import Any, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.models.application import Application
from app.models.claim import Attribute, Claim
from app.models.learning import Attribution, Outcome, ParamsDiff, VerificationReason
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
    """Payload of PARAMS_UPDATED: one complete parameter version, including version 0.
    A learned version also carries what the learning step changed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    params: Params
    diff: ParamsDiff | None = None

    @model_validator(mode="after")
    def _diff_describes_these_params(self) -> Self:
        if self.diff is not None and (self.diff.version, self.diff.parent_version) != (
            self.params.version,
            self.params.parent_version,
        ):
            raise ValueError(
                f"the diff is for {self.diff.parent_version} -> {self.diff.version}, not for "
                f"{self.params.parent_version} -> {self.params.version}"
            )
        return self


class OutcomeRecorded(BaseModel):
    """Payload of OUTCOME_RECORDED: what happened to a loan, and the decision it is
    held against."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    application_id: str = Field(min_length=1)
    trace_id: str = Field(min_length=1)
    outcome: Outcome


class VerificationRecorded(BaseModel):
    """Payload of VERIFICATION_RECORDED: the true attribute values of one applicant, as
    established by a verification, and why that verification was ordered."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    application_id: str = Field(min_length=1)
    reason: VerificationReason
    truth: dict[Attribute, float] = Field(min_length=1)


class AttributionComputed(BaseModel):
    """Payload of ATTRIBUTION_COMPUTED: why one decision was a miss."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    attribution: Attribution


# Where in its payload each event type carries the identifier it is looked up by; several
# paths are joined with "|". At most one event of a type may exist per identifier: an
# application is received once, a parameter version is written once, an application is
# decided once per version, has one outcome, is verified once per reason, and a decision
# is attributed once.
_KEY_PATHS: dict[EventType, tuple[tuple[str, ...], ...]] = {
    EventType.APPLICATION_RECEIVED: (("application", "application_id"),),
    EventType.PARAMS_UPDATED: (("params", "version"),),
    EventType.DECISION_MADE: (("trace_id",),),
    EventType.OUTCOME_RECORDED: (("application_id",),),
    EventType.VERIFICATION_RECORDED: (("application_id",), ("reason",)),
    EventType.ATTRIBUTION_COMPUTED: (("attribution", "trace_id"),),
}
KEY_SEPARATOR = "|"


def event_key(event_type: EventType, payload: Mapping[str, Any]) -> str:
    """The identifier an event is looked up by.

    Raises `ValueError` when the payload does not contain it.
    """
    return KEY_SEPARATOR.join(
        _key_part(event_type, path, payload) for path in _KEY_PATHS[EventType(event_type)]
    )


def verification_key(application_id: str, reason: VerificationReason) -> str:
    """The identifier of a VERIFICATION_RECORDED event."""
    return f"{application_id}{KEY_SEPARATOR}{reason.value}"


def _key_part(event_type: EventType, path: tuple[str, ...], payload: Mapping[str, Any]) -> str:
    name = ".".join(path)
    value: Any = payload
    for step in path:
        if not isinstance(value, Mapping) or step not in value:
            raise ValueError(f"{event_type.value} payload has no {name}")
        value = value[step]
    if not isinstance(value, str) or not value or KEY_SEPARATOR in value:
        raise ValueError(f"{event_type.value} payload has an invalid {name}: {value!r}")
    return value
