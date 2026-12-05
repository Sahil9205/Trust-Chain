"""Everything about a single decision: receiving the application, deciding it, storing
the trace, reading it back and replaying it.

The audit log is the only state. An application is written to it once
(APPLICATION_RECEIVED), a decision once per application and parameter version
(DECISION_MADE), and both are read from it afterwards.

This module is also where cohort files are opened for deciding. It hands on the
application and the claims only; the ground truth and the outcome in the same file are
dropped here and go no further.
"""

from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

from pydantic import BaseModel, ConfigDict, Field

from app.audit.store import DuplicateEventError, EventStore, SqliteEventStore
from app.config import Settings, get_settings
from app.engine.counterfactual import CounterfactualResult, find_counterfactuals
from app.engine.pipeline import assemble_trace, run_pipeline, trace_id_for
from app.engine.replay import replay_trace
from app.llm.cache import CachedLLM, LLMCache, MemoryLLMCache, StoreLLMCache
from app.llm.client import DisabledLLM, LLMClient, MockLLM, get_llm_client
from app.llm.explain import explain_decision
from app.llm.extract import extract_claims, merge_claims
from app.llm.nli import judge_employment
from app.models.application import Application
from app.models.claim import Claim
from app.models.events import (
    ApplicationReceived,
    AttributionComputed,
    Event,
    EventType,
    OutcomeRecorded,
    VerificationRecorded,
)
from app.models.learning import Attribution, Outcome, VerificationReason
from app.models.params import Params
from app.models.trace import (
    DecisionLabel,
    DecisionSummary,
    DecisionTrace,
    Integrity,
    ReplayDifference,
    ReplayResult,
)
from app.services.bootstrap import active_params, ensure_v0, load_params
from app.sim.cohorts import COHORTS, cohort_of, load_cohort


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


def decide(
    application: Application,
    claims: Sequence[Claim],
    params: Params,
    *,
    llm: LLMClient | None = None,
    cache: LLMCache | None = None,
) -> DecisionTrace:
    """Decide one application under `params` and return its trace. Nothing is stored.

    Extraction and NLI run before the graph; the explanation runs after (D23). With no
    notes and no employment-type pair the only model call is the explanation.
    """
    cached = CachedLLM(llm or MockLLM(), cache or MemoryLLMCache())
    extracted, _dropped = extract_claims(application, cached)
    all_claims = merge_claims(claims, extracted)
    nli = judge_employment(all_claims, cached)
    stages = run_pipeline(application, all_claims, params, nli_judgments=nli.judgments)
    explanation = explain_decision(stages, cached)
    return assemble_trace(application, params, stages, explanation, llm_calls=cached.take_calls())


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
    evidence of an application is never replaced. Extracted notes claims are not stored
    here; they are rebuilt from the LLM cache on decide and on replay.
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
    *,
    llm: LLMClient | None = None,
) -> DecisionTrace:
    """Decide a recorded application and store the trace as a DECISION_MADE event.

    Decides under the named parameter version, or the active one. The version is always
    read from the log, so every stored decision can be replayed. Deciding the same
    application under the same version again returns the stored trace and writes nothing.
    LLM responses are written to the store's `llm_cache` table when the store supports it.
    """
    params = active_params(store) if params_version is None else load_params(store, params_version)
    trace_id = trace_id_for(application_id, params.version)
    existing = store.find(EventType.DECISION_MADE, trace_id)
    if existing is not None:
        return _trace_from_event(existing)

    received = load_application(store, application_id)
    cache: LLMCache
    client: LLMClient
    if isinstance(store, SqliteEventStore):
        cache = StoreLLMCache(store)
        client = llm or get_llm_client(get_settings())
    else:
        cache = MemoryLLMCache()
        client = llm or MockLLM()
    trace = decide(received.application, received.claims, params, llm=client, cache=cache)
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


class DecisionListItem(BaseModel):
    """One row of `GET /api/decisions` (API shape from the phase contract)."""

    model_config = ConfigDict(frozen=True)

    trace_id: str
    application_id: str
    label: DecisionLabel
    p_cal: float | None
    evidence_confidence: float
    has_conflict: bool
    has_missing: bool
    ambiguous: bool
    params_version: str


class DecisionListPage(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: tuple[DecisionListItem, ...]
    total: int = Field(ge=0)


class DecisionDetail(BaseModel):
    model_config = ConfigDict(frozen=True)

    trace: DecisionTrace
    outcome: Outcome | None
    verification: dict[str, Any] | None
    attribution: Attribution | None


class CohortRunResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    decided: int = Field(ge=0)
    by_label: dict[str, int]


def list_decisions_page(
    store: EventStore,
    *,
    limit: int = 50,
    offset: int = 0,
    label: DecisionLabel | None = None,
    conflict: bool | None = None,
    low_confidence: bool | None = None,
    cohort: str | None = None,
    params_version: str | None = None,
    q: str | None = None,
) -> DecisionListPage:
    """Filter and paginate stored decisions for the API list endpoint."""
    if limit < 1 or limit > 200:
        raise ValueError("limit must be between 1 and 200")
    if offset < 0:
        raise ValueError("offset must not be negative")

    # Pull a wide window then filter in memory (demo-sized logs).
    summaries = store.list_decisions(
        limit=10_000, offset=0, label=label, params_version=params_version
    )
    c_min_by_version: dict[str, float] = {}
    filtered: list[DecisionSummary] = []
    needle = q.strip().lower() if q else None
    for summary in summaries:
        if conflict is True and summary.conflicts == 0:
            continue
        if conflict is False and summary.conflicts > 0:
            continue
        if low_confidence is not None:
            if summary.params_version not in c_min_by_version:
                try:
                    c_min_by_version[summary.params_version] = load_params(
                        store, summary.params_version
                    ).thresholds.c_min
                except Exception:
                    c_min_by_version[summary.params_version] = 0.60
            is_low = summary.confidence < c_min_by_version[summary.params_version]
            if low_confidence and not is_low:
                continue
            if not low_confidence and is_low:
                continue
        if cohort is not None and cohort_of(summary.application_id) != cohort:
            continue
        if (
            needle
            and needle not in summary.application_id.lower()
            and needle not in summary.trace_id
        ):
            continue
        filtered.append(summary)

    page = filtered[offset : offset + limit]
    items = tuple(
        DecisionListItem(
            trace_id=item.trace_id,
            application_id=item.application_id,
            label=item.label,
            p_cal=item.p_cal,
            evidence_confidence=item.confidence,
            has_conflict=item.conflicts > 0,
            has_missing=item.missing > 0,
            ambiguous=item.ambiguous,
            params_version=item.params_version,
        )
        for item in page
    )
    return DecisionListPage(items=items, total=len(filtered))


def get_decision_detail(store: EventStore, trace_id: str) -> DecisionDetail:
    """Trace plus linked outcome, verification and attribution when they exist (D18)."""
    trace = get_trace(store, trace_id)
    outcome_event = store.find(EventType.OUTCOME_RECORDED, trace.application_id)
    outcome = (
        OutcomeRecorded.model_validate(outcome_event.payload).outcome
        if outcome_event is not None
        else None
    )
    verification_payload = None
    for reason in VerificationReason:
        key = f"{trace.application_id}|{reason.value}"
        event = store.find(EventType.VERIFICATION_RECORDED, key)
        if event is not None:
            verification_payload = VerificationRecorded.model_validate(event.payload).model_dump(
                mode="json"
            )
            break
    attribution_event = store.find(EventType.ATTRIBUTION_COMPUTED, trace_id)
    attribution = (
        AttributionComputed.model_validate(attribution_event.payload).attribution
        if attribution_event is not None
        else None
    )
    return DecisionDetail(
        trace=trace,
        outcome=outcome,
        verification=verification_payload,
        attribution=attribution,
    )


def run_cohort_decisions(
    store: EventStore,
    settings: Settings,
    cohort: str,
    params_version: str | None = None,
    *,
    llm: LLMClient | None = None,
    now: datetime | None = None,
) -> CohortRunResult:
    """Submit and decide every applicant of a generated cohort under one params version."""
    ensure_v0(store, settings, now=now)
    inputs = load_engine_inputs(settings.cohorts_dir, cohort)
    moment = now or _utc_now()
    labels: list[DecisionLabel] = []
    for item in inputs:
        submit_application(store, item.application, item.claims, now=moment)
        trace = run_decision(
            store,
            item.application.application_id,
            params_version=params_version,
            now=moment,
            llm=llm,
        )
        labels.append(trace.stages.decision.label)
    counts = Counter(label.value for label in labels)
    return CohortRunResult(decided=len(labels), by_label=dict(counts))


def counterfactuals_for_trace(store: EventStore, trace_id: str) -> CounterfactualResult:
    """Counterfactual search for a stored decision under the params it used."""
    trace = get_trace(store, trace_id)
    params = load_params(store, trace.params_version)
    return find_counterfactuals(trace, params)


def replay(store: EventStore, trace_id: str, *, llm: LLMClient | None = None) -> ReplayResult:
    """Recompute a stored decision from the application, claims and parameter version
    recorded in the log, and compare.

    The parameter version is the one the trace names. If it is not in the log this raises
    `ParamsNotFoundError`; the active version is never used in its place. Extraction and
    NLI are read from the LLM cache by the ids in the trace; a missing or tampered entry
    is a replay failure. The provider defaults to disabled so a cache miss cannot hide.
    """
    stored = get_trace(store, trace_id)
    received = load_application(store, stored.application_id)
    params = load_params(store, stored.params_version)

    cache_diff: list[ReplayDifference] = []
    claims = received.claims
    judgments: tuple[tuple[str, str, str], ...] = ()
    if isinstance(store, SqliteEventStore) and stored.stages.llm_calls:
        cache = StoreLLMCache(store)
        cache_diff.extend(_llm_cache_differences(stored, cache))
        try:
            # Cache ids include the model name; reuse the one that wrote the entries.
            model_name = "mock"
            for ref in stored.stages.llm_calls:
                entry = cache.get(ref.cache_id)
                if entry is not None:
                    model_name = entry.model
                    break
            provider = llm or DisabledLLM(model_name=model_name)
            cached = CachedLLM(provider, cache)
            extracted, _dropped = extract_claims(received.application, cached)
            claims = merge_claims(received.claims, extracted)
            judgments = judge_employment(claims, cached).judgments
        except Exception as error:
            cache_diff.append(
                ReplayDifference(
                    stage="llm_cache",
                    path="rebuild",
                    stored="ok",
                    replayed=str(error),
                )
            )

    result = replay_trace(received.application, claims, params, stored, nli_judgments=judgments)
    if not cache_diff:
        return result
    diff = tuple(cache_diff) + result.diff
    return result.model_copy(update={"match": False, "diff": diff})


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


def _llm_cache_differences(stored: DecisionTrace, cache: LLMCache) -> list[ReplayDifference]:
    found: list[ReplayDifference] = []
    for ref in stored.stages.llm_calls:
        entry = cache.get(ref.cache_id)
        if entry is None:
            found.append(
                ReplayDifference(
                    stage="llm_cache",
                    path=ref.cache_id,
                    stored=ref.response_hash,
                    replayed=None,
                )
            )
        elif entry.response_hash != ref.response_hash:
            found.append(
                ReplayDifference(
                    stage="llm_cache",
                    path=ref.cache_id,
                    stored=ref.response_hash,
                    replayed=entry.response_hash,
                )
            )
    return found
