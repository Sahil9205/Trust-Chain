"""Audit chain: verify, head, events, and the development-only tamper demo."""

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import SettingsDep, StoreDep
from app.api.errors import ApiError
from app.audit.store import tamper_payload
from app.models.events import EventType

router = APIRouter(prefix="/api/audit", tags=["audit"])


class VerifyResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    ok: bool
    first_broken_seq: int | None = None
    checked: int = Field(ge=0)
    head_hash: str | None = None


class HeadResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    seq: int
    hash: str


class EventSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    seq: int
    type: str
    hash_prefix: str
    created_at: str


class EventsPage(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[EventSummary]
    total: int


class TamperRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seq: int | None = Field(default=None, ge=1)


class TamperResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    seq: int
    message: str


@router.get("/verify", response_model=VerifyResponse)
def verify(store: StoreDep) -> VerifyResponse:
    result = store.verify()
    head = store.head()
    return VerifyResponse(
        ok=result.ok,
        first_broken_seq=result.first_broken_seq,
        checked=result.checked,
        head_hash=head.hash if head is not None else None,
    )


@router.get("/head", response_model=HeadResponse)
def head(store: StoreDep) -> HeadResponse:
    event = store.head()
    if event is None:
        raise ApiError(404, "empty_log", "The audit log holds no events yet.")
    return HeadResponse(seq=event.seq, hash=event.hash)


@router.get("/events", response_model=EventsPage)
def events(
    store: StoreDep,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    type: EventType | None = None,
) -> EventsPage:
    all_events = list(store.iter_events(event_type=type))
    total = len(all_events)
    # Newest first for the audit page.
    all_events.reverse()
    page = all_events[offset : offset + limit]
    items = [
        EventSummary(
            seq=event.seq,
            type=event.type.value,
            hash_prefix=event.hash[:12],
            created_at=event.created_at.isoformat(),
        )
        for event in page
    ]
    return EventsPage(items=items, total=total)


@router.post("/tamper-demo", response_model=TamperResponse)
def tamper_demo(body: TamperRequest, store: StoreDep, settings: SettingsDep) -> TamperResponse:
    if not settings.is_dev:
        raise ApiError(404, "not_found", "Tamper demo is only available when APP_ENV=dev.")
    target = body.seq
    if target is None:
        head_event = store.head()
        if head_event is None:
            raise ApiError(404, "empty_log", "The audit log holds no events yet.")
        target = head_event.seq
    event = store.get(target)
    if event is None:
        raise ApiError(404, "event_not_found", f"No event with seq {target}.")
    # Corrupt one string field if present; otherwise inject a marker key.
    payload: dict[str, Any] = dict(event.payload)
    if "application_id" in payload and isinstance(payload["application_id"], str):
        payload["application_id"] = payload["application_id"] + "-TAMPERED"
    elif "trace_id" in payload and isinstance(payload["trace_id"], str):
        payload["trace_id"] = payload["trace_id"] + "-TAMPERED"
    else:
        payload["_tampered"] = True
    tamper_payload(store, target, payload)
    return TamperResponse(seq=target, message=f"Payload of event {target} was corrupted.")
