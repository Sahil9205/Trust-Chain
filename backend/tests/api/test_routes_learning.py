"""Outcome ingest, learn, params and source reliability routes."""

from tests.api.helpers import seed_tiny_cohorts


def test_ingest_learn_and_params(tmp_api) -> None:
    settings, client, _store = tmp_api
    seed_tiny_cohorts(settings, size_s=8, size_l=6, size_h=4)

    run = client.post("/api/decisions/run-cohort", json={"cohort": "L"})
    assert run.status_code == 200

    ingest = client.post("/api/outcomes/ingest", json={"cohort": "L"})
    assert ingest.status_code == 200
    body = ingest.json()
    assert body["outcomes"] == 6
    assert body["random_audits"] >= 1
    assert body["miss_investigations"] >= 0
    assert body["attributions"] == body["miss_investigations"]

    learn = client.post("/api/learn", json={})
    assert learn.status_code == 200
    learned = learn.json()
    assert learned["version"] == "v1"
    assert learned["parent_version"] == "v0"
    assert learned["diff"] is not None

    params = client.get("/api/params")
    assert params.status_code == 200
    versions = params.json()
    assert [item["version"] for item in versions] == ["v0", "v1"]
    assert versions[1]["diff"] is not None

    reliability = client.get("/api/sources/reliability")
    assert reliability.status_code == 200
    assert isinstance(reliability.json(), list)
    assert len(reliability.json()) >= 1
