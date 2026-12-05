from typing import Any

from app.llm.cache import CachedLLM, MemoryLLMCache, make_cache_id
from app.llm.client import PURPOSE_EXTRACT, MockLLM


class CountingLLM:
    model_name = "counter"

    def __init__(self) -> None:
        self.calls = 0

    def complete(
        self, purpose: str, system: str, prompt: str, schema: dict[str, Any]
    ) -> dict[str, Any]:
        self.calls += 1
        return MockLLM().complete(purpose, system, prompt, schema)


def test_cache_hit_skips_provider() -> None:
    provider = CountingLLM()
    cached = CachedLLM(provider, MemoryLLMCache())
    prompt = "notes:\nI earn about 40000 per month. My job is contract.\n"

    first = cached.complete(PURPOSE_EXTRACT, "sys", prompt, {})
    second = cached.complete(PURPOSE_EXTRACT, "sys", prompt, {})

    assert first == second
    assert provider.calls == 1
    assert cached.provider_calls == 1
    assert len(cached.calls) == 2
    assert cached.calls[0].cache_id == cached.calls[1].cache_id


def test_cache_id_depends_on_prompt() -> None:
    base = make_cache_id("extract_claims", "mock", "sys", "notes:\na\n")
    other_prompt = make_cache_id("extract_claims", "mock", "sys", "notes:\nb\n")
    other_purpose = make_cache_id("nli_judgment", "mock", "sys", "notes:\na\n")
    other_model = make_cache_id("extract_claims", "other", "sys", "notes:\na\n")

    assert len({base, other_prompt, other_purpose, other_model}) == 4
