from collections.abc import Callable

from app.llm.cache import CachedLLM, MemoryLLMCache
from app.llm.client import MockLLM
from app.llm.extract import NOTES_SOURCE_ID, extract_claims
from app.models.application import Application
from app.models.claim import Attribute, SourceType


def test_extract_valid_claims(make_application: Callable[..., Application]) -> None:
    application = make_application(notes="I earn about 62000 per month. My job is permanent.")
    result = extract_claims(application, CachedLLM(MockLLM(), MemoryLLMCache()))

    assert result.dropped == 0
    assert len(result.claims) == 2
    income, job = result.claims
    assert income.attribute is Attribute.MONTHLY_INCOME
    assert income.value == 62_000
    assert income.source_type is SourceType.SELF_DECLARED
    assert income.source_id == NOTES_SOURCE_ID
    assert job.attribute is Attribute.EMPLOYMENT_TYPE
    assert job.text_value == "permanent"
    assert job.source_type is SourceType.SELF_DECLARED


def test_extract_rejects_unknown_and_out_of_range(
    make_application: Callable[..., Application],
) -> None:
    class StubLLM:
        model_name = "stub"

        def complete(self, purpose, system, prompt, schema):
            return {
                "claims": [
                    {
                        "attribute": "net_worth",
                        "value": 1_000_000,
                        "unit": "INR",
                        "snippet": "net worth",
                    },
                    {
                        "attribute": "monthly_income",
                        "value": -5,
                        "unit": "INR/month",
                        "snippet": "negative",
                    },
                    {
                        "attribute": "bureau_score",
                        "value": 950,
                        "unit": "points",
                        "snippet": "too high",
                    },
                    {
                        "attribute": "monthly_income",
                        "value": 50_000,
                        "unit": "INR/month",
                        "snippet": "ok income",
                    },
                ]
            }

    application = make_application(notes="anything non-empty")
    result = extract_claims(application, CachedLLM(StubLLM(), MemoryLLMCache()))

    assert result.dropped == 3
    assert len(result.claims) == 1
    assert result.claims[0].value == 50_000


def test_extract_without_notes_is_empty(make_application: Callable[..., Application]) -> None:
    result = extract_claims(make_application(), CachedLLM(MockLLM(), MemoryLLMCache()))
    assert result == ((), 0)
