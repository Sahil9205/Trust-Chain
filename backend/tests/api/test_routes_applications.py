"""POST /api/applications and POST /api/simulate/cohort."""

from app.models.events import EventType
from tests.conftest import rohan_case


def test_create_application_manual_and_generated(tmp_api) -> None:
    settings, client, store = tmp_api
    del settings
    application, claims = rohan_case("MAN-1")
    manual = client.post(
        "/api/applications",
        json={
            "application": application.model_dump(mode="json"),
            "claims": [claim.model_dump(mode="json") for claim in claims],
        },
    )
    assert manual.status_code == 201
    body = manual.json()
    assert body["application_id"] == "MAN-1"
    assert body["claims_count"] == len(claims)
    assert store.find(EventType.APPLICATION_RECEIVED, "MAN-1") is not None

    generated = client.post("/api/applications", json={"generate": True, "seed": 7})
    assert generated.status_code == 201
    gen = generated.json()
    assert gen["application_id"].startswith("API-7-")
    assert gen["claims_count"] >= 1
    assert store.find(EventType.APPLICATION_RECEIVED, gen["application_id"]) is not None


def test_simulate_cohort_writes_summary(tmp_api) -> None:
    settings, client, _store = tmp_api
    response = client.post(
        "/api/simulate/cohort",
        json={"name": "S", "n": 5, "seed": 11},
    )
    assert response.status_code == 200
    summary = response.json()
    assert summary["size"] == 5
    assert "default_rate" in summary
    assert (settings.cohorts_dir / "S.jsonl").exists()
