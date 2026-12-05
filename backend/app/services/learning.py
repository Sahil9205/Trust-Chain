"""The learning loop around the audit log: outcomes and verifications go in as events,
misses are attributed, and a new parameter version comes out.

This is where ground truth enters the system. The simulator's records (true values and
outcomes) are read here and written to the log as OUTCOME_RECORDED and
VERIFICATION_RECORDED events; `app.learning` then works from those events alone.

Two kinds of verification are kept apart (decision D10):

    RANDOM_AUDIT        a share of the applicants drawn at random, without looking at
                        outcomes. The only input to reliability updates.
    MISS_INVESTIGATION  every confident miss. Used to attribute that miss, nothing else.

The held-out cohort is refused everywhere in this module: nothing may be fitted on it.
"""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, NamedTuple

import numpy as np

from app.audit.store import DuplicateEventError, EventStore
from app.engine.pipeline import trace_id_for
from app.learning.attribution import attribute_miss, is_confident_miss
from app.learning.learn import Audit, LearningResult, ShadowRecord, learn
from app.models.events import (
    AttributionComputed,
    Event,
    EventType,
    OutcomeRecorded,
    ParamsUpdated,
    VerificationRecorded,
    event_key,
)
from app.models.learning import Attribution, VerificationReason
from app.models.params import Params
from app.services.bootstrap import ParamsNotFoundError, load_params, store_params
from app.services.decisions import TraceNotFoundError, get_trace, load_application
from app.sim.cohorts import HELD_OUT_COHORT, CohortRecord, cohort_of

AUDIT_SHARE = 0.30


class HeldOutCohortError(ValueError):
    """Ground truth of the held-out cohort was offered to the learning loop."""


class RecordConflictError(ValueError):
    """An outcome, verification or attribution is already recorded with different content."""


class NothingToLearnError(LookupError):
    """The audit log holds no outcome to learn from."""


class IngestSummary(NamedTuple):
    outcomes: int
    audits: int


class LearningRun(NamedTuple):
    result: LearningResult
    event: Event


# --- Outcomes and the random audit ---------------------------------------------


def select_audit(application_ids: Sequence[str], share: float, seed: int) -> list[str]:
    """The applicants to audit: `share` of them (rounded), drawn without replacement by a
    seeded generator, returned in their original order.

    The draw sees application ids and nothing else, so it cannot depend on outcomes.
    """
    if not 0 <= share <= 1:
        raise ValueError("the audit share must lie between 0 and 1")
    size = round(share * len(application_ids))
    chosen = np.random.default_rng(seed).choice(len(application_ids), size=size, replace=False)
    return [application_ids[index] for index in sorted(int(index) for index in chosen)]


def ingest_outcomes(
    store: EventStore,
    records: Sequence[CohortRecord],
    *,
    audit_seed: int,
    audit_share: float = AUDIT_SHARE,
    params_version: str,
    now: datetime | None = None,
) -> IngestSummary:
    """Record the outcome of every applicant, then audit a random share of them.

    Each outcome is held against the decision made under `params_version`, which must be
    in the log. Recording the same outcome or audit again writes nothing.
    """
    _refuse_held_out(record.application.application_id for record in records)
    moment = now or _utc_now()

    by_id = {record.application.application_id: record for record in records}
    # Checked for every applicant before anything is written, so a cohort that was only
    # partly decided leaves no partial set of outcomes behind.
    trace_ids = {
        application_id: trace_id_for(application_id, params_version) for application_id in by_id
    }
    undecided = [
        application_id
        for application_id, trace_id in trace_ids.items()
        if store.find(EventType.DECISION_MADE, trace_id) is None
    ]
    if undecided:
        raise TraceNotFoundError(
            f"{len(undecided)} applications have no decision under params {params_version} "
            f"(first: {undecided[0]!r}); an outcome can only be recorded for a decided "
            "application."
        )
    for application_id, record in by_id.items():
        outcome = OutcomeRecorded(
            application_id=application_id,
            trace_id=trace_ids[application_id],
            outcome=record.outcome,
        )
        _append_once(store, EventType.OUTCOME_RECORDED, outcome.model_dump(mode="json"), moment)

    audited = select_audit(list(by_id), audit_share, audit_seed)
    for application_id in audited:
        _record_verification(store, by_id[application_id], VerificationReason.RANDOM_AUDIT, moment)
    return IngestSummary(outcomes=len(by_id), audits=len(audited))


# --- Misses ----------------------------------------------------------------------


def investigate_misses(
    store: EventStore, records: Sequence[CohortRecord], now: datetime | None = None
) -> list[Attribution]:
    """Investigate and attribute every confident miss among `records`.

    A miss is judged on the probability recorded in the trace at decision time. For each
    one the applicant's true values are recorded (MISS_INVESTIGATION) and the attribution
    is computed and stored (ATTRIBUTION_COMPUTED). Applicants without a recorded outcome
    are skipped: there is nothing to hold their decision against yet.
    """
    _refuse_held_out(record.application.application_id for record in records)
    moment = now or _utc_now()
    params_by_version: dict[str, Params] = {}

    attributions = []
    for record in records:
        application_id = record.application.application_id
        event = store.find(EventType.OUTCOME_RECORDED, application_id)
        if event is None:
            continue
        outcome = OutcomeRecorded.model_validate(event.payload)
        trace = get_trace(store, outcome.trace_id)
        if not is_confident_miss(trace.stages.calibration.p_cal, outcome.outcome):
            continue

        verification = _record_verification(
            store, record, VerificationReason.MISS_INVESTIGATION, moment
        )
        if trace.params_version not in params_by_version:
            params_by_version[trace.params_version] = load_params(store, trace.params_version)
        attribution = attribute_miss(
            trace, verification.truth, outcome.outcome, params_by_version[trace.params_version]
        )
        payload = AttributionComputed(attribution=attribution).model_dump(mode="json")
        _append_once(store, EventType.ATTRIBUTION_COMPUTED, payload, moment)
        attributions.append(attribution)
    return attributions


def stored_attributions(store: EventStore) -> list[Attribution]:
    """Every attribution in the log, oldest first."""
    return [
        AttributionComputed.model_validate(event.payload).attribution
        for event in store.iter_events(EventType.ATTRIBUTION_COMPUTED)
    ]


# --- Learning ----------------------------------------------------------------------


def load_learning_inputs(
    store: EventStore, audits_after_seq: int = 0
) -> tuple[list[ShadowRecord], list[Audit]]:
    """What a learning step works from, read from the log alone.

    Outcomes: every recorded one, in the order recorded, each with its application and
    claims as they were received. Audits: the RANDOM_AUDIT verifications recorded after
    event `audits_after_seq`; earlier ones are already counted in the reliabilities of
    the version written at that point.
    """
    shadow = []
    for event in store.iter_events(EventType.OUTCOME_RECORDED):
        outcome = OutcomeRecorded.model_validate(event.payload)
        received = load_application(store, outcome.application_id)
        shadow.append(ShadowRecord(received.application, received.claims, outcome.outcome))

    audits = []
    for event in store.iter_events(EventType.VERIFICATION_RECORDED, after_seq=audits_after_seq):
        verification = VerificationRecorded.model_validate(event.payload)
        if verification.reason is VerificationReason.RANDOM_AUDIT:
            audits.append(Audit(verification.application_id, verification.truth))

    _refuse_held_out(record.application.application_id for record in shadow)
    _refuse_held_out(audit.application_id for audit in audits)
    return shadow, audits


def run_learning(store: EventStore, now: datetime | None = None) -> LearningRun:
    """Learn the next parameter version from the log and store it as PARAMS_UPDATED.

    The new version becomes the active one. Decisions already made keep the version they
    were made under.
    """
    parent_event = store.head(EventType.PARAMS_UPDATED)
    if parent_event is None:
        raise ParamsNotFoundError(
            "The audit log holds no parameter version yet. Create version 0 first."
        )
    parent = ParamsUpdated.model_validate(parent_event.payload).params
    shadow, audits = load_learning_inputs(store, audits_after_seq=parent_event.seq)
    if not shadow:
        raise NothingToLearnError("The audit log holds no outcome to learn from.")

    moment = now or _utc_now()
    result = learn(parent, shadow, audits, created_at=moment)
    event = store_params(store, result.params, moment, diff=result.diff)
    return LearningRun(result, event)


# --- Internals -----------------------------------------------------------------------


def _record_verification(
    store: EventStore, record: CohortRecord, reason: VerificationReason, moment: datetime
) -> VerificationRecorded:
    verification = VerificationRecorded(
        application_id=record.application.application_id,
        reason=reason,
        truth=record.truth.values(),
    )
    _append_once(
        store, EventType.VERIFICATION_RECORDED, verification.model_dump(mode="json"), moment
    )
    return verification


def _append_once(
    store: EventStore, event_type: EventType, payload: Mapping[str, Any], moment: datetime
) -> Event:
    """Append the event, or return the one already recorded under the same identifier.
    The same identifier with different content is refused: a recorded outcome, verified
    value or attribution is never replaced."""
    key = event_key(event_type, payload)
    existing = store.find(event_type, key)
    if existing is None:
        try:
            return store.append(event_type, payload, moment)
        except DuplicateEventError:
            # Another writer recorded it between the lookup and the append.
            existing = store.find(event_type, key)
            if existing is None:
                raise
    if existing.payload != dict(payload):
        raise RecordConflictError(
            f"A {event_type.value} event for {key!r} is already recorded (event "
            f"{existing.seq}) with different content."
        )
    return existing


def _refuse_held_out(application_ids: Any) -> None:
    held_out = sorted(
        application_id
        for application_id in application_ids
        if cohort_of(application_id) == HELD_OUT_COHORT
    )
    if held_out:
        raise HeldOutCohortError(
            f"Cohort {HELD_OUT_COHORT} is held out for evaluation; its outcomes and true "
            f"values must not reach the learning loop (first: {held_out[0]!r}, "
            f"{len(held_out)} in all)."
        )


def _utc_now() -> datetime:
    return datetime.now(UTC)
