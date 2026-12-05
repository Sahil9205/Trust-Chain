import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from app.audit.chain import GENESIS_HASH, BrokenLink, compute_hash
from app.audit.store import (
    CorruptEventError,
    DuplicateEventError,
    SqliteEventStore,
    StoreSchemaError,
    tamper_payload,
)
from app.models.events import EventType
from app.models.params import Params
from app.models.trace import DecisionLabel, DecisionTrace
from app.services.decisions import decide
from tests.conftest import AS_OF, rohan_case

NOW = AS_OF + timedelta(hours=1)


def _outcome(n: int) -> dict[str, Any]:
    return {"application_id": f"T-{n:04d}", "repaid": n % 2 == 0, "p": n / 7}


def _append_outcomes(store: SqliteEventStore, count: int) -> None:
    for n in range(1, count + 1):
        store.append(EventType.OUTCOME_RECORDED, _outcome(n), NOW + timedelta(seconds=n))


def _decision_payload(trace: DecisionTrace) -> dict[str, Any]:
    return trace.model_dump(mode="json", exclude={"integrity"})


def _three_decisions(store: SqliteEventStore, params: Params) -> dict[str, DecisionTrace]:
    """An approval, a referral and a rejection, stored in that order (see `rohan_case`)."""
    cases = {
        "APPROVE": rohan_case("T-0001", employer_tenure=36),
        "REFER_TO_HUMAN": rohan_case("T-0002"),
        "REJECT": rohan_case("T-0003", bureau_score=600),
    }
    traces = {}
    for offset, (label, (application, claims)) in enumerate(cases.items()):
        trace = decide(application, claims, params)
        assert trace.stages.decision.label.value == label
        store.append(
            EventType.DECISION_MADE, _decision_payload(trace), NOW + timedelta(minutes=offset)
        )
        traces[label] = trace
    return traces


def _raw(store: SqliteEventStore, statement: str, arguments: tuple[Any, ...] = ()) -> None:
    """Change the database file directly, as someone bypassing the application would."""
    connection = sqlite3.connect(store.path)
    try:
        with connection:
            connection.execute(statement, arguments)
    finally:
        connection.close()


# --- appending ---------------------------------------------------------------


def test_append_links_hashes(store: SqliteEventStore) -> None:
    _append_outcomes(store, 4)

    events = list(store.iter_events())

    assert [event.seq for event in events] == [1, 2, 3, 4]
    assert events[0].prev_hash == GENESIS_HASH
    assert [event.prev_hash for event in events[1:]] == [event.hash for event in events[:-1]]
    assert len({event.hash for event in events}) == 4


def test_append_returns_the_event_as_stored(store: SqliteEventStore) -> None:
    india = timezone(timedelta(hours=5, minutes=30))
    created_at = datetime(2026, 11, 2, 16, 0, tzinfo=india)

    event = store.append(EventType.OUTCOME_RECORDED, _outcome(1), created_at)

    assert event == store.get(1) == store.head()
    assert (event.type, event.payload) == (EventType.OUTCOME_RECORDED, _outcome(1))
    assert event.created_at == created_at
    # The hash is the documented formula over what was stored, with the time in UTC.
    assert event.hash == compute_hash(
        GENESIS_HASH, 1, "OUTCOME_RECORDED", "2026-11-02T10:30:00.000000Z", _outcome(1)
    )


def test_log_survives_reopening_the_file(store: SqliteEventStore) -> None:
    _append_outcomes(store, 2)

    reopened = SqliteEventStore(store.path)
    reopened.append(EventType.OUTCOME_RECORDED, _outcome(3), NOW)

    assert [event.seq for event in reopened.iter_events()] == [1, 2, 3]
    assert reopened.verify().ok


def test_empty_store(store: SqliteEventStore) -> None:
    assert store.head() is None
    assert store.get(1) is None
    assert store.count() == 0
    assert list(store.iter_events()) == []
    assert store.verify().ok


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_payload_with_a_non_finite_number_is_refused_and_nothing_is_written(
    store: SqliteEventStore, value: float
) -> None:
    with pytest.raises(ValueError):
        store.append(EventType.OUTCOME_RECORDED, _outcome(1) | {"p": value}, NOW)

    assert store.count() == 0


def test_event_time_without_a_zone_is_refused(store: SqliteEventStore) -> None:
    with pytest.raises(ValueError, match="time zone"):
        store.append(EventType.OUTCOME_RECORDED, _outcome(1), datetime(2026, 11, 2, 10, 30))

    assert store.count() == 0


def test_concurrent_appends_keep_one_unbroken_chain(store: SqliteEventStore) -> None:
    # Two writers that both read the same head would produce two events with the same
    # seq, or a fork. The append transaction must make that impossible.
    def append(n: int) -> int:
        return store.append(EventType.OUTCOME_RECORDED, _outcome(n), NOW).seq

    with ThreadPoolExecutor(max_workers=8) as pool:
        seqs = list(pool.map(append, range(40)))

    assert sorted(seqs) == list(range(1, 41))
    result = store.verify()
    assert (result.ok, result.checked) == (True, 40)


# --- reading -----------------------------------------------------------------


def test_iter_events_filters_by_type_and_position(
    store: SqliteEventStore, rohan_trace: DecisionTrace
) -> None:
    _append_outcomes(store, 3)  # seq 1-3
    store.append(EventType.DECISION_MADE, _decision_payload(rohan_trace), NOW)  # seq 4
    store.append(EventType.OUTCOME_RECORDED, _outcome(9), NOW)  # seq 5

    assert [event.seq for event in store.iter_events(EventType.OUTCOME_RECORDED)] == [1, 2, 3, 5]
    assert [event.seq for event in store.iter_events(after_seq=3)] == [4, 5]
    assert [event.seq for event in store.iter_events(EventType.OUTCOME_RECORDED, 2)] == [3, 5]
    assert store.count() == 5
    assert store.count(EventType.OUTCOME_RECORDED) == 4
    assert store.count(EventType.PARAMS_UPDATED) == 0


def test_iteration_crosses_batch_boundaries(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.audit.store.BATCH_SIZE", 3)
    _append_outcomes(store, 8)

    assert [event.seq for event in store.iter_events()] == list(range(1, 9))
    assert store.verify().checked == 8


def test_head_of_a_type_is_its_newest_event(
    store: SqliteEventStore, rohan_trace: DecisionTrace
) -> None:
    store.append(EventType.DECISION_MADE, _decision_payload(rohan_trace), NOW)
    _append_outcomes(store, 2)

    assert store.head().seq == 3
    assert store.head(EventType.DECISION_MADE).seq == 1
    assert store.head(EventType.PARAMS_UPDATED) is None


def test_find_returns_the_event_with_the_identifier(
    store: SqliteEventStore, rohan_trace: DecisionTrace
) -> None:
    _append_outcomes(store, 2)
    stored = store.append(EventType.DECISION_MADE, _decision_payload(rohan_trace), NOW)

    assert store.find(EventType.DECISION_MADE, rohan_trace.trace_id) == stored
    assert store.find(EventType.DECISION_MADE, "trc_0000000000000000") is None
    # The identifier is per type: a trace id is not an application id.
    assert store.find(EventType.APPLICATION_RECEIVED, rohan_trace.trace_id) is None


# --- one event per identifier --------------------------------------------------


def test_second_event_with_the_same_identifier_is_refused(
    store: SqliteEventStore, rohan_trace: DecisionTrace
) -> None:
    payload = _decision_payload(rohan_trace)
    store.append(EventType.DECISION_MADE, payload, NOW)

    with pytest.raises(DuplicateEventError) as raised:
        store.append(EventType.DECISION_MADE, payload, NOW + timedelta(minutes=5))

    assert (raised.value.event_type, raised.value.key) == (
        EventType.DECISION_MADE,
        rohan_trace.trace_id,
    )
    # The refused append left nothing behind: no event, no gap in the numbering.
    assert store.count() == 1
    store.append(EventType.OUTCOME_RECORDED, _outcome(1), NOW)
    assert [event.seq for event in store.iter_events()] == [1, 2]
    assert store.verify().ok


def test_an_application_has_one_outcome_and_one_verification_per_reason(
    store: SqliteEventStore,
) -> None:
    def verification(reason: str) -> dict[str, Any]:
        return {"application_id": "T-0001", "reason": reason, "truth": {"bureau_score": 700}}

    store.append(EventType.OUTCOME_RECORDED, _outcome(1), NOW)
    store.append(EventType.VERIFICATION_RECORDED, verification("RANDOM_AUDIT"), NOW)
    # The same applicant investigated after a miss is a second, separate verification.
    store.append(EventType.VERIFICATION_RECORDED, verification("MISS_INVESTIGATION"), NOW)

    # A second outcome would let a default be recorded over a repayment.
    with pytest.raises(DuplicateEventError):
        store.append(EventType.OUTCOME_RECORDED, _outcome(1) | {"repaid": True}, NOW)
    # A second random audit of one applicant would count its claims twice.
    with pytest.raises(DuplicateEventError):
        store.append(EventType.VERIFICATION_RECORDED, verification("RANDOM_AUDIT"), NOW)

    assert store.count() == 3
    assert store.find(EventType.VERIFICATION_RECORDED, "T-0001|MISS_INVESTIGATION").seq == 3


def test_decision_payload_must_not_carry_integrity(
    store: SqliteEventStore, rohan_trace: DecisionTrace
) -> None:
    # D6: a hash cannot be stored inside the payload it is computed from.
    payload = _decision_payload(rohan_trace) | {
        "integrity": {"seq": 1, "prev_hash": GENESIS_HASH, "hash": "a" * 64}
    }

    with pytest.raises(ValueError, match="integrity"):
        store.append(EventType.DECISION_MADE, payload, NOW)

    assert store.count() == 0


def test_decision_payload_must_be_a_valid_trace(
    store: SqliteEventStore, rohan_trace: DecisionTrace
) -> None:
    payload = _decision_payload(rohan_trace)
    del payload["stages"]

    with pytest.raises(ValueError, match="not a valid decision trace"):
        store.append(EventType.DECISION_MADE, payload, NOW)

    assert store.count() == 0


# --- verification against the real file ----------------------------------------


def test_verify_clean_chain(store: SqliteEventStore) -> None:
    _append_outcomes(store, 6)

    result = store.verify()

    assert (result.ok, result.first_broken_seq, result.checked) == (True, None, 6)
    assert result.last_good_hash == store.head().hash


@pytest.mark.parametrize("seq", [1, 4, 7])
def test_tamper_payload_detected_at_seq(store: SqliteEventStore, seq: int) -> None:
    _append_outcomes(store, 7)

    tamper_payload(store, seq, _outcome(seq) | {"repaid": seq % 2 != 0})

    result = store.verify()
    assert (result.ok, result.first_broken_seq, result.reason) == (
        False,
        seq,
        BrokenLink.HASH_MISMATCH,
    )
    assert result.checked == seq
    # The tampered event is still served; only verification tells.
    assert store.get(seq).payload["repaid"] is (seq % 2 != 0)


def test_tamper_of_one_decimal_place_is_detected(store: SqliteEventStore) -> None:
    # Both values are 0.791234 at six decimals, the precision the decision hash uses.
    # The chain keeps every digit, so the edit is still caught.
    store.append(EventType.OUTCOME_RECORDED, _outcome(1) | {"p_cal": 0.7912341}, NOW)

    tamper_payload(store, 1, _outcome(1) | {"p_cal": 0.7912344})

    assert store.verify().first_broken_seq == 1


def test_tamper_helper_needs_an_existing_event(store: SqliteEventStore) -> None:
    _append_outcomes(store, 2)

    with pytest.raises(LookupError, match="no event with seq 9"):
        tamper_payload(store, 9, {})

    assert store.verify().ok


def test_tamper_type_detected(store: SqliteEventStore) -> None:
    _append_outcomes(store, 3)
    _raw(store, "DROP TRIGGER events_no_update")

    _raw(store, "UPDATE events SET type = 'VERIFICATION_RECORDED' WHERE seq = 2")

    result = store.verify()
    assert (result.ok, result.first_broken_seq, result.reason) == (
        False,
        2,
        BrokenLink.HASH_MISMATCH,
    )


def test_deleted_event_detected(store: SqliteEventStore) -> None:
    _append_outcomes(store, 5)
    _raw(store, "DROP TRIGGER events_no_delete")

    _raw(store, "DELETE FROM events WHERE seq = 3")

    result = store.verify()
    assert (result.ok, result.first_broken_seq, result.reason) == (
        False,
        4,
        BrokenLink.SEQUENCE_GAP,
    )


@pytest.mark.parametrize(
    "statement",
    ["UPDATE events SET payload_json = '{}' WHERE seq = 2", "DELETE FROM events WHERE seq = 2"],
)
def test_the_database_refuses_updates_and_deletes_of_events(
    store: SqliteEventStore, statement: str
) -> None:
    # Any connection, not only this code: a stray script cannot change the log by accident.
    _append_outcomes(store, 3)

    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        _raw(store, statement)

    assert store.verify().ok
    assert store.count() == 3


def test_event_that_can_no_longer_be_read_raises_a_store_error(store: SqliteEventStore) -> None:
    _append_outcomes(store, 2)
    _raw(store, "DROP TRIGGER events_no_update")
    _raw(store, "UPDATE events SET payload_json = '{broken' WHERE seq = 2")

    with pytest.raises(CorruptEventError, match="Event 2"):
        store.get(2)
    # Verification does not stop on it; it reports it.
    assert store.verify().reason is BrokenLink.UNREADABLE_PAYLOAD


def test_file_from_another_schema_version_is_refused(store: SqliteEventStore) -> None:
    _raw(store, "PRAGMA user_version = 99")

    with pytest.raises(StoreSchemaError, match="schema version 99"):
        SqliteEventStore(store.path)


def test_store_creates_missing_parent_directories(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "deeper" / "audit.db"

    SqliteEventStore(path).append(EventType.OUTCOME_RECORDED, _outcome(1), NOW)

    assert path.exists()


# --- the decisions list --------------------------------------------------------


def test_decisions_are_listed_newest_first_with_values_from_the_trace(
    store: SqliteEventStore, params_v0: Params
) -> None:
    _append_outcomes(store, 1)  # seq 1, so decisions are at seq 2, 3, 4
    traces = _three_decisions(store, params_v0)

    listed = store.list_decisions()

    assert [item.label.value for item in listed] == ["REJECT", "REFER_TO_HUMAN", "APPROVE"]
    assert [item.seq for item in listed] == [4, 3, 2]
    assert [item.application_id for item in listed] == ["T-0003", "T-0002", "T-0001"]
    referral = listed[1]
    trace = traces["REFER_TO_HUMAN"]
    assert referral.trace_id == trace.trace_id
    assert referral.p_cal == trace.stages.calibration.p_cal
    assert referral.confidence == trace.stages.evidence_confidence.score
    # The referral is the tenure conflict (36 months declared, 8 confirmed).
    assert (referral.conflicts, referral.ambiguous, referral.missing) == (1, False, 0)
    assert referral.created_at == NOW + timedelta(minutes=1)
    assert (listed[2].conflicts, listed[2].params_version) == (0, "v0")


def test_decisions_list_filters_and_pages(store: SqliteEventStore, params_v0: Params) -> None:
    _three_decisions(store, params_v0)

    assert [item.application_id for item in store.list_decisions(label=DecisionLabel.REJECT)] == [
        "T-0003"
    ]
    assert store.list_decisions(params_version="v9") == []
    assert [item.application_id for item in store.list_decisions(limit=2)] == ["T-0003", "T-0002"]
    assert [item.application_id for item in store.list_decisions(limit=2, offset=2)] == ["T-0001"]
    assert store.count_decisions() == 3
    assert store.count_decisions(label=DecisionLabel.APPROVE) == 1
    assert store.count_decisions(label=DecisionLabel.APPROVE, params_version="v9") == 0


@pytest.mark.parametrize(("limit", "offset"), [(0, 0), (-1, 0), (10, -1)])
def test_decisions_list_rejects_invalid_paging(
    store: SqliteEventStore, limit: int, offset: int
) -> None:
    with pytest.raises(ValueError, match="limit"):
        store.list_decisions(limit=limit, offset=offset)


def test_projections_can_be_rebuilt_from_the_events_alone(
    store: SqliteEventStore, params_v0: Params
) -> None:
    _append_outcomes(store, 2)
    traces = _three_decisions(store, params_v0)
    before = store.list_decisions()
    _raw(store, "DELETE FROM decision_index")
    _raw(store, "DELETE FROM event_keys")
    assert store.list_decisions() == []
    assert store.find(EventType.DECISION_MADE, traces["REJECT"].trace_id) is None

    store.rebuild_projections()

    assert store.list_decisions() == before
    assert store.find(EventType.DECISION_MADE, traces["REJECT"].trace_id).seq == 5
    # Rebuilding reads the log; it does not write to it.
    assert (store.count(), store.verify().ok) == (5, True)
