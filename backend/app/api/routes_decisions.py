"""Decision run, list, get, replay, counterfactuals and cohort runs."""

from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict

from app.api.deps import LLMDep, SettingsDep, StoreDep
from app.engine.counterfactual import CounterfactualResult
from app.models.trace import DecisionLabel, DecisionTrace, ReplayResult
from app.services.bootstrap import ensure_v0
from app.services.decisions import (
    CohortRunResult,
    DecisionDetail,
    DecisionListPage,
    counterfactuals_for_trace,
    get_decision_detail,
    list_decisions_page,
    replay,
    run_cohort_decisions,
    run_decision,
)

router = APIRouter(prefix="/api", tags=["decisions"])


class RunCohortRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cohort: Literal["S", "L", "H"]
    params_version: str | None = None


class CounterfactualsResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    original: dict[str, object]
    scenarios: list[dict[str, object]]
    flipped: bool
    best_delta: dict[str, object] | None = None


@router.get("/decisions", response_model=DecisionListPage)
def list_all(
    store: StoreDep,
    label: DecisionLabel | None = None,
    conflict: bool | None = None,
    low_confidence: bool | None = None,
    cohort: str | None = None,
    params_version: str | None = None,
    q: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> DecisionListPage:
    return list_decisions_page(
        store,
        limit=limit,
        offset=offset,
        label=label,
        conflict=conflict,
        low_confidence=low_confidence,
        cohort=cohort,
        params_version=params_version,
        q=q,
    )


@router.post("/decisions/run-cohort", response_model=CohortRunResult)
def run_cohort(
    body: RunCohortRequest, store: StoreDep, settings: SettingsDep, llm: LLMDep
) -> CohortRunResult:
    return run_cohort_decisions(
        store, settings, body.cohort, params_version=body.params_version, llm=llm
    )


@router.post("/decisions/{application_id}/run", response_model=DecisionTrace)
def run_one(
    application_id: str,
    store: StoreDep,
    settings: SettingsDep,
    llm: LLMDep,
    params_version: str | None = Query(default=None),
) -> DecisionTrace:
    ensure_v0(store, settings)
    return run_decision(store, application_id, params_version=params_version, llm=llm)


@router.get("/decisions/{trace_id}", response_model=DecisionDetail)
def get_one(trace_id: str, store: StoreDep) -> DecisionDetail:
    return get_decision_detail(store, trace_id)


@router.post("/decisions/{trace_id}/replay", response_model=ReplayResult)
def replay_one(trace_id: str, store: StoreDep, llm: LLMDep) -> ReplayResult:
    return replay(store, trace_id, llm=llm)


@router.get("/decisions/{trace_id}/counterfactuals", response_model=CounterfactualsResponse)
def get_counterfactuals(trace_id: str, store: StoreDep) -> CounterfactualsResponse:
    result = counterfactuals_for_trace(store, trace_id)
    return _to_response(result)


def _to_response(result: CounterfactualResult) -> CounterfactualsResponse:
    def dump(scenario: object) -> dict[str, object]:
        data = scenario.model_dump(mode="json")  # type: ignore[attr-defined]
        return {
            "lever": data["lever"],
            "kind": data["kind"],
            "from": data["value_from"],
            "to": data["value_to"],
            "new_decision": data["new_decision"],
            "new_p_cal": data["new_p_cal"],
            "delta_p": data["delta_p"],
            "hypothetical": data["hypothetical"],
        }

    return CounterfactualsResponse(
        original={"label": result.original_label.value, "p_cal": result.original_p_cal},
        scenarios=[dump(scenario) for scenario in result.scenarios],
        flipped=result.flipped,
        best_delta=dump(result.best_delta) if result.best_delta is not None else None,
    )
