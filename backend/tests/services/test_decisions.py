from datetime import timedelta
from pathlib import Path

import pytest

from app.audit.store import SqliteEventStore, tamper_payload
from app.engine.pipeline import compute_decision_hash, run_pipeline, trace_id_for
from app.models.application import Application
from app.models.claim import Claim
from app.models.events import EventType, ParamsUpdated
from app.models.params import Params
from app.models.trace import DecisionLabel, Integrity
from app.services.bootstrap import ParamsNotFoundError, store_params
from app.services.decisions import (
    ApplicationConflictError,
    ApplicationNotFoundError,
    TraceNotFoundError,
    decide,
    find_engine_input,
    get_trace,
    list_decisions,
    load_application,
    load_engine_inputs,
    replay,
    run_decision,
    submit_application,
)
from app.sim.cohorts import COHORTS, CohortRecord, build_cohort, save_cohort
from tests.conftest import AS_OF, rohan_case

SIZE = 12
NOW = AS_OF + timedelta(hours=1)

Rohan = tuple[Application, tuple[Claim, ...]]


@pytest.fixture
def held_out(tmp_path: Path) -> tuple[Path, list[CohortRecord]]:
    """A small cohort H written to a temporary cohorts directory."""
    records = build_cohort(COHORTS["H"], size=SIZE)
    save_cohort(records, tmp_path / "H.jsonl")
    return tmp_path, records


@pytest.fixture
def decided(store: SqliteEventStore, rohan: Rohan, params_v0: Params) -> SqliteEventStore:
    """A log holding version 0 (event 1) and Rohan's application (event 2), not yet decided."""
    application, claims = rohan
    store_params(store, params_v0, NOW)
    submit_application(store, application, claims, NOW)
    return store


def _version(
    params: Params,
    version: str,
    *,
    bureau_threshold: float | None = None,
    theta_approve: float | None = None,
) -> Params:
    """`params` under another version name, optionally with the HARD bureau-score rule or
    the approval threshold moved."""
    update: dict[str, object] = {
        "version": version,
        "parent_version": None if version == "v0" else "v0",
    }
    if bureau_threshold is not None:
        pack = params.policy_pack
        rules = type(pack.rules)(
            rule.model_copy(update={"threshold": bureau_threshold})
            if rule.id == "bureau_score"
            else rule
            for rule in pack.rules
        )
        update["policy_pack"] = pack.model_copy(update={"rules": rules})
    if theta_approve is not None:
        update["thresholds"] = params.thresholds.model_copy(update={"theta_approve": theta_approve})
    return params.model_copy(update=update)


def test_decide_returns_the_engine_result_as_a_trace(
    rohan: tuple[Application, tuple[Claim, ...]], params_v0: Params
) -> None:
    application, claims = rohan

    trace = decide(application, claims, params_v0)

    stages = run_pipeline(application, claims, params_v0)
    # The service adds identifiers and an explanation; it does not alter what was decided.
    assert trace.stages.decision == stages.decision
    assert trace.stages.decision.label is DecisionLabel.REFER_TO_HUMAN
    assert trace.decision_hash == compute_decision_hash(stages)
    assert trace.trace_id == trace_id_for(application.application_id, "v0")
    assert trace.params_version == "v0"
    # Explainer runs through the mock and validates; Rohan has no notes so only that call.
    assert trace.stages.explanation.validated
    assert trace.stages.explanation.text.startswith("Decision: refer to a human underwriter.")
    assert len(trace.stages.llm_calls) == 1
    assert trace.stages.llm_calls[0].purpose == "explain_decision"


# --- applications in the log -----------------------------------------------------


def test_submitted_application_is_recorded_and_read_back(
    store: SqliteEventStore, rohan: Rohan
) -> None:
    application, claims = rohan

    event = submit_application(store, application, claims, NOW)

    assert (event.seq, event.type, event.created_at) == (1, EventType.APPLICATION_RECEIVED, NOW)
    loaded = load_application(store, "T-0001")
    assert (loaded.application, loaded.claims) == (application, claims)


def test_submitting_the_same_application_again_adds_nothing(
    store: SqliteEventStore, rohan: Rohan
) -> None:
    application, claims = rohan
    first = submit_application(store, application, claims, NOW)

    second = submit_application(store, application, claims, NOW + timedelta(hours=2))

    assert second == first
    assert store.count() == 1


def test_same_application_id_with_different_evidence_is_refused(
    store: SqliteEventStore, rohan: Rohan
) -> None:
    # Otherwise a decision could be replayed against evidence it was never made on.
    application, claims = rohan
    submit_application(store, application, claims, NOW)
    _, better_claims = rohan_case(employer_tenure=36)

    with pytest.raises(ApplicationConflictError, match="different content"):
        submit_application(store, application, better_claims, NOW)

    assert load_application(store, "T-0001").claims == claims
    assert store.count() == 1


def test_application_that_was_never_submitted_is_reported(store: SqliteEventStore) -> None:
    with pytest.raises(ApplicationNotFoundError, match="'T-0404'"):
        load_application(store, "T-0404")


# --- decisions in the log ----------------------------------------------------------


def test_run_decision_stores_the_trace_and_attaches_its_chain_position(
    decided: SqliteEventStore, rohan: Rohan, params_v0: Params
) -> None:
    application, claims = rohan

    trace = run_decision(decided, "T-0001", now=NOW)

    # The stored decision is what the engine computes; storing changes nothing in it.
    expected = decide(application, claims, params_v0)
    assert trace.model_dump(exclude={"integrity"}) == expected.model_dump(exclude={"integrity"})
    # Events: params (1), application (2), decision (3).
    event = decided.get(3)
    assert (event.type, event.created_at) == (EventType.DECISION_MADE, NOW)
    assert trace.integrity == Integrity(seq=3, prev_hash=decided.get(2).hash, hash=event.hash)
    # D6: the position is attached on reading, not stored inside the payload it hashes.
    assert "integrity" not in event.payload
    assert get_trace(decided, trace.trace_id) == trace


def test_run_decision_is_idempotent(decided: SqliteEventStore) -> None:
    first = run_decision(decided, "T-0001", now=NOW)
    events_before = decided.count()

    second = run_decision(decided, "T-0001", now=NOW + timedelta(days=3))

    assert second == first
    assert second.trace_id == first.trace_id
    assert decided.count() == events_before
    assert decided.verify().ok


def test_run_decision_uses_the_active_version_unless_one_is_named(
    decided: SqliteEventStore, params_v0: Params
) -> None:
    under_v0 = run_decision(decided, "T-0001", now=NOW)
    # v1 differs from v0 only in the approval threshold, which the trace records.
    store_params(decided, _version(params_v0, "v1", theta_approve=0.999), NOW)

    under_v1 = run_decision(decided, "T-0001", now=NOW)
    again_v0 = run_decision(decided, "T-0001", params_version="v0", now=NOW)

    assert (under_v0.params_version, under_v1.params_version) == ("v0", "v1")
    assert under_v1.trace_id != under_v0.trace_id
    assert under_v1.stages.decision.thresholds.theta_approve == 0.999
    assert again_v0 == under_v0
    assert decided.count(EventType.DECISION_MADE) == 2


def test_run_decision_needs_a_recorded_application_and_version(
    decided: SqliteEventStore,
) -> None:
    with pytest.raises(ApplicationNotFoundError, match="'T-0404'"):
        run_decision(decided, "T-0404")
    with pytest.raises(ParamsNotFoundError, match="'v9'"):
        run_decision(decided, "T-0001", params_version="v9")

    assert decided.count(EventType.DECISION_MADE) == 0


def test_get_trace_of_an_unknown_id_is_reported(decided: SqliteEventStore) -> None:
    with pytest.raises(TraceNotFoundError, match="trc_0000000000000000"):
        get_trace(decided, "trc_0000000000000000")


def test_list_decisions_shows_stored_decisions_newest_first(
    decided: SqliteEventStore,
) -> None:
    application, claims = rohan_case("T-0002", bureau_score=600)
    submit_application(decided, application, claims, NOW)
    referred = run_decision(decided, "T-0001", now=NOW)
    rejected = run_decision(decided, "T-0002", now=NOW)

    listed = list_decisions(decided)

    assert [(item.trace_id, item.label) for item in listed] == [
        (rejected.trace_id, DecisionLabel.REJECT),
        (referred.trace_id, DecisionLabel.REFER_TO_HUMAN),
    ]
    assert list_decisions(decided, label=DecisionLabel.REJECT, limit=5) == listed[:1]


# --- replay --------------------------------------------------------------------------


def test_replay_of_a_stored_decision_matches(decided: SqliteEventStore) -> None:
    trace = run_decision(decided, "T-0001", now=NOW)

    result = replay(decided, trace.trace_id)

    assert result.match
    assert result.replayed_hash == result.stored_hash == trace.decision_hash


def test_replay_50_decisions(store: SqliteEventStore, trained_params: Params) -> None:
    # Real applicants under the really trained model, read back from the database file.
    store_params(store, trained_params, NOW)
    records = build_cohort(COHORTS["H"], size=50)
    trace_ids = []
    for record in records:
        submit_application(store, record.application, record.claims, NOW)
        trace_ids.append(run_decision(store, record.application.application_id, now=NOW).trace_id)

    results = [replay(SqliteEventStore(store.path), trace_id) for trace_id in trace_ids]

    assert len(results) == 50
    assert all(result.match and result.diff == () for result in results)
    # 1 params + 50 applications + 50 decisions, all still chained.
    verification = store.verify()
    assert (verification.ok, verification.checked) == (True, 101)


def test_replay_uses_recorded_version(decided: SqliteEventStore, params_v0: Params) -> None:
    trace = run_decision(decided, "T-0001", now=NOW)
    # Under v1 the bureau rule asks for 800, so Rohan (760) would be rejected.
    store_params(decided, _version(params_v0, "v1", bureau_threshold=800), NOW)
    assert run_decision(decided, "T-0001", now=NOW).stages.decision.label is DecisionLabel.REJECT

    result = replay(decided, trace.trace_id)

    # The old decision is replayed under v0, the version it records, and still stands.
    assert (result.match, result.params_version) == (True, "v0")


def test_replay_reports_diff(decided: SqliteEventStore, params_v0: Params) -> None:
    trace = run_decision(decided, "T-0001", now=NOW)
    # Someone replaces the stored v0 snapshot with one whose bureau rule says 800.
    altered = _version(params_v0, "v0", bureau_threshold=800)
    tamper_payload(decided, 1, ParamsUpdated(params=altered).model_dump(mode="json"))

    result = replay(decided, trace.trace_id)

    assert not result.match
    assert result.replayed_hash != result.stored_hash
    by_path = {item.path: (item.stage, item.stored, item.replayed) for item in result.diff}
    assert by_path["policy[1].status"] == ("policy", "pass", "fail")
    assert by_path["decision.label"] == ("decision", "REFER_TO_HUMAN", "REJECT")
    # The same tampering is what chain verification points at.
    assert decided.verify().first_broken_seq == 1


def test_replay_detects_a_stored_decision_that_was_edited(decided: SqliteEventStore) -> None:
    trace = run_decision(decided, "T-0001", now=NOW)
    payload = dict(decided.get(3).payload)
    payload["stages"] = payload["stages"] | {
        "decision": payload["stages"]["decision"] | {"label": "APPROVE"}
    }
    tamper_payload(decided, 3, payload)

    result = replay(decided, trace.trace_id)

    assert not result.match
    assert [(item.path, item.stored, item.replayed) for item in result.diff] == [
        ("decision.label", "APPROVE", "REFER_TO_HUMAN")
    ]


def test_replay_never_substitutes_the_active_version(
    tmp_path: Path, rohan: Rohan, params_v0: Params
) -> None:
    # A log that holds a decision made under v0 but only the v1 snapshot.
    application, claims = rohan
    source = SqliteEventStore(tmp_path / "source.db")
    store_params(source, params_v0, NOW)
    submit_application(source, application, claims, NOW)
    trace = run_decision(source, "T-0001", now=NOW)

    partial = SqliteEventStore(tmp_path / "partial.db")
    store_params(partial, _version(params_v0, "v1"), NOW)
    for event in source.iter_events(after_seq=1):
        partial.append(event.type, event.payload, event.created_at)

    with pytest.raises(ParamsNotFoundError, match="'v0'"):
        replay(partial, trace.trace_id)


def test_replay_of_an_unknown_trace_is_reported(decided: SqliteEventStore) -> None:
    with pytest.raises(TraceNotFoundError):
        replay(decided, "trc_0000000000000000")


# --- cohort files ----------------------------------------------------------------------


def test_engine_inputs_carry_no_ground_truth(held_out: tuple[Path, list[CohortRecord]]) -> None:
    cohorts_dir, records = held_out

    inputs = load_engine_inputs(cohorts_dir, "H")

    assert [item.application for item in inputs] == [record.application for record in records]
    assert [item.claims for item in inputs] == [record.claims for record in records]
    # The cohort file also holds the true values and the outcome. Neither may leave here.
    assert all(not hasattr(item, "truth") and not hasattr(item, "outcome") for item in inputs)
    assert all(len(item) == 2 for item in inputs)


def test_find_engine_input_by_application_id(held_out: tuple[Path, list[CohortRecord]]) -> None:
    cohorts_dir, records = held_out

    item = find_engine_input(cohorts_dir, "H-0007")

    assert item.application == records[6].application
    assert item.claims == records[6].claims


@pytest.mark.parametrize("application_id", ["H-9999", "X-0001", "0007", ""])
def test_unknown_application_id_is_reported(
    held_out: tuple[Path, list[CohortRecord]], application_id: str
) -> None:
    cohorts_dir, _ = held_out

    with pytest.raises(ApplicationNotFoundError, match="No application"):
        find_engine_input(cohorts_dir, application_id)


def test_unknown_cohort_name_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown cohort 'Q'"):
        load_engine_inputs(tmp_path, "Q")


def test_cohort_that_was_not_generated_says_how_to_create_it(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="seed"):
        load_engine_inputs(tmp_path, "L")
