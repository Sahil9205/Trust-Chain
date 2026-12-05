"""Contract export: fixtures validate against the response models they document."""

import json
from pathlib import Path

from app.api.routes_audit import EventsPage, HeadResponse, VerifyResponse
from app.api.routes_decisions import CounterfactualsResponse
from app.api.routes_learning import IngestResponse, LearnResponse
from app.models.trace import DecisionTrace, ReplayResult
from app.services.applications import ApplicationCreated
from app.services.contract import FIXTURE_NAMES, export_contract
from app.services.decisions import CohortRunResult, DecisionDetail, DecisionListPage
from app.sim.cohorts import CohortSummary

# Fixture file stem -> response model (or None when the body is a free-form dict/list).
FIXTURE_MODELS: dict[str, type | None] = {
    "health": None,
    "application_created": ApplicationCreated,
    "decision_trace": DecisionTrace,
    "decision_list": DecisionListPage,
    "decision_detail": DecisionDetail,
    "replay": ReplayResult,
    "counterfactuals": CounterfactualsResponse,
    "cohort_summary": CohortSummary,
    "cohort_run": CohortRunResult,
    "ingest": IngestResponse,
    "learn": LearnResponse,
    "params": None,
    "sources_reliability": None,
    "metrics_calibration": None,
    "metrics_summary": None,
    "metrics_learning_curve": None,
    "metrics_attribution": None,
    "audit_verify": VerifyResponse,
    "audit_head": HeadResponse,
    "audit_events": EventsPage,
}


def test_fixtures_match_schemas(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    frontend = tmp_path / "frontend_fixtures"
    written = export_contract(
        docs_dir=docs, frontend_fixtures_dir=frontend, work_dir=tmp_path / "work"
    )

    assert (docs / "openapi.json").exists()
    openapi = json.loads((docs / "openapi.json").read_text(encoding="utf-8"))
    paths = openapi["paths"]
    for required in (
        "/api/applications",
        "/api/decisions",
        "/api/decisions/{application_id}/run",
        "/api/decisions/{trace_id}/counterfactuals",
        "/api/metrics/summary",
        "/api/audit/verify",
    ):
        assert required in paths

    for name in FIXTURE_NAMES:
        path = docs / "fixtures" / f"{name}.json"
        assert path.exists(), name
        data = json.loads(path.read_text(encoding="utf-8"))
        model = FIXTURE_MODELS[name]
        if model is not None:
            model.model_validate(data)
        assert (frontend / f"{name}.json").exists()

    assert "openapi" in written
