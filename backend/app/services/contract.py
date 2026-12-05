"""Export the OpenAPI document and response fixtures for the dashboard contract."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.audit.store import SqliteEventStore
from app.config import REPO_ROOT, Settings
from app.domain.loan import ATTRIBUTE_UNITS
from app.main import create_app
from app.models.application import Application
from app.models.claim import Attribute, Claim, SourceType
from app.services.applications import create_manual_application
from app.services.bootstrap import ensure_v0
from app.services.decisions import run_decision
from app.services.experiment import RESULT_FILE_NAME, ExperimentConfig, run_experiment, write_result
from app.sim.cohorts import COHORTS, build_cohort, save_cohort

AS_OF = datetime(2026, 11, 2, 10, 30, tzinfo=UTC)
SOURCE_IDS: dict[SourceType, str] = {
    SourceType.SELF_DECLARED: "application_form",
    SourceType.SALARY_SLIP: "salary_slip",
    SourceType.ITR: "itr",
    SourceType.EMPLOYER_VERIFICATION: "employer_hr",
    SourceType.BUREAU_API: "bureau_api",
}

FIXTURE_NAMES: tuple[str, ...] = (
    "health",
    "application_created",
    "decision_trace",
    "decision_list",
    "decision_detail",
    "replay",
    "counterfactuals",
    "cohort_summary",
    "cohort_run",
    "ingest",
    "learn",
    "params",
    "sources_reliability",
    "metrics_calibration",
    "metrics_summary",
    "metrics_learning_curve",
    "metrics_attribution",
    "audit_verify",
    "audit_head",
    "audit_events",
)


def export_contract(
    docs_dir: Path | None = None,
    frontend_fixtures_dir: Path | None = None,
    *,
    work_dir: Path | None = None,
) -> dict[str, Path]:
    """Write `docs/openapi.json`, `docs/fixtures/*.json`, and copy fixtures to the frontend."""
    docs = docs_dir or (REPO_ROOT / "docs")
    frontend = frontend_fixtures_dir or (REPO_ROOT / "frontend" / "lib" / "fixtures")
    root = work_dir or (docs / ".contract_work")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)

    settings = Settings(
        _env_file=None,
        app_env="dev",
        llm_provider="mock",
        data_dir=root / "data",
        db_path=root / "data" / "trustchain.db",
        results_dir=root / "results",
        policy_pack_path=REPO_ROOT / "policy_packs" / "loan_v1.yaml",
    )
    settings.cohorts_dir.mkdir(parents=True, exist_ok=True)
    settings.results_dir.mkdir(parents=True, exist_ok=True)

    for name, size in (("S", 12), ("L", 10), ("H", 6)):
        save_cohort(build_cohort(COHORTS[name], size=size), settings.cohorts_dir / f"{name}.jsonl")

    store = SqliteEventStore(settings.db_path)
    ensure_v0(store, settings, now=AS_OF)

    application, claims = _rohan("ROHAN-1")
    create_manual_application(store, application, list(claims), settings, now=AS_OF)
    rohan_trace = run_decision(store, "ROHAN-1", now=AS_OF)

    _ensure_experiment_result(settings)

    app = create_app(settings)
    written: dict[str, Path] = {}

    docs.mkdir(parents=True, exist_ok=True)
    openapi_path = docs / "openapi.json"
    openapi_path.write_text(
        json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    written["openapi"] = openapi_path

    fixtures_dir = docs / "fixtures"
    if fixtures_dir.exists():
        shutil.rmtree(fixtures_dir)
    fixtures_dir.mkdir(parents=True)

    with TestClient(app) as client:
        payloads = _collect_fixtures(client, rohan_trace.trace_id)

    for name, body in payloads.items():
        path = fixtures_dir / f"{name}.json"
        path.write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written[name] = path

    frontend.mkdir(parents=True, exist_ok=True)
    for path in fixtures_dir.glob("*.json"):
        if path.stem == "meta":
            continue
        target = frontend / path.name
        shutil.copy2(path, target)
        written[f"frontend:{path.stem}"] = target

    shutil.rmtree(root, ignore_errors=True)
    return written


def _ensure_experiment_result(settings: Settings) -> None:
    result_path = settings.results_dir / RESULT_FILE_NAME
    if result_path.exists():
        return
    side = settings.data_dir / "experiment_side.db"
    side_store = SqliteEventStore(side)
    result = run_experiment(
        side_store,
        settings,
        ExperimentConfig(bootstrap_resamples=20, learning_curve_points=(0, 5, 10)),
    )
    write_result(result, result_path)


def _claim(
    source_type: SourceType,
    attribute: Attribute,
    value: float,
    *,
    age_days: float,
    application_id: str,
) -> Claim:
    return Claim.create(
        application_id=application_id,
        attribute=attribute,
        value=value,
        unit=ATTRIBUTE_UNITS[attribute],
        source_id=SOURCE_IDS[source_type],
        source_type=source_type,
        observed_at=AS_OF - timedelta(days=age_days),
        raw_ref=f"{SOURCE_IDS[source_type]}:contract",
    )


def _rohan(application_id: str) -> tuple[Application, tuple[Claim, ...]]:
    application = Application(
        application_id=application_id,
        requested_amount=200_000,
        tenor_months=36,
        annual_rate=0.14,
        as_of=AS_OF,
    )
    claims = (
        _claim(
            SourceType.SELF_DECLARED,
            Attribute.MONTHLY_INCOME,
            80_000,
            age_days=0,
            application_id=application_id,
        ),
        _claim(
            SourceType.SELF_DECLARED,
            Attribute.TENURE_MONTHS,
            36,
            age_days=0,
            application_id=application_id,
        ),
        _claim(
            SourceType.SELF_DECLARED,
            Attribute.EXISTING_EMI,
            5_000,
            age_days=0,
            application_id=application_id,
        ),
        _claim(
            SourceType.SALARY_SLIP,
            Attribute.MONTHLY_INCOME,
            80_500,
            age_days=12,
            application_id=application_id,
        ),
        _claim(
            SourceType.EMPLOYER_VERIFICATION,
            Attribute.TENURE_MONTHS,
            8,
            age_days=3,
            application_id=application_id,
        ),
        _claim(
            SourceType.BUREAU_API,
            Attribute.BUREAU_SCORE,
            760,
            age_days=5,
            application_id=application_id,
        ),
        _claim(
            SourceType.BUREAU_API,
            Attribute.EXISTING_EMI,
            5_100,
            age_days=5,
            application_id=application_id,
        ),
    )
    return application, claims


def _collect_fixtures(client: TestClient, rohan_trace_id: str) -> dict[str, Any]:
    def get(path: str) -> Any:
        response = client.get(path)
        response.raise_for_status()
        return response.json()

    def post(path: str, body: dict[str, Any] | None = None) -> Any:
        response = client.post(path, json=body or {})
        response.raise_for_status()
        return response.json()

    health = get("/api/health")
    created = post("/api/applications", {"generate": True, "seed": 42})
    run_response = client.post(f"/api/decisions/{created['application_id']}/run")
    run_response.raise_for_status()
    decision_trace = run_response.json()

    decision_list = get("/api/decisions?limit=5")
    decision_detail = get(f"/api/decisions/{rohan_trace_id}")
    replay = post(f"/api/decisions/{rohan_trace_id}/replay")
    counterfactuals = get(f"/api/decisions/{rohan_trace_id}/counterfactuals")

    cohort_summary = post("/api/simulate/cohort", {"name": "L", "n": 8, "seed": 99})
    # Simulate overwrote L.jsonl; rebuild the size the store's decisions expect for ingest.
    # Re-write L at size 10 so ids match what run-cohort will decide next.
    settings_data = Path(client.app.state.settings.cohorts_dir)
    save_cohort(build_cohort(COHORTS["L"], size=10), settings_data / "L.jsonl")

    cohort_run = post("/api/decisions/run-cohort", {"cohort": "L", "params_version": "v0"})
    ingest = post("/api/outcomes/ingest", {"cohort": "L"})
    learn = post("/api/learn", {})
    params = get("/api/params")
    sources = get("/api/sources/reliability")

    metrics_calibration = get("/api/metrics/calibration?version=v0")
    metrics_summary = get("/api/metrics/summary")
    metrics_learning_curve = get("/api/metrics/learning-curve")
    metrics_attribution = get("/api/metrics/attribution")

    audit_verify = get("/api/audit/verify")
    audit_head = get("/api/audit/head")
    audit_events = get("/api/audit/events?limit=10")

    return {
        "health": health,
        "application_created": created,
        "decision_trace": decision_trace,
        "decision_list": decision_list,
        "decision_detail": decision_detail,
        "replay": replay,
        "counterfactuals": counterfactuals,
        "cohort_summary": cohort_summary,
        "cohort_run": cohort_run,
        "ingest": ingest,
        "learn": learn,
        "params": params,
        "sources_reliability": sources,
        "metrics_calibration": metrics_calibration,
        "metrics_summary": metrics_summary,
        "metrics_learning_curve": metrics_learning_curve,
        "metrics_attribution": metrics_attribution,
        "audit_verify": audit_verify,
        "audit_head": audit_head,
        "audit_events": audit_events,
        "meta": {
            "exported_at": datetime.now(UTC).isoformat(),
            "rohan_trace_id": rohan_trace_id,
            "fixture_names": list(FIXTURE_NAMES),
        },
    }
