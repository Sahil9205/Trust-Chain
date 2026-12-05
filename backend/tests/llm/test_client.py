from typing import Any

import pytest

from app.config import Settings
from app.llm.client import (
    PURPOSE_EXTRACT,
    PURPOSE_NLI,
    AnthropicLLM,
    MockLLM,
    get_llm_client,
)


def test_mock_llm_is_deterministic() -> None:
    first = MockLLM()
    second = MockLLM()
    prompt = "notes:\nI earn about 55000 per month. My job is permanent.\n"
    schema: dict[str, Any] = {}

    a = first.complete(PURPOSE_EXTRACT, "sys", prompt, schema)
    b = first.complete(PURPOSE_EXTRACT, "sys", prompt, schema)
    c = second.complete(PURPOSE_EXTRACT, "sys", prompt, schema)

    assert a == b == c
    assert a["claims"][0]["attribute"] == "monthly_income"
    assert a["claims"][0]["value"] == 55_000
    assert a["claims"][1]["attribute"] == "employment_type"
    assert a["claims"][1]["value"] == "permanent"


def test_mock_nli_contradiction_and_support() -> None:
    client = MockLLM()
    contradict = client.complete(
        PURPOSE_NLI,
        "sys",
        "claim_a: permanent\nclaim_b: contract\n",
        {},
    )
    support = client.complete(
        PURPOSE_NLI,
        "sys",
        "claim_a: full-time\nclaim_b: permanent\n",
        {},
    )

    assert contradict["label"] == "CONTRADICT"
    assert support["label"] == "SUPPORT"


def test_anthropic_requires_key_and_model() -> None:
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        AnthropicLLM(api_key="", model="claude-sonnet-4-5")
    with pytest.raises(ValueError, match="LLM_MODEL"):
        AnthropicLLM(api_key="sk-test", model="")

    settings = Settings(
        _env_file=None,
        llm_provider="anthropic",
        anthropic_api_key="",
        llm_model="",
    )
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        get_llm_client(settings)


def test_get_llm_client_defaults_to_mock(settings: Settings) -> None:
    client = get_llm_client(settings)
    assert client.model_name == "mock"
