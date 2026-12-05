"""Manual and generated application intake."""

from pathlib import Path

from app.audit.store import SqliteEventStore
from app.models.events import EventType
from app.services.applications import create_generated_application, create_manual_application
from tests.api.helpers import api_settings, seed_tiny_cohorts
from tests.conftest import AS_OF, rohan_case


def test_manual_and_generated_store_events(tmp_path: Path, clean_env: None) -> None:
    settings = api_settings(tmp_path)
    seed_tiny_cohorts(settings, size_s=8, size_l=4, size_h=2)
    store = SqliteEventStore(settings.db_path)

    application, claims = rohan_case("APP-M")
    created = create_manual_application(store, application, list(claims), settings, now=AS_OF)
    assert created.application_id == "APP-M"
    assert created.claims_count == len(claims)
    assert store.find(EventType.APPLICATION_RECEIVED, "APP-M") is not None

    generated = create_generated_application(store, seed=99, settings=settings, now=AS_OF)
    assert generated.application_id.startswith("API-99-")
    assert generated.claims_count >= 1
    assert store.find(EventType.APPLICATION_RECEIVED, generated.application_id) is not None
