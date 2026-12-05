"""Storage for the audit log, behind an interface.

`EventStore` is what the rest of the system uses: append an event, read events, verify the
chain. It has no update and no delete. `SqliteEventStore` is the implementation used
here; another database would implement the same methods.

The `events` table is the source of truth. Two other tables are projections that can be
rebuilt from it at any time (`rebuild_projections`):

- `event_keys`: finds an event by its identifier (see `app.models.events.event_key`) and
  guarantees there is only one per identifier;
- `decision_index`: one row per decision, for listing and filtering.
"""

import json
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import ValidationError

from app.audit.chain import (
    GENESIS_HASH,
    ChainVerification,
    EventRecord,
    compute_hash,
    format_timestamp,
    parse_timestamp,
    verify_chain,
)
from app.models.canonical import exact_json
from app.models.events import Event, EventType, event_key
from app.models.trace import DecisionLabel, DecisionSummary, DecisionTrace

SCHEMA_VERSION = 1
BATCH_SIZE = 500
BUSY_TIMEOUT_SECONDS = 10

_EVENT_COLUMNS = "seq, type, created_at, payload_json, prev_hash, hash"

# The triggers make accidental writes impossible through any connection. They do not stop
# someone with access to the file, who can drop them; the hash chain is what exposes that.
_NO_UPDATE_TRIGGER = (
    "CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events "
    "BEGIN SELECT RAISE(ABORT, 'the event log is append-only: events cannot be updated'); END"
)
_NO_DELETE_TRIGGER = (
    "CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events "
    "BEGIN SELECT RAISE(ABORT, 'the event log is append-only: events cannot be deleted'); END"
)
_GUARD_TRIGGERS = f"{_NO_UPDATE_TRIGGER};\n{_NO_DELETE_TRIGGER};"

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS events (
    seq          INTEGER PRIMARY KEY,
    type         TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    prev_hash    TEXT NOT NULL,
    hash         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_type_seq ON events (type, seq);
{_GUARD_TRIGGERS}
CREATE TABLE IF NOT EXISTS event_keys (
    type TEXT NOT NULL,
    key  TEXT NOT NULL,
    seq  INTEGER NOT NULL UNIQUE,
    PRIMARY KEY (type, key)
);
CREATE TABLE IF NOT EXISTS decision_index (
    trace_id       TEXT PRIMARY KEY,
    seq            INTEGER NOT NULL UNIQUE,
    application_id TEXT NOT NULL,
    params_version TEXT NOT NULL,
    label          TEXT NOT NULL,
    p_cal          REAL,
    confidence     REAL NOT NULL,
    conflicts      INTEGER NOT NULL,
    ambiguous      INTEGER NOT NULL,
    missing        INTEGER NOT NULL,
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS decision_index_seq ON decision_index (seq);
CREATE TABLE IF NOT EXISTS llm_cache (
    cache_id       TEXT PRIMARY KEY,
    purpose        TEXT NOT NULL,
    model          TEXT NOT NULL,
    response_json  TEXT NOT NULL,
    response_hash  TEXT NOT NULL
);
"""


class StoreError(Exception):
    """Base class for audit-store errors."""


class DuplicateEventError(StoreError):
    """An event with this type and identifier is already in the log."""

    def __init__(self, event_type: EventType, key: str) -> None:
        super().__init__(f"A {event_type.value} event for {key!r} is already in the log.")
        self.event_type = event_type
        self.key = key


class CorruptEventError(StoreError):
    """A stored event can no longer be read as an event. Run a chain verification."""


class StoreSchemaError(StoreError):
    """The database file was written by a different version of the schema."""


class EventStore(Protocol):
    """The audit log as the rest of the system sees it. Append and read; nothing else."""

    def append(
        self, event_type: EventType, payload: Mapping[str, Any], created_at: datetime
    ) -> Event:
        """Add an event at the end of the chain and return it with its seq and hashes.

        Raises `DuplicateEventError` if an event of this type with the same identifier
        (see `app.models.events.event_key`) already exists.
        """
        ...

    def get(self, seq: int) -> Event | None: ...

    def head(self, event_type: EventType | None = None) -> Event | None:
        """The last event, or the last event of one type."""
        ...

    def find(self, event_type: EventType, key: str) -> Event | None:
        """The event of this type with this identifier."""
        ...

    def iter_events(
        self, event_type: EventType | None = None, after_seq: int = 0
    ) -> Iterator[Event]:
        """Events in seq order, optionally of one type, starting after `after_seq`."""
        ...

    def count(self, event_type: EventType | None = None) -> int: ...

    def verify(self) -> ChainVerification:
        """Check the whole chain from the first event."""
        ...

    def list_decisions(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        label: DecisionLabel | None = None,
        params_version: str | None = None,
    ) -> list[DecisionSummary]:
        """Decisions, newest first."""
        ...

    def count_decisions(
        self, *, label: DecisionLabel | None = None, params_version: str | None = None
    ) -> int: ...


# --- LLM response cache (same SQLite file; not part of the event chain) --------


class SqliteEventStore:
    """`EventStore` on one SQLite file. Opens a connection per operation, so it holds no
    state between calls and can be used from several threads or processes."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            has_events = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'events'"
            ).fetchone()
            if has_events and version != SCHEMA_VERSION:
                raise StoreSchemaError(
                    f"{path} has schema version {version}; this code needs {SCHEMA_VERSION}."
                )
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(_SCHEMA)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    # --- writing ---------------------------------------------------------------

    def append(
        self, event_type: EventType, payload: Mapping[str, Any], created_at: datetime
    ) -> Event:
        event_type = EventType(event_type)
        # Through JSON text and back, so that what is hashed is exactly what is stored.
        payload_json = exact_json(dict(payload))
        stored_payload: dict[str, Any] = json.loads(payload_json)
        key = event_key(event_type, stored_payload)
        summary_source = (
            _decision_payload(stored_payload) if event_type is EventType.DECISION_MADE else None
        )
        timestamp = format_timestamp(created_at)

        # One transaction: reading the head, computing the hash and inserting cannot be
        # interleaved with another writer.
        with self._transaction() as connection:
            head = connection.execute(
                "SELECT seq, hash FROM events ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            seq, prev_hash = (head[0] + 1, head[1]) if head else (1, GENESIS_HASH)
            event_hash = compute_hash(prev_hash, seq, event_type.value, timestamp, stored_payload)
            record = EventRecord(
                seq, event_type.value, timestamp, payload_json, prev_hash, event_hash
            )
            try:
                connection.execute(
                    f"INSERT INTO events ({_EVENT_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?)", record
                )
                _project(connection, record, key, summary_source)
            except sqlite3.IntegrityError as error:
                raise DuplicateEventError(event_type, key) from error
        return _to_event(record)

    def rebuild_projections(self) -> None:
        """Recreate `event_keys` and `decision_index` from the events alone."""
        with self._transaction() as connection:
            connection.execute("DELETE FROM event_keys")
            connection.execute("DELETE FROM decision_index")
            rows = connection.execute(
                f"SELECT {_EVENT_COLUMNS} FROM events ORDER BY seq"
            ).fetchall()
            for row in rows:
                record = EventRecord(*row)
                event = _to_event(record)
                trace = (
                    _decision_payload(event.payload)
                    if event.type is EventType.DECISION_MADE
                    else None
                )
                _project(connection, record, event_key(event.type, event.payload), trace)

    # --- reading ---------------------------------------------------------------

    def get(self, seq: int) -> Event | None:
        return self._one(f"SELECT {_EVENT_COLUMNS} FROM events WHERE seq = ?", (seq,))

    def head(self, event_type: EventType | None = None) -> Event | None:
        if event_type is None:
            return self._one(f"SELECT {_EVENT_COLUMNS} FROM events ORDER BY seq DESC LIMIT 1", ())
        return self._one(
            f"SELECT {_EVENT_COLUMNS} FROM events WHERE type = ? ORDER BY seq DESC LIMIT 1",
            (EventType(event_type).value,),
        )

    def find(self, event_type: EventType, key: str) -> Event | None:
        return self._one(
            f"SELECT {_EVENT_COLUMNS} FROM events WHERE seq = "
            "(SELECT seq FROM event_keys WHERE type = ? AND key = ?)",
            (EventType(event_type).value, key),
        )

    def iter_events(
        self, event_type: EventType | None = None, after_seq: int = 0
    ) -> Iterator[Event]:
        type_name = None if event_type is None else EventType(event_type).value
        for record in self._iter_records(type_name, after_seq):
            yield _to_event(record)

    def count(self, event_type: EventType | None = None) -> int:
        with self._connection() as connection:
            if event_type is None:
                row = connection.execute("SELECT COUNT(*) FROM events").fetchone()
            else:
                row = connection.execute(
                    "SELECT COUNT(*) FROM events WHERE type = ?", (EventType(event_type).value,)
                ).fetchone()
        return int(row[0])

    def verify(self) -> ChainVerification:
        return verify_chain(self._iter_records(None, 0))

    def list_decisions(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        label: DecisionLabel | None = None,
        params_version: str | None = None,
    ) -> list[DecisionSummary]:
        if limit < 1 or offset < 0:
            raise ValueError("limit must be at least 1 and offset must not be negative")
        where, arguments = _decision_filter(label, params_version)
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT trace_id, seq, application_id, params_version, label, p_cal, "
                "confidence, conflicts, ambiguous, missing, created_at "
                f"FROM decision_index {where} ORDER BY seq DESC LIMIT ? OFFSET ?",
                (*arguments, limit, offset),
            ).fetchall()
        return [
            DecisionSummary(
                trace_id=row[0],
                seq=row[1],
                application_id=row[2],
                params_version=row[3],
                label=row[4],
                p_cal=row[5],
                confidence=row[6],
                conflicts=row[7],
                ambiguous=bool(row[8]),
                missing=row[9],
                created_at=parse_timestamp(row[10]),
            )
            for row in rows
        ]

    def count_decisions(
        self, *, label: DecisionLabel | None = None, params_version: str | None = None
    ) -> int:
        where, arguments = _decision_filter(label, params_version)
        with self._connection() as connection:
            row = connection.execute(
                f"SELECT COUNT(*) FROM decision_index {where}", arguments
            ).fetchone()
        return int(row[0])

    # --- LLM cache -------------------------------------------------------------

    def get_llm_cache(self, cache_id: str) -> dict[str, Any] | None:
        """One cached model response, or None. Not part of the hash chain."""
        with self._connection() as connection:
            row = connection.execute(
                "SELECT cache_id, purpose, model, response_json, response_hash "
                "FROM llm_cache WHERE cache_id = ?",
                (cache_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "cache_id": row[0],
            "purpose": row[1],
            "model": row[2],
            "response": json.loads(row[3]),
            "response_hash": row[4],
        }

    def put_llm_cache(
        self,
        *,
        cache_id: str,
        purpose: str,
        model: str,
        response: Mapping[str, Any],
        response_hash: str,
    ) -> None:
        """Store a model response. A second put with the same id is ignored (first wins)."""
        payload_json = exact_json(dict(response))
        with self._transaction() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO llm_cache "
                "(cache_id, purpose, model, response_json, response_hash) "
                "VALUES (?, ?, ?, ?, ?)",
                (cache_id, purpose, model, payload_json, response_hash),
            )

    # --- internals -------------------------------------------------------------

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        # isolation_level=None: no implicit transactions; `_transaction` opens them.
        with closing(
            sqlite3.connect(self.path, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None)
        ) as connection:
            yield connection

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._connection() as connection:
            # IMMEDIATE takes the write lock now, so the head read below cannot go stale.
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
            except BaseException:
                connection.execute("ROLLBACK")
                raise
            connection.execute("COMMIT")

    def _one(self, query: str, arguments: tuple[Any, ...]) -> Event | None:
        with self._connection() as connection:
            row = connection.execute(query, arguments).fetchone()
        return None if row is None else _to_event(EventRecord(*row))

    def _iter_records(self, type_name: str | None, after_seq: int) -> Iterator[EventRecord]:
        """Rows in seq order, read in batches so no connection stays open while the
        caller works on them."""
        type_filter = "" if type_name is None else "AND type = ?"
        type_arguments = () if type_name is None else (type_name,)
        while True:
            with self._connection() as connection:
                rows = connection.execute(
                    f"SELECT {_EVENT_COLUMNS} FROM events WHERE seq > ? {type_filter} "
                    "ORDER BY seq LIMIT ?",
                    (after_seq, *type_arguments, BATCH_SIZE),
                ).fetchall()
            if not rows:
                return
            for row in rows:
                yield EventRecord(*row)
            after_seq = rows[-1][0]


def tamper_payload(store: SqliteEventStore, seq: int, payload: Mapping[str, Any]) -> None:
    """Overwrite the stored payload of one event WITHOUT fixing its hash.

    For demonstrations and tests only: it does what someone with direct access to the
    database file could do, so that `verify` can be shown to catch it. It is not part of
    `EventStore`, and nothing in the application's normal operation calls it.
    """
    with store._transaction() as connection:
        connection.execute("DROP TRIGGER events_no_update")
        changed = connection.execute(
            "UPDATE events SET payload_json = ? WHERE seq = ?", (exact_json(dict(payload)), seq)
        ).rowcount
        connection.execute(_NO_UPDATE_TRIGGER)
        if changed != 1:
            raise LookupError(f"no event with seq {seq}")


def _decision_payload(payload: Mapping[str, Any]) -> DecisionTrace:
    """A DECISION_MADE payload as a trace. It must not carry `integrity`: the chain
    position is known only after the event is written (D6)."""
    if payload.get("integrity") is not None:
        raise ValueError("a DECISION_MADE payload must not contain an integrity block")
    try:
        return DecisionTrace.model_validate(payload)
    except ValidationError as error:
        raise ValueError(f"DECISION_MADE payload is not a valid decision trace: {error}") from error


def _project(
    connection: sqlite3.Connection,
    record: EventRecord,
    key: str,
    trace: DecisionTrace | None,
) -> None:
    """Write the projection rows of one event, inside the caller's transaction."""
    connection.execute(
        "INSERT INTO event_keys (type, key, seq) VALUES (?, ?, ?)",
        (record.type, key, record.seq),
    )
    if trace is not None:
        summary = DecisionSummary.from_trace(trace, record.seq, parse_timestamp(record.created_at))
        connection.execute(
            "INSERT INTO decision_index (trace_id, seq, application_id, params_version, label, "
            "p_cal, confidence, conflicts, ambiguous, missing, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                summary.trace_id,
                summary.seq,
                summary.application_id,
                summary.params_version,
                summary.label.value,
                summary.p_cal,
                summary.confidence,
                summary.conflicts,
                int(summary.ambiguous),
                summary.missing,
                record.created_at,
            ),
        )


def _decision_filter(
    label: DecisionLabel | None, params_version: str | None
) -> tuple[str, tuple[Any, ...]]:
    conditions: list[str] = []
    arguments: list[Any] = []
    if label is not None:
        conditions.append("label = ?")
        arguments.append(DecisionLabel(label).value)
    if params_version is not None:
        conditions.append("params_version = ?")
        arguments.append(params_version)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    return where, tuple(arguments)


def _to_event(record: EventRecord) -> Event:
    try:
        return Event(
            seq=record.seq,
            type=EventType(record.type),
            payload=json.loads(record.payload_json),
            prev_hash=record.prev_hash,
            hash=record.hash,
            created_at=parse_timestamp(record.created_at),
        )
    except ValueError as error:  # includes pydantic's ValidationError and JSON errors
        raise CorruptEventError(
            f"Event {record.seq} cannot be read ({error}). Verify the chain."
        ) from error
