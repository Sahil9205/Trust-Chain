"""Application intake and cohort simulation."""

from typing import Literal

from fastapi import APIRouter, status
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.deps import SettingsDep, StoreDep
from app.domain.base import load_policy_pack
from app.domain.loan import LoanDomainPack
from app.models.application import Application
from app.models.claim import Claim
from app.services.applications import (
    ApplicationCreated,
    create_generated_application,
    create_manual_application,
)
from app.sim.cohorts import COHORTS, CohortSummary, build_cohort, save_cohort, summarize

router = APIRouter(prefix="/api", tags=["applications"])


class ManualApplicationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    application: Application
    claims: list[Claim] = Field(min_length=1)


class GenerateApplicationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generate: Literal[True] = True
    seed: int = Field(ge=0)


class CreateApplicationBody(BaseModel):
    """Either a manual application with claims, or `generate` + `seed`."""

    model_config = ConfigDict(extra="forbid")

    application: Application | None = None
    claims: list[Claim] | None = None
    generate: bool | None = None
    seed: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _one_form(self) -> "CreateApplicationBody":
        if self.generate:
            if self.seed is None:
                raise ValueError("seed is required when generate is true")
            if self.application is not None or self.claims is not None:
                raise ValueError("do not send application/claims when generate is true")
            return self
        if self.application is None or self.claims is None:
            raise ValueError("application and claims are required unless generate is true")
        if not self.claims:
            raise ValueError("claims must not be empty")
        return self


class SimulateCohortRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Literal["S", "L", "H"]
    n: int = Field(ge=1, le=800)
    seed: int = Field(ge=0)


@router.post(
    "/applications",
    response_model=ApplicationCreated,
    status_code=status.HTTP_201_CREATED,
)
def create_application(
    body: CreateApplicationBody, store: StoreDep, settings: SettingsDep
) -> ApplicationCreated:
    if body.generate:
        assert body.seed is not None
        return create_generated_application(store, body.seed, settings)
    assert body.application is not None and body.claims is not None
    return create_manual_application(store, body.application, body.claims, settings)


@router.post("/simulate/cohort", response_model=CohortSummary)
def simulate_cohort(body: SimulateCohortRequest, settings: SettingsDep) -> CohortSummary:
    base = COHORTS[body.name]
    spec = base.model_copy(update={"seed": body.seed, "size": body.n})
    records = build_cohort(spec, size=body.n)
    path = settings.cohorts_dir / f"{body.name}.jsonl"
    save_cohort(records, path)
    domain = LoanDomainPack(load_policy_pack(settings.policy_pack_path))
    return summarize(records, domain)
