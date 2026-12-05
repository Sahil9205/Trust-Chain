"""HTTP-facing application intake: manual submit or a one-off generated applicant."""

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.audit.store import EventStore
from app.config import Settings
from app.models.application import Application
from app.models.claim import Claim
from app.services.bootstrap import ensure_v0
from app.services.decisions import EngineInput, submit_application
from app.sim.cohorts import CohortSpec, build_cohort


class ApplicationCreated(BaseModel):
    model_config = ConfigDict(frozen=True)

    application_id: str
    claims_count: int = Field(ge=0)


def create_manual_application(
    store: EventStore,
    application: Application,
    claims: list[Claim],
    settings: Settings,
    now: datetime | None = None,
) -> ApplicationCreated:
    """Ensure v0 exists, record the application, return its id and claim count."""
    ensure_v0(store, settings, now=now)
    submit_application(store, application, claims, now=now)
    return ApplicationCreated(application_id=application.application_id, claims_count=len(claims))


def create_generated_application(
    store: EventStore,
    seed: int,
    settings: Settings,
    now: datetime | None = None,
) -> ApplicationCreated:
    """Build one synthetic applicant from `seed` and store it under a unique id."""
    ensure_v0(store, settings, now=now)
    moment = now or datetime.now(UTC)
    spec = CohortSpec(
        name="API",
        size=1,
        seed=seed,
        purpose="api-generated",
        first_as_of=moment,
    )
    record = build_cohort(spec, size=1)[0]
    # Seed alone can collide across calls; fold seed into the id.
    application_id = f"API-{seed}-{record.application.application_id}"
    application = record.application.model_copy(update={"application_id": application_id})
    rebuilt: list[Claim] = []
    for claim in record.claims:
        if claim.is_text:
            rebuilt.append(
                Claim.create(
                    application_id=application_id,
                    attribute=claim.attribute,
                    text_value=claim.text_value,
                    unit=claim.unit,
                    source_id=claim.source_id,
                    source_type=claim.source_type,
                    observed_at=claim.observed_at,
                    raw_ref=claim.raw_ref,
                )
            )
        else:
            rebuilt.append(
                Claim.create(
                    application_id=application_id,
                    attribute=claim.attribute,
                    value=claim.numeric_value,
                    unit=claim.unit,
                    source_id=claim.source_id,
                    source_type=claim.source_type,
                    observed_at=claim.observed_at,
                    raw_ref=claim.raw_ref,
                )
            )
    submit_application(store, application, rebuilt, now=moment)
    return ApplicationCreated(application_id=application_id, claims_count=len(rebuilt))


def engine_input_from_generated(seed: int, as_of: datetime | None = None) -> EngineInput:
    """One generated applicant without storing (for tests)."""
    moment = as_of or datetime.now(UTC)
    spec = CohortSpec(name="API", size=1, seed=seed, purpose="api-generated", first_as_of=moment)
    record = build_cohort(spec, size=1)[0]
    return EngineInput(record.application, record.claims)
