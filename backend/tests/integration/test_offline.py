"""Offline end-to-end: mock provider, cache replay, no network."""

from pathlib import Path

from app.audit.store import SqliteEventStore
from app.llm.cache import StoreLLMCache
from app.llm.client import DisabledLLM, MockLLM
from app.models.params import Params
from app.services.bootstrap import store_params
from app.services.decisions import decide, replay, run_decision, submit_application
from tests.conftest import AS_OF, rohan_case


def test_offline_end_to_end(params_v0: Params, monkeypatch) -> None:
    # Block accidental network use by the stdlib HTTP client.
    import socket

    def _blocked(*_args, **_kwargs):
        raise AssertionError("network access is not allowed in the offline test")

    monkeypatch.setattr(socket, "create_connection", _blocked)

    application, claims = rohan_case("T-off")
    application = application.model_copy(
        update={"notes": "I earn about 80000 per month. My job is permanent."}
    )
    trace = decide(application, claims, params_v0, llm=MockLLM())

    assert trace.stages.explanation.validated is True
    assert trace.stages.explanation.text.startswith("Decision:")
    assert len(trace.stages.llm_calls) >= 1


def test_replay_reuses_cache(tmp_path: Path, params_v0: Params) -> None:
    store = SqliteEventStore(tmp_path / "audit.db")
    store_params(store, params_v0, AS_OF)

    application, claims = rohan_case("T-replay")
    application = application.model_copy(
        update={"notes": "I earn about 80000 per month. My job is permanent."}
    )
    submit_application(store, application, claims, now=AS_OF)
    stored = run_decision(store, application.application_id, now=AS_OF, llm=MockLLM())

    assert stored.stages.llm_calls
    cache = StoreLLMCache(store)
    for ref in stored.stages.llm_calls:
        assert cache.get(ref.cache_id) is not None

    result = replay(store, stored.trace_id, llm=DisabledLLM())
    assert result.match is True
    assert result.diff == ()
