"""The hash chain that makes the audit log tamper-evident.

Every event stores the hash of the event before it, and its own hash covers that link
together with everything else in the event:

    hash = SHA-256( prev_hash + exact_json({seq, type, created_at, payload}) )

The first event uses 64 zeros as `prev_hash`. Changing any stored field of any event, or
removing an event from the middle, breaks the chain at a point `verify_chain` can name.

What this does and does not give: the log is tamper-evident, not tamper-proof. Someone who
can rewrite every event from the changed one onward produces a chain that is consistent
again. That is only detectable by comparing the head hash with a copy kept elsewhere. The
same holds for cutting events off the end.

These functions are pure. They work on rows exactly as stored, so a damaged row is
reported as broken instead of raising an error halfway through a verification.
"""

import json
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, NamedTuple

from pydantic import BaseModel, ConfigDict, Field

from app.models.canonical import exact_json, sha256_hex

GENESIS_HASH = "0" * 64

_TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


class EventRecord(NamedTuple):
    """One row of the log exactly as stored: all text, nothing parsed."""

    seq: int
    type: str
    created_at: str
    payload_json: str
    prev_hash: str
    hash: str


class BrokenLink(StrEnum):
    """Why an event failed verification."""

    # The sequence number is not the previous one plus one: an event was removed or added.
    SEQUENCE_GAP = "SEQUENCE_GAP"
    # `prev_hash` is not the hash of the event before.
    PREV_HASH_MISMATCH = "PREV_HASH_MISMATCH"
    # The stored payload is not a JSON object any more.
    UNREADABLE_PAYLOAD = "UNREADABLE_PAYLOAD"
    # The stored hash is not the hash of the stored content: a field was changed.
    HASH_MISMATCH = "HASH_MISMATCH"


class ChainVerification(BaseModel):
    """The result of checking the log from the first event to the last."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ok: bool
    # The first event that fails a check, and which check. None when the chain is intact.
    first_broken_seq: int | None = None
    reason: BrokenLink | None = None
    # Events examined: all of them when intact, otherwise up to and including the broken one.
    checked: int = Field(ge=0)
    # Hash of the last event that verified (64 zeros if none did). When the chain is
    # intact this is the head hash, the value to keep a copy of elsewhere.
    last_good_hash: str


def format_timestamp(moment: datetime) -> str:
    """The one text form of an event time: UTC, microseconds, trailing "Z".

    A fixed form matters because the text is part of what is hashed.
    """
    if moment.tzinfo is None:
        raise ValueError("event time must carry a time zone")
    return moment.astimezone(UTC).strftime(_TIMESTAMP_FORMAT)


def parse_timestamp(text: str) -> datetime:
    """Inverse of `format_timestamp`. Raises `ValueError` for any other form."""
    return datetime.strptime(text, _TIMESTAMP_FORMAT).replace(tzinfo=UTC)


def compute_hash(
    prev_hash: str, seq: int, event_type: str, created_at: str, payload: Mapping[str, Any]
) -> str:
    """The hash of an event. `created_at` is the stored text (see `format_timestamp`)."""
    envelope = {"seq": seq, "type": event_type, "created_at": created_at, "payload": payload}
    return sha256_hex(prev_hash + exact_json(envelope))


def verify_chain(records: Iterable[EventRecord]) -> ChainVerification:
    """Check every event, in order, and stop at the first one that is broken."""
    expected_seq = 1
    previous_hash = GENESIS_HASH
    checked = 0
    for record in records:
        checked += 1
        reason = _broken_link(record, expected_seq, previous_hash)
        if reason is not None:
            return ChainVerification(
                ok=False,
                first_broken_seq=record.seq,
                reason=reason,
                checked=checked,
                last_good_hash=previous_hash,
            )
        expected_seq = record.seq + 1
        previous_hash = record.hash
    return ChainVerification(ok=True, checked=checked, last_good_hash=previous_hash)


def _broken_link(record: EventRecord, expected_seq: int, previous_hash: str) -> BrokenLink | None:
    if record.seq != expected_seq:
        return BrokenLink.SEQUENCE_GAP
    if record.prev_hash != previous_hash:
        return BrokenLink.PREV_HASH_MISMATCH
    try:
        payload = json.loads(record.payload_json)
    except ValueError:
        return BrokenLink.UNREADABLE_PAYLOAD
    if not isinstance(payload, dict):
        return BrokenLink.UNREADABLE_PAYLOAD
    try:
        recomputed = compute_hash(
            record.prev_hash, record.seq, record.type, record.created_at, payload
        )
    except ValueError:
        # NaN or infinity was written into the stored payload.
        return BrokenLink.UNREADABLE_PAYLOAD
    return None if recomputed == record.hash else BrokenLink.HASH_MISMATCH
