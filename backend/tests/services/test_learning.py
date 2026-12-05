import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest

from app.audit.store import SqliteEventStore
from app.engine.pipeline import trace_id_for
from app.learning.learn import learn
from app.models.events import (
    AttributionComputed,
    EventType,
    OutcomeRecorded,
    ParamsUpdated,
    VerificationRecorded,
)
from app.models.learning import Outcome, VerificationReason
from app.models.params import Params
from app.services.bootstrap import ParamsNotFoundError, active_params, store_params
from app.services.decisions import TraceNotFoundError, run_decision, submit_application
from app.services.learning import (
    HeldOutCohortError,
    NothingToLearnError,
    RecordConflictError,
    ingest_outcomes,
    investigate_misses,
    load_learning_inputs,
    run_learning,
    select_audit,
    stored_attributions,
)
from app.sim.cohorts import COHORTS, CohortRecord, build_cohort
from tests.conftest import AS_OF

SIZE = 40
AUDITS = 12  # 30% of 40
NOW = AS_OF + timedelta(days=40)
LATER = NOW + timedelta(days=1)
SEED = 7


@pytest.fixture(scope="module")
def cohort() -> list[CohortRecord]:
    """The first 40 applicants of cohort L, as `seed` generates them."""
    return build_cohort(COHORTS["L"], size=SIZE)


@pytest.fixture(scope="module")
def decided_database(
    tmp_path_factory: pytest.TempPathFactory, trained_params: Params, cohort: list[CohortRecord]
) -> Path:
    """A log holding version 0 and every applicant of `cohort`, decided under it.
    Built once; each test works on its own copy."""
    path = tmp_path_factory.mktemp("learning") / "decided.db"
    store = SqliteEventStore(path)
    store_params(store, trained_params, NOW)
    for record in cohort:
        submit_application(store, record.application, record.claims, NOW)
        run_decision(store, record.application.application_id, now=NOW)
    return path


@pytest.fixture
def decided(decided_database: Path, tmp_path: Path) -> SqliteEventStore:
    target = tmp_path / "decided.db"
    with (
        closing(sqlite3.connect(decided_database)) as source,
        closing(sqlite3.connect(target)) as copy,
    ):
        source.backup(copy)
    return SqliteEventStore(target)


def _flipped(record: CohortRecord) -> CohortRecord:
    other = Outcome.REPAID if record.outcome is Outcome.DEFAULTED else Outcome.DEFAULTED
    return record.model_copy(update={"outcome": other})


def _ingest(store: SqliteEventStore, records: list[CohortRecord], seed: int = SEED):
    return ingest_outcomes(store, records, audit_seed=seed, params_version="v0", now=NOW)


def _verified(store: SqliteEventStore, reason: VerificationReason) -> list[str]:
    return [
        event.payload["application_id"]
        for event in store.iter_events(EventType.VERIFICATION_RECORDED)
        if event.payload["reason"] == reason.value
    ]


def _is_miss(store: SqliteEventStore, record: CohortRecord) -> bool:
    """The definition in the phase document, applied to the stored decision."""
    trace_id = trace_id_for(record.application.application_id, "v0")
    p_cal = store.find(EventType.DECISION_MADE, trace_id).payload["stages"]["calibration"]["p_cal"]
    if p_cal is None:
        return False
    return p_cal >= 0.70 if record.outcome is Outcome.DEFAULTED else p_cal <= 0.30


# --- The random audit ------------------------------------------------------------


def test_audit_draws_the_share_asked_for_and_is_seeded() -> None:
    ids = [f"L-{number:04d}" for number in range(1, 41)]

    audited = select_audit(ids, 0.30, seed=3)

    assert len(audited) == 12
    assert len(set(audited)) == 12
    # In the order the applicants were given, so the audit events follow the cohort.
    assert audited == sorted(audited)
    assert select_audit(ids, 0.30, seed=3) == audited
    assert select_audit(ids, 0.30, seed=4) != audited


@pytest.mark.parametrize(("share", "expected"), [(0.0, 0), (0.26, 3), (0.34, 3), (1.0, 10)])
def test_audit_share_is_rounded_to_whole_applicants(share: float, expected: int) -> None:
    ids = [f"L-{number:04d}" for number in range(1, 11)]

    assert len(select_audit(ids, share, seed=1)) == expected


@pytest.mark.parametrize("share", [-0.1, 1.01])
def test_audit_share_outside_the_possible_is_rejected(share: float) -> None:
    with pytest.raises(ValueError, match="between 0 and 1"):
        select_audit(["L-0001", "L-0002"], share, seed=1)


def test_audit_selection_independent_of_outcome(
    decided: SqliteEventStore, decided_database: Path, tmp_path: Path, cohort: list[CohortRecord]
) -> None:
    # The same applicants with every outcome reversed, in a second copy of the log.
    with (
        closing(sqlite3.connect(decided_database)) as source,
        closing(sqlite3.connect(tmp_path / "reversed.db")) as copy,
    ):
        source.backup(copy)
    reversed_store = SqliteEventStore(tmp_path / "reversed.db")

    _ingest(decided, cohort)
    _ingest(reversed_store, [_flipped(record) for record in cohort])

    audited = _verified(decided, VerificationReason.RANDOM_AUDIT)
    assert len(audited) == AUDITS
    assert _verified(reversed_store, VerificationReason.RANDOM_AUDIT) == audited
    # The outcomes really were different, so the draw did not depend on them.
    assert (
        decided.find(EventType.OUTCOME_RECORDED, "L-0001").payload["outcome"]
        != (reversed_store.find(EventType.OUTCOME_RECORDED, "L-0001").payload["outcome"])
    )


# --- Outcomes ----------------------------------------------------------------------


def test_ingest_outcomes_writes_events(
    decided: SqliteEventStore, cohort: list[CohortRecord]
) -> None:
    before = decided.count()

    summary = _ingest(decided, cohort)

    assert (summary.outcomes, summary.audits) == (SIZE, AUDITS)
    assert decided.count(EventType.OUTCOME_RECORDED) == SIZE
    assert decided.count(EventType.VERIFICATION_RECORDED) == AUDITS
    assert decided.count() == before + SIZE + AUDITS
    assert decided.verify().ok

    # Each outcome is what happened to that applicant, held against the v0 decision.
    for record in cohort:
        application_id = record.application.application_id
        event = decided.find(EventType.OUTCOME_RECORDED, application_id)
        outcome = OutcomeRecorded.model_validate(event.payload)
        assert outcome.outcome is record.outcome
        assert outcome.trace_id == trace_id_for(application_id, "v0")
        assert event.created_at == NOW
    # Each audit records the applicant's true values.
    by_id = {record.application.application_id: record for record in cohort}
    for event in decided.iter_events(EventType.VERIFICATION_RECORDED):
        verification = VerificationRecorded.model_validate(event.payload)
        assert verification.reason is VerificationReason.RANDOM_AUDIT
        assert verification.truth == by_id[verification.application_id].truth.values()


def test_ingesting_the_same_outcomes_again_adds_nothing(
    decided: SqliteEventStore, cohort: list[CohortRecord]
) -> None:
    _ingest(decided, cohort)
    events = decided.count()

    again = ingest_outcomes(decided, cohort, audit_seed=SEED, params_version="v0", now=LATER)

    assert (again.outcomes, again.audits) == (SIZE, AUDITS)
    assert decided.count() == events


def test_a_recorded_outcome_is_never_replaced(
    decided: SqliteEventStore, cohort: list[CohortRecord]
) -> None:
    _ingest(decided, cohort[:5])

    with pytest.raises(RecordConflictError, match="OUTCOME_RECORDED event for 'L-0001'"):
        _ingest(decided, [_flipped(cohort[0])])

    recorded = decided.find(EventType.OUTCOME_RECORDED, "L-0001").payload["outcome"]
    assert recorded == cohort[0].outcome.value


def test_an_outcome_needs_a_decision_to_be_held_against(
    decided: SqliteEventStore, cohort: list[CohortRecord]
) -> None:
    undecided = build_cohort(COHORTS["L"], size=SIZE + 2)[SIZE:]

    # Two of the applicants were never decided: nothing at all is recorded.
    with pytest.raises(TraceNotFoundError, match="2 applications have no decision.*'L-0041'"):
        _ingest(decided, [*cohort[:3], *undecided])
    with pytest.raises(TraceNotFoundError, match="under params v7"):
        ingest_outcomes(decided, cohort[:3], audit_seed=SEED, params_version="v7")

    assert decided.count(EventType.OUTCOME_RECORDED) == 0


def test_held_out_cohort_is_refused(decided: SqliteEventStore, trained_params: Params) -> None:
    held_out = build_cohort(COHORTS["H"], size=4)
    for record in held_out:
        submit_application(decided, record.application, record.claims, NOW)
        run_decision(decided, record.application.application_id, now=NOW)
    events = decided.count()

    with pytest.raises(HeldOutCohortError, match="'H-0001', 4 in all"):
        _ingest(decided, held_out)
    with pytest.raises(HeldOutCohortError):
        investigate_misses(decided, held_out, NOW)

    # Not one outcome or true value of the held-out cohort reached the log.
    assert decided.count() == events


# --- Misses ------------------------------------------------------------------------


def test_every_confident_miss_is_investigated_and_attributed(
    decided: SqliteEventStore, cohort: list[CohortRecord]
) -> None:
    _ingest(decided, cohort)
    misses = [record.application.application_id for record in cohort if _is_miss(decided, record)]
    assert misses  # the cohort has confident misses to work with

    attributions = investigate_misses(decided, cohort, NOW)

    assert [item.application_id for item in attributions] == misses
    assert _verified(decided, VerificationReason.MISS_INVESTIGATION) == misses
    assert decided.count(EventType.ATTRIBUTION_COMPUTED) == len(misses)
    assert stored_attributions(decided) == attributions
    for attribution in attributions:
        event = decided.find(EventType.ATTRIBUTION_COMPUTED, attribution.trace_id)
        assert AttributionComputed.model_validate(event.payload).attribution == attribution
        assert attribution.trace_id == trace_id_for(attribution.application_id, "v0")
    assert decided.verify().ok

    # Investigating again finds everything already recorded.
    events = decided.count()
    assert investigate_misses(decided, cohort, LATER) == attributions
    assert decided.count() == events


def test_an_applicant_without_an_outcome_is_not_investigated(
    decided: SqliteEventStore, cohort: list[CohortRecord]
) -> None:
    _ingest(decided, cohort[:20])

    attributions = investigate_misses(decided, cohort, NOW)

    with_outcome = {record.application.application_id for record in cohort[:20]}
    assert {item.application_id for item in attributions} <= with_outcome
    assert set(_verified(decided, VerificationReason.MISS_INVESTIGATION)) <= with_outcome


# --- Learning ----------------------------------------------------------------------


def test_learning_inputs_are_read_from_the_log(
    decided: SqliteEventStore, cohort: list[CohortRecord]
) -> None:
    _ingest(decided, cohort)
    investigate_misses(decided, cohort, NOW)

    shadow, audits = load_learning_inputs(decided)

    assert [(item.application, item.claims, item.outcome) for item in shadow] == [
        (record.application, record.claims, record.outcome) for record in cohort
    ]
    # Random audits only: a miss investigation is not a random sample of applicants.
    audited = _verified(decided, VerificationReason.RANDOM_AUDIT)
    assert [audit.application_id for audit in audits] == audited
    by_id = {record.application.application_id: record for record in cohort}
    assert all(audit.truth == by_id[audit.application_id].truth.values() for audit in audits)


def test_run_learning_stores_the_next_version(
    decided: SqliteEventStore, trained_params: Params, cohort: list[CohortRecord]
) -> None:
    _ingest(decided, cohort)
    investigate_misses(decided, cohort, NOW)
    shadow, audits = load_learning_inputs(decided)

    run = run_learning(decided, LATER)

    v1 = run.result.params
    # Exactly what the pure learning step gives for what is in the log.
    assert run.result == learn(trained_params, shadow, audits, created_at=LATER)
    assert (run.result.diff.outcomes_used, run.result.diff.audits_used) == (SIZE, AUDITS)
    # Stored whole, with its diff, as the newest event; new decisions now use it.
    assert (run.event.type, run.event.seq) == (EventType.PARAMS_UPDATED, decided.count())
    stored = ParamsUpdated.model_validate(run.event.payload)
    assert (stored.params, stored.diff) == (v1, run.result.diff)
    assert active_params(decided) == v1
    assert (v1.version, v1.parent_version) == ("v1", "v0")
    assert decided.verify().ok


def test_miss_investigations_do_not_move_reliabilities(
    decided: SqliteEventStore, decided_database: Path, tmp_path: Path, cohort: list[CohortRecord]
) -> None:
    with (
        closing(sqlite3.connect(decided_database)) as source,
        closing(sqlite3.connect(tmp_path / "plain.db")) as copy,
    ):
        source.backup(copy)
    without_investigations = SqliteEventStore(tmp_path / "plain.db")
    _ingest(without_investigations, cohort)
    _ingest(decided, cohort)
    assert investigate_misses(decided, cohort, NOW)

    investigated = run_learning(decided, LATER).result.params
    plain = run_learning(without_investigations, LATER).result.params

    # D10: applicants picked because their loan went bad would bias the estimate.
    assert investigated.reliabilities == plain.reliabilities


def test_an_audit_is_counted_by_one_learning_step_only(
    decided: SqliteEventStore, cohort: list[CohortRecord]
) -> None:
    _ingest(decided, cohort)
    v1 = run_learning(decided, LATER).result.params

    second = run_learning(decided, LATER + timedelta(days=1))

    # The audits were recorded before v1 and are already in its counts.
    assert second.result.params.version == "v2"
    assert second.result.diff.audits_used == 0
    assert second.result.params.reliabilities == v1.reliabilities


def test_learning_needs_a_version_and_an_outcome(
    store: SqliteEventStore, decided: SqliteEventStore
) -> None:
    with pytest.raises(ParamsNotFoundError, match="Create version 0 first"):
        run_learning(store)
    with pytest.raises(NothingToLearnError, match="no outcome to learn from"):
        run_learning(decided)

    assert decided.count(EventType.PARAMS_UPDATED) == 1
