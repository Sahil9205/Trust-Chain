"""Prompt-hash cache for language-model calls.

Every call is keyed by `sha256(purpose | model | system | prompt)`. A hit returns the
stored JSON without calling the provider. Each use is recorded as an `LLMCallRef` so a
replay can re-read the same entries and detect a tampered response.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.llm.client import LLMClient
from app.models.canonical import canonical_hash, exact_json
from app.models.trace import LLMCallRef


def make_cache_id(purpose: str, model: str, system: str, prompt: str) -> str:
    """Stable id for one call. Changing any of the four inputs changes the id."""
    material = f"{purpose}|{model}|{system}|{prompt}"
    return hashlib.sha256(material.encode()).hexdigest()


def response_hash(response: Mapping[str, Any]) -> str:
    """Hash of the cached JSON object (canonical six-decimal form)."""
    return canonical_hash(dict(response))


@dataclass(frozen=True)
class CacheEntry:
    cache_id: str
    purpose: str
    model: str
    response: dict[str, Any]
    response_hash: str


class LLMCache(Protocol):
    """Get and put cached LLM responses. Implementations may be in memory or SQLite."""

    def get(self, cache_id: str) -> CacheEntry | None: ...

    def put(
        self, *, cache_id: str, purpose: str, model: str, response: Mapping[str, Any]
    ) -> CacheEntry: ...


class MemoryLLMCache:
    """Process-local cache. Used when deciding without an audit database."""

    def __init__(self) -> None:
        self._entries: dict[str, CacheEntry] = {}

    def get(self, cache_id: str) -> CacheEntry | None:
        return self._entries.get(cache_id)

    def put(
        self, *, cache_id: str, purpose: str, model: str, response: Mapping[str, Any]
    ) -> CacheEntry:
        payload = json.loads(exact_json(dict(response)))
        entry = CacheEntry(
            cache_id=cache_id,
            purpose=purpose,
            model=model,
            response=payload,
            response_hash=response_hash(payload),
        )
        self._entries[cache_id] = entry
        return entry


class StoreLLMCache:
    """LLM cache rows in the same SQLite file as the audit log."""

    def __init__(self, store: Any) -> None:
        # `store` is a SqliteEventStore; typed loosely so llm does not import audit at
        # module load in a way that hard-wires the two packages beyond the method names.
        self._store = store

    def get(self, cache_id: str) -> CacheEntry | None:
        row = self._store.get_llm_cache(cache_id)
        if row is None:
            return None
        return CacheEntry(
            cache_id=row["cache_id"],
            purpose=row["purpose"],
            model=row["model"],
            response=row["response"],
            response_hash=row["response_hash"],
        )

    def put(
        self, *, cache_id: str, purpose: str, model: str, response: Mapping[str, Any]
    ) -> CacheEntry:
        payload = json.loads(exact_json(dict(response)))
        entry = CacheEntry(
            cache_id=cache_id,
            purpose=purpose,
            model=model,
            response=payload,
            response_hash=response_hash(payload),
        )
        self._store.put_llm_cache(
            cache_id=entry.cache_id,
            purpose=entry.purpose,
            model=entry.model,
            response=entry.response,
            response_hash=entry.response_hash,
        )
        # Re-read so a concurrent first-writer's payload is what we return.
        stored = self.get(cache_id)
        return stored if stored is not None else entry


@dataclass
class CachedLLM:
    """Wraps a provider: cache hit skips the provider; every call appends an `LLMCallRef`."""

    client: LLMClient
    cache: LLMCache
    calls: list[LLMCallRef] = field(default_factory=list)
    provider_calls: int = 0

    @property
    def model_name(self) -> str:
        return self.client.model_name

    def complete(
        self, purpose: str, system: str, prompt: str, schema: dict[str, Any]
    ) -> dict[str, Any]:
        cache_id = make_cache_id(purpose, self.client.model_name, system, prompt)
        entry = self.cache.get(cache_id)
        if entry is None:
            response = self.client.complete(purpose, system, prompt, schema)
            self.provider_calls += 1
            entry = self.cache.put(
                cache_id=cache_id,
                purpose=purpose,
                model=self.client.model_name,
                response=response,
            )
        self.calls.append(
            LLMCallRef(
                cache_id=entry.cache_id,
                purpose=entry.purpose,
                response_hash=entry.response_hash,
            )
        )
        return dict(entry.response)

    def take_calls(self) -> tuple[LLMCallRef, ...]:
        """The refs recorded since construction or the last take, then clear the list."""
        recorded = tuple(self.calls)
        self.calls.clear()
        return recorded
