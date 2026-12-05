"""Everything about a single decision: receiving the application, deciding it, storing
the trace, reading it back and replaying it.

The audit log is the only state. An application is written to it once
(APPLICATION_RECEIVED), a decision once per application and parameter version
(DECISION_MADE), and both are read from it afterwards.

This module is also where cohort files are opened for deciding. It hands on the
application and the claims only; the ground truth and the outcome in the same file are
dropped here and go no further.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

from app.audit.store import DuplicateEventError, EventStore
from app.engine.pipeline import assemble_trace, run_pipeline, trace_id_for
from app.engine.replay import replay_trace
from app.llm.explain import template_explanation
from app.models.application import Application
from app.models.claim import Claim
from app.models.events import ApplicationReceived, Event, EventType
from app.models.params import Params
from app.models.trace import (
    DecisionLabel,
    DecisionSummary,
    DecisionTrace,
    Integrity,
    ReplayResult,
)
from app.services.bootstrap import active_params, load_params
from app.sim.cohorts import COHORTS, load_cohort


class EngineInput(NamedTuple):
    """Everything the engine may see about an applicant."""

    application: Application
    claims: tuple[Claim, ...]


class ApplicationNotFoundError(LookupError):
    """The application is not in the audit log, or not in the generated cohorts."""


class ApplicationConflictError(ValueError):
    """An application with this id was already received with different content."""


class TraceNotFoundError(LookupError):
    """The audit log holds no decision with this trace id."""


# --- Deciding (no storage) --------------------------------------------------


def decide(application: Application, claims: Sequence[Claim], params: Params) -> DecisionTrace:
    """Decide one application under `params` and return its trace. Nothing is stored."""
    stages = run_pipeline(application, claims, params)
    return assemble_trace(application, params, stages, template_explanation(stages))


# --- Applications -------------------------------------------------------------


def submit_application(
    store: EventStore,
    application: Application,
    claims: Sequence[Claim],
    now: datetime | None = None,
) -> Event:
    """Record an application and its claims as an APPLICATION_RECEIVED event.

    Submitting the same application with the same claims again returns the existing
    event and writes nothing. The same id with different content is refused: the recorded
    evidence of an application is never replaced.
    """
    payload = ApplicationReceived(application=application, claims=tuple(claims)).model_dump(
        mode="json"
    )
    application_id = application.application_id
    existing = store.find(EventType.APPLICATION_RECEIVED, application_id)
    if existing is None:
        try:
            return store.append(EventType.APPLICATION_RECEIVED, payload, now or _utc_now())
        except DuplicateEventError:
            # Another writer recorded it between the lookup and the append.
            existing = store.find(EventType.APPLICATION_RECEIVED, application_id)
            if existing is None:
                raise
    if existing.payload != payload:
        raise ApplicationConflictError(
            f"Application {application_id!r} was already received (event {existing.seq}) "
            "with different content."
        )
    return existing


def load_application(store: EventStore, application_id: str) -> EngineInput:
    """The application and claims as they were recorded."""
    event = store.find(EventType.APPLICATION_RECEIVED, application_id)
    if event is None:
        raise ApplicationNotFoundError(f"No application {application_id!r} in the audit log.")
    received = ApplicationReceived.model_validate(event.payload)
    return EngineInput(received.application, received.claims)


# --- Decisions ----------------------------------------------------------------


def run_decision(
    store: EventStore,
    application_id: str,
    params_version: str | None = None,
    now: datetime | None = None,
) -> DecisionTrace:
    """Decide a recorded application and store the trace as a DECISION_MADE event.

    Decides under the named parameter version, or the active one. The version is always
    read from the log, so every stored decision can be replayed. Deciding the same
    application under the same version again returns the stored trace and writes nothing.
    """
    params = active_params(store) if params_version is None else load_params(store, params_version)
    trace_id = trace_id_for(application_id, params.version)
    existing = store.find(EventType.DECISION_MADE, trace_id)
    if existing is not None:
        return _trace_from_event(existing)

    received = load_application(store, application_id)
    trace = decide(received.application, received.claims, params)
    # The chain position is not known until the event is written, so it is not stored (D6).
    payload = trace.model_dump(mode="json", exclude={"integrity"})
    try:
        event = store.append(EventType.DECISION_MADE, payload, now or _utc_now())
    except DuplicateEventError:
        # Another writer stored the same decision between the lookup and the append.
        stored = store.find(EventType.DECISION_MADE, trace_id)
        if stored is None:
            raise
        event = stored
    return _trace_from_event(event)


def get_trace(store: EventStore, trace_id: str) -> DecisionTrace:
    """A stored trace, with its position in the audit chain attached."""
    event = store.find(EventType.DECISION_MADE, trace_id)
    if event is None:
        raise TraceNotFoundError(f"No decision {trace_id!r} in the audit log.")
    return _trace_from_event(event)


def list_decisions(
    store: EventStore,
    *,
    limit: int = 50,
    offset: int = 0,
    label: DecisionLabel | None = None,
    params_version: str | None = None,
) -> list[DecisionSummary]:
    """Stored decisions, newest first."""
    return store.list_decisions(
        limit=limit, offset=offset, label=label, params_version=params_version
    )


def replay(store: EventStore, trace_id: str) -> ReplayResult:
    """Recompute a stored decision from the application, claims and parameter version
    recorded in the log, and compare.

    The parameter version is the one the trace names. If it is not in the log this raises
    `ParamsNotFoundError`; the active version is never used in its place.
    """
    stored = get_trace(store, trace_id)
    received = load_application(store, stored.application_id)
    params = load_params(store, stored.params_version)
    return replay_trace(received.application, received.claims, params, stored)


# --- Cohort files -------------------------------------------------------------


def load_engine_inputs(cohorts_dir: Path, cohort: str) -> list[EngineInput]:
    """The applications and claims of a cohort, in file order, without truth or outcome."""
    if cohort not in COHORTS:
        raise ValueError(f"unknown cohort {cohort!r}; expected one of {sorted(COHORTS)}")
    records = load_cohort(cohorts_dir / f"{cohort}.jsonl")
    return [EngineInput(record.application, record.claims) for record in records]


def find_engine_input(cohorts_dir: Path, application_id: str) -> EngineInput:
    """The application with this id. Ids start with their cohort's name ("H-0001")."""
    cohort = application_id.split("-", 1)[0]
    if cohort in COHORTS:
        for item in load_engine_inputs(cohorts_dir, cohort):
            if item.application.application_id == application_id:
                return item
    raise ApplicationNotFoundError(
        f"No application {application_id!r} in the generated cohorts {sorted(COHORTS)}."
    )


# --- Internals ----------------------------------------------------------------


def _trace_from_event(event: Event) -> DecisionTrace:
    integrity = Integrity(seq=event.seq, prev_hash=event.prev_hash, hash=event.hash)
    return DecisionTrace.model_validate(
        event.payload | {"integrity": integrity.model_dump(mode="json")}
    )


def _utc_now() -> datetime:
    return datetime.now(UTC)
