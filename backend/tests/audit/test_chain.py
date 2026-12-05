import hashlib
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from app.audit.chain import (
    GENESIS_HASH,
    BrokenLink,
    EventRecord,
    compute_hash,
    format_timestamp,
    parse_timestamp,
    verify_chain,
)
from app.models.canonical import exact_json

CREATED_AT = "2026-11-02T10:30:00.000000Z"


def _chain(payloads: list[dict[str, Any]], *, start_from: str = GENESIS_HASH) -> list[EventRecord]:
    """A correctly linked chain of OUTCOME_RECORDED events, as the store would write it."""
    records: list[EventRecord] = []
    previous = start_from
    for seq, payload in enumerate(payloads, start=1):
        event_hash = compute_hash(previous, seq, "OUTCOME_RECORDED", CREATED_AT, payload)
        records.append(
            EventRecord(
                seq, "OUTCOME_RECORDED", CREATED_AT, exact_json(payload), previous, event_hash
            )
        )
        previous = event_hash
    return records


def _five() -> list[EventRecord]:
    return _chain([{"n": n, "p": n / 7} for n in range(1, 6)])


def test_hash_follows_the_documented_formula() -> None:
    # Worked out from the rule alone: SHA-256 of the previous hash followed by the
    # envelope as JSON with sorted keys and no whitespace.
    envelope = (
        '{"created_at":"2026-11-02T10:30:00.000000Z","payload":{"a":1,"b":0.5},'
        '"seq":1,"type":"DECISION_MADE"}'
    )
    expected = hashlib.sha256((GENESIS_HASH + envelope).encode()).hexdigest()

    assert compute_hash(GENESIS_HASH, 1, "DECISION_MADE", CREATED_AT, {"b": 0.5, "a": 1}) == (
        expected
    )


@pytest.mark.parametrize(
    "changed",
    [
        {"prev_hash": "1" * 64},
        {"seq": 4},
        {"event_type": "OUTCOME_RECORDED"},  # D7: the type is covered, not only the payload
        {"created_at": "2026-11-02T10:30:00.000001Z"},
        {"payload": {"label": "APPROVE", "p_cal": 0.91}},
        # A stored number changed in its tenth decimal is still a different event.
        {"payload": {"label": "REJECT", "p_cal": 0.9100000001}},
    ],
)
def test_event_hash_covers_envelope(changed: dict[str, Any]) -> None:
    fields: dict[str, Any] = {
        "prev_hash": "0" * 64,
        "seq": 3,
        "event_type": "DECISION_MADE",
        "created_at": CREATED_AT,
        "payload": {"label": "REJECT", "p_cal": 0.91},
    }

    assert compute_hash(**(fields | changed)) != compute_hash(**fields)


def test_timestamp_text_is_utc_with_microseconds() -> None:
    india = timezone(timedelta(hours=5, minutes=30))
    moment = datetime(2026, 11, 2, 16, 0, 0, 250, tzinfo=india)

    text = format_timestamp(moment)

    # 16:00 in India is 10:30 UTC. The same instant always gives the same text, whatever
    # zone it was expressed in, because the text is part of what is hashed.
    assert text == "2026-11-02T10:30:00.000250Z"
    assert format_timestamp(moment.astimezone(UTC)) == text
    assert parse_timestamp(text) == moment


def test_timestamp_without_a_zone_is_rejected() -> None:
    with pytest.raises(ValueError, match="time zone"):
        format_timestamp(datetime(2026, 11, 2, 10, 30))


def test_verify_clean_chain() -> None:
    records = _five()

    result = verify_chain(records)

    assert result.ok
    assert (result.first_broken_seq, result.reason) == (None, None)
    assert result.checked == 5
    assert result.last_good_hash == records[-1].hash


def test_empty_log_verifies() -> None:
    result = verify_chain([])

    assert (result.ok, result.checked, result.last_good_hash) == (True, 0, GENESIS_HASH)


@pytest.mark.parametrize("seq", [1, 3, 5])
def test_tamper_payload_detected_at_seq(seq: int) -> None:
    records = _five()
    index = seq - 1
    records[index] = records[index]._replace(payload_json=exact_json({"n": seq, "p": 0.999}))

    result = verify_chain(records)

    assert not result.ok
    assert (result.first_broken_seq, result.reason) == (seq, BrokenLink.HASH_MISMATCH)
    # Everything before the changed event still stands.
    assert result.checked == seq
    assert result.last_good_hash == (records[index - 1].hash if index else GENESIS_HASH)


def test_tamper_type_detected() -> None:
    records = _five()
    records[2] = records[2]._replace(type="DECISION_MADE")

    result = verify_chain(records)

    assert (result.ok, result.first_broken_seq, result.reason) == (
        False,
        3,
        BrokenLink.HASH_MISMATCH,
    )


def test_tamper_timestamp_detected() -> None:
    records = _five()
    records[1] = records[1]._replace(created_at="2026-01-01T00:00:00.000000Z")

    result = verify_chain(records)

    assert (result.first_broken_seq, result.reason) == (2, BrokenLink.HASH_MISMATCH)


def test_deleted_event_detected() -> None:
    records = _five()
    del records[2]  # event 3 is gone; 4 now follows 2

    result = verify_chain(records)

    assert (result.ok, result.first_broken_seq, result.reason) == (
        False,
        4,
        BrokenLink.SEQUENCE_GAP,
    )


def test_deleted_first_event_detected() -> None:
    result = verify_chain(_five()[1:])

    assert (result.first_broken_seq, result.reason) == (2, BrokenLink.SEQUENCE_GAP)


def test_renumbering_after_a_deletion_is_detected_by_the_link() -> None:
    # Event 3 removed and the rest renumbered to hide the gap: 4 becomes 3, but its
    # prev_hash still points at the event that is gone.
    records = _five()
    del records[2]
    records[2] = records[2]._replace(seq=3)
    records[3] = records[3]._replace(seq=4)

    result = verify_chain(records)

    assert (result.first_broken_seq, result.reason) == (3, BrokenLink.PREV_HASH_MISMATCH)


def test_changing_an_event_and_fixing_only_its_own_hash_breaks_the_next_link() -> None:
    records = _five()
    forged_payload = {"n": 2, "p": 0.999}
    forged_hash = compute_hash(
        records[1].prev_hash, 2, "OUTCOME_RECORDED", CREATED_AT, forged_payload
    )
    records[1] = records[1]._replace(payload_json=exact_json(forged_payload), hash=forged_hash)

    result = verify_chain(records)

    assert (result.first_broken_seq, result.reason) == (3, BrokenLink.PREV_HASH_MISMATCH)


@pytest.mark.parametrize("payload_json", ["{not json", "[1, 2]", '"text"', '{"p": NaN}'])
def test_payload_that_is_no_longer_a_json_object_is_reported_not_raised(
    payload_json: str,
) -> None:
    records = _five()
    records[3] = records[3]._replace(payload_json=payload_json)

    result = verify_chain(records)

    assert (result.ok, result.first_broken_seq, result.reason) == (
        False,
        4,
        BrokenLink.UNREADABLE_PAYLOAD,
    )


def test_whitespace_in_the_stored_payload_is_not_a_change() -> None:
    # The hash covers the data, not the bytes: the same payload re-formatted still verifies.
    records = _five()
    records[0] = records[0]._replace(payload_json='{ "p": 0.14285714285714285, "n": 1 }')

    assert verify_chain(records).ok


def test_rewriting_the_whole_tail_verifies_but_changes_the_head_hash() -> None:
    # The stated limit of a hash chain: tamper-evident, not tamper-proof. Whoever
    # rewrites every event from the changed one onward gets a consistent chain. It is
    # only caught by comparing the head hash with a copy kept somewhere else.
    original = _five()
    payloads = [{"n": n, "p": n / 7} for n in range(1, 6)]
    payloads[2] = {"n": 3, "p": 0.999}
    rewritten = _chain(payloads)

    result = verify_chain(rewritten)

    assert result.ok
    assert result.last_good_hash != original[-1].hash
