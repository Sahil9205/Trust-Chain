"""Making a decision, end to end: run the engine, add the explanation, assemble the trace.

Storing the trace in the audit log is added in Phase 3.

This module is also where cohort files are opened for deciding. It hands the engine the
application and the claims only; the ground truth and the outcome in the same file are
dropped here and go no further.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

from app.engine.pipeline import assemble_trace, run_pipeline
from app.llm.explain import template_explanation
from app.models.application import Application
from app.models.claim import Claim
from app.models.params import Params
from app.models.trace import DecisionTrace
from app.sim.cohorts import COHORTS, load_cohort


class EngineInput(NamedTuple):
    """Everything the engine may see about an applicant."""

    application: Application
    claims: tuple[Claim, ...]


class ApplicationNotFoundError(LookupError):
    """No generated cohort contains the application id."""


def decide(application: Application, claims: Sequence[Claim], params: Params) -> DecisionTrace:
    """Decide one application under `params` and return its trace."""
    stages = run_pipeline(application, claims, params)
    return assemble_trace(application, params, stages, template_explanation(stages))


def load_engine_inputs(cohorts_dir: Path, cohort: str) -> list[EngineInput]:
    """The applications and claims of a cohort, in file order, without truth or outcome."""
    if cohort not in COHORTS:
        raise ValueError(f"unknown cohort {cohort!r}; expected one of {sorted(COHORTS)}")
    records = load_cohort(cohorts_dir / f"{cohort}.jsonl")
    return [EngineInput(record.application, record.claims) for record in records]


def find_engine_input(cohorts_dir: Path, application_id: str) -> EngineInput:
    """The application with this id. Ids start with their cohort's name ("H-0001")."""
    cohort = application_id.split("-", 1)[0]
    if cohort in COHORTS:
        for item in load_engine_inputs(cohorts_dir, cohort):
            if item.application.application_id == application_id:
                return item
    raise ApplicationNotFoundError(
        f"No application {application_id!r} in the generated cohorts {sorted(COHORTS)}."
    )
