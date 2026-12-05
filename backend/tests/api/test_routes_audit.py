"""Audit verify, head, events, and the development-only tamper demo."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.audit.store import SqliteEventStore
from app.main import create_app
from app.services.applications import create_manual_application
from app.services.bootstrap import ensure_v0
from app.services.decisions import run_decision
from tests.api.helpers import api_settings
from tests.conftest import AS_OF, rohan_case


def test_audit_verify_and_head(tmp_api) -> None:
    settings, client, store = tmp_api
    ensure_v0(store, settings, now=AS_OF)
    application, claims = rohan_case("AUD-1")
    create_manual_application(store, application, list(claims), settings, now=AS_OF)
    trace = run_decision(store, "AUD-1", now=AS_OF)

    verify = client.get("/api/audit/verify")
    assert verify.status_code == 200
    body = verify.json()
    assert body["ok"] is True
    assert body["first_broken_seq"] is None
    assert body["checked"] >= 2
    assert body["head_hash"] == store.head().hash

    head = client.get("/api/audit/head")
    assert head.status_code == 200
    assert head.json()["seq"] == store.head().seq
    assert head.json()["hash"] == store.head().hash
    assert head.json()["hash"] == trace.integrity.hash  # type: ignore[union-attr]

    events = client.get("/api/audit/events?limit=5")
    assert events.status_code == 200
    page = events.json()
    assert page["total"] >= 2
    assert len(page["items"]) <= 5
    first = page["items"][0]
    assert {"seq", "type", "hash_prefix", "created_at"} <= set(first)
    assert len(first["hash_prefix"]) == 12


def test_tamper_demo_disabled_in_prod(tmp_path: Path, clean_env: None) -> None:
    from tests.api.helpers import seed_tiny_cohorts

    prod = api_settings(tmp_path / "prod", app_env="prod")
    seed_tiny_cohorts(prod, size_s=8, size_l=4, size_h=2)
    prod_store = SqliteEventStore(prod.db_path)
    ensure_v0(prod_store, prod, now=AS_OF)
    application, claims = rohan_case("PROD-1")
    create_manual_application(prod_store, application, list(claims), prod, now=AS_OF)

    prod_client = TestClient(create_app(prod))
    blocked = prod_client.post("/api/audit/tamper-demo", json={})
    assert blocked.status_code == 404

    # Dev path: tamper then verify reports the broken seq.
    dev = api_settings(tmp_path / "dev", app_env="dev")
    seed_tiny_cohorts(dev, size_s=8, size_l=4, size_h=2)
    dev_store = SqliteEventStore(dev.db_path)
    ensure_v0(dev_store, dev, now=AS_OF)
    application, claims = rohan_case("DEV-1")
    create_manual_application(dev_store, application, list(claims), dev, now=AS_OF)
    run_decision(dev_store, "DEV-1", now=AS_OF)
    head_seq = dev_store.head().seq

    dev_client = TestClient(create_app(dev))
    assert dev_client.get("/api/audit/verify").json()["ok"] is True

    tampered = dev_client.post("/api/audit/tamper-demo", json={"seq": head_seq})
    assert tampered.status_code == 200
    assert tampered.json()["seq"] == head_seq

    after = dev_client.get("/api/audit/verify")
    assert after.status_code == 200
    assert after.json()["ok"] is False
    assert after.json()["first_broken_seq"] == head_seq
