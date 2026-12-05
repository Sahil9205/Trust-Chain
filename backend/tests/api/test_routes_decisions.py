"""Decision run, list, get, replay, counterfactuals."""

from app.models.events import EventType
from app.models.trace import DecisionLabel
from app.services.applications import create_manual_application
from app.services.bootstrap import ensure_v0
from app.services.decisions import run_decision
from tests.api.helpers import seed_tiny_cohorts
from tests.conftest import AS_OF, rohan_case


def _seed_rohan(settings, store, application_id: str = "ROHAN-1"):
    ensure_v0(store, settings, now=AS_OF)
    application, claims = rohan_case(application_id)
    create_manual_application(store, application, list(claims), settings, now=AS_OF)
    return run_decision(store, application_id, now=AS_OF)


def test_run_and_get_decision(tmp_api) -> None:
    settings, client, store = tmp_api
    ensure_v0(store, settings, now=AS_OF)
    application, claims = rohan_case("DEC-1")
    created = client.post(
        "/api/applications",
        json={
            "application": application.model_dump(mode="json"),
            "claims": [c.model_dump(mode="json") for c in claims],
        },
    )
    assert created.status_code == 201

    run = client.post("/api/decisions/DEC-1/run")
    assert run.status_code == 200
    trace = run.json()
    assert trace["application_id"] == "DEC-1"
    assert trace["integrity"] is not None
    assert "hash" in trace["integrity"]

    detail = client.get(f"/api/decisions/{trace['trace_id']}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["trace"]["trace_id"] == trace["trace_id"]
    assert body["trace"]["integrity"]["hash"] == trace["integrity"]["hash"]
    assert body["outcome"] is None
    assert body["attribution"] is None


def test_list_decisions_filters(tmp_api) -> None:
    settings, client, store = tmp_api
    ensure_v0(store, settings, now=AS_OF)
    cases = [
        ("LBL-A", {"employer_tenure": 36, "bureau_score": 760}),  # likely APPROVE
        ("LBL-R", {"employer_tenure": 8, "bureau_score": 760}),  # REFER
        ("LBL-X", {"employer_tenure": 36, "bureau_score": 600}),  # REJECT
    ]
    for app_id, kwargs in cases:
        application, claims = rohan_case(app_id, **kwargs)
        create_manual_application(store, application, list(claims), settings, now=AS_OF)
        run_decision(store, app_id, now=AS_OF)

    all_page = client.get("/api/decisions?limit=50")
    assert all_page.status_code == 200
    assert all_page.json()["total"] == 3

    refer = client.get("/api/decisions?label=REFER_TO_HUMAN")
    assert refer.status_code == 200
    assert refer.json()["total"] >= 1
    assert all(item["label"] == "REFER_TO_HUMAN" for item in refer.json()["items"])

    conflict = client.get("/api/decisions?conflict=true")
    assert conflict.status_code == 200
    assert conflict.json()["total"] >= 1
    assert all(item["has_conflict"] for item in conflict.json()["items"])

    low = client.get("/api/decisions?low_confidence=true")
    assert low.status_code == 200
    # Pagination
    page = client.get("/api/decisions?limit=1&offset=1")
    assert page.status_code == 200
    assert len(page.json()["items"]) == 1
    assert page.json()["total"] == 3


def test_unknown_ids_return_404(tmp_api) -> None:
    _settings, client, _store = tmp_api
    missing_app = client.post("/api/decisions/NO-SUCH-APP/run")
    assert missing_app.status_code == 404
    err = missing_app.json()["error"]
    assert err["code"] in {"application_not_found", "not_found"}
    assert "message" in err and "details" in err

    missing_trace = client.get("/api/decisions/trc_deadbeefdeadbeef")
    assert missing_trace.status_code == 404
    assert missing_trace.json()["error"]["code"] in {"trace_not_found", "not_found"}


def test_replay_endpoint(tmp_api) -> None:
    settings, client, store = tmp_api
    trace = _seed_rohan(settings, store)
    response = client.post(f"/api/decisions/{trace.trace_id}/replay")
    assert response.status_code == 200
    body = response.json()
    assert body["match"] is True
    assert body["stored_hash"] == body["replayed_hash"]


def test_counterfactuals_endpoint_flips_rohan(tmp_api) -> None:
    settings, client, store = tmp_api
    trace = _seed_rohan(settings, store)
    assert trace.stages.decision.label is DecisionLabel.REFER_TO_HUMAN
    response = client.get(f"/api/decisions/{trace.trace_id}/counterfactuals")
    assert response.status_code == 200
    body = response.json()
    assert body["original"]["label"] == "REFER_TO_HUMAN"
    assert body["flipped"] is True
    flips = [s for s in body["scenarios"] if s["new_decision"] != "REFER_TO_HUMAN"]
    assert flips, "expected at least one label-flipping scenario"
    tenure = [s for s in flips if s["lever"] == "tenure_verified_at_threshold"]
    assert tenure and tenure[0]["hypothetical"] is True


def test_run_cohort(tmp_api) -> None:
    settings, client, store = tmp_api
    seed_tiny_cohorts(settings, size_s=4, size_l=3, size_h=2)
    response = client.post(
        "/api/decisions/run-cohort",
        json={"cohort": "L", "params_version": "v0"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["decided"] == 3
    assert sum(body["by_label"].values()) == 3
    assert store.count(EventType.DECISION_MADE) == 3
