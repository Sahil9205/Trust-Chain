"""Full HTTP loop: simulate → run cohort → ingest → learn → params shows two versions."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.sim.cohorts import COHORTS
from tests.api.helpers import api_settings, seed_tiny_cohorts


def test_full_loop_over_http(tmp_path: Path, clean_env: None) -> None:
    settings = api_settings(tmp_path)
    seed_tiny_cohorts(settings, size_s=10, size_l=8, size_h=4)

    with TestClient(create_app(settings)) as client:
        simulated = client.post(
            "/api/simulate/cohort",
            json={"name": "L", "n": 8, "seed": COHORTS["L"].seed},
        )
        assert simulated.status_code == 200

        run = client.post("/api/decisions/run-cohort", json={"cohort": "L"})
        assert run.status_code == 200
        assert run.json()["decided"] == 8

        ingest = client.post("/api/outcomes/ingest", json={"cohort": "L"})
        assert ingest.status_code == 200
        assert ingest.json()["outcomes"] == 8

        learn = client.post("/api/learn", json={})
        assert learn.status_code == 200
        assert learn.json()["version"] == "v1"
        assert learn.json()["parent_version"] == "v0"

        params = client.get("/api/params")
        assert params.status_code == 200
        versions = [item["version"] for item in params.json()]
        assert versions == ["v0", "v1"]
