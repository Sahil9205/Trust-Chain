"""Outcome ingest, learn, params and source reliability."""

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import SettingsDep, StoreDep
from app.models.events import EventType, ParamsUpdated
from app.services.experiment import reliability_history
from app.services.learning import ingest_outcomes, investigate_misses, run_learning
from app.sim.cohorts import load_cohort

router = APIRouter(prefix="/api", tags=["learning"])


class IngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cohort: Literal["L"] = "L"


class IngestResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcomes: int
    random_audits: int
    miss_investigations: int
    attributions: int


class LearnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    k: int | None = Field(default=None, ge=0)


class LearnResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    version: str
    parent_version: str | None
    diff: dict[str, Any] | None


@router.post("/outcomes/ingest", response_model=IngestResponse)
def ingest(body: IngestRequest, store: StoreDep, settings: SettingsDep) -> IngestResponse:
    records = load_cohort(settings.cohorts_dir / f"{body.cohort}.jsonl")
    # Decisions must exist under the active version (usually v0 for first ingest).
    from app.services.bootstrap import active_params

    version = active_params(store).version
    summary = ingest_outcomes(store, records, audit_seed=5_041, params_version=version)
    attributions = investigate_misses(store, records)
    return IngestResponse(
        outcomes=summary.outcomes,
        random_audits=summary.audits,
        miss_investigations=len(attributions),
        attributions=len(attributions),
    )


@router.post("/learn", response_model=LearnResponse)
def learn_endpoint(store: StoreDep, body: LearnRequest | None = None) -> LearnResponse:
    del body  # k is reserved for future ablation hooks; learn() uses all audits.
    run = run_learning(store)
    diff = run.result.diff.model_dump(mode="json") if run.result.diff is not None else None
    return LearnResponse(
        version=run.result.params.version,
        parent_version=run.result.params.parent_version,
        diff=diff,
    )


@router.get("/params")
def list_params(store: StoreDep) -> list[dict[str, Any]]:
    versions: list[dict[str, Any]] = []
    for event in store.iter_events(EventType.PARAMS_UPDATED):
        update = ParamsUpdated.model_validate(event.payload)
        versions.append(
            {
                "version": update.params.version,
                "parent_version": update.params.parent_version,
                "created_at": update.params.created_at.isoformat(),
                "seq": event.seq,
                "diff": update.diff.model_dump(mode="json") if update.diff else None,
            }
        )
    return versions


@router.get("/sources/reliability")
def sources_reliability(store: StoreDep) -> list[dict[str, Any]]:
    history = reliability_history(store)
    return [item.model_dump(mode="json") for item in history]
