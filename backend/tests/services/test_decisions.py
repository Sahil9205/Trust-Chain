from pathlib import Path

import pytest

from app.engine.pipeline import compute_decision_hash, run_pipeline, trace_id_for
from app.models.application import Application
from app.models.claim import Claim
from app.models.params import Params
from app.models.trace import DecisionLabel
from app.services.decisions import (
    ApplicationNotFoundError,
    decide,
    find_engine_input,
    load_engine_inputs,
)
from app.sim.cohorts import COHORTS, CohortRecord, build_cohort, save_cohort

SIZE = 12


@pytest.fixture
def held_out(tmp_path: Path) -> tuple[Path, list[CohortRecord]]:
    """A small cohort H written to a temporary cohorts directory."""
    records = build_cohort(COHORTS["H"], size=SIZE)
    save_cohort(records, tmp_path / "H.jsonl")
    return tmp_path, records


def test_decide_returns_the_engine_result_as_a_trace(
    rohan: tuple[Application, tuple[Claim, ...]], params_v0: Params
) -> None:
    application, claims = rohan

    trace = decide(application, claims, params_v0)

    stages = run_pipeline(application, claims, params_v0)
    # The service adds identifiers and an explanation; it does not alter what was decided.
    assert trace.stages.decision == stages.decision
    assert trace.stages.decision.label is DecisionLabel.REFER_TO_HUMAN
    assert trace.decision_hash == compute_decision_hash(stages)
    assert trace.trace_id == trace_id_for(application.application_id, "v0")
    assert trace.params_version == "v0"
    # No language model in this phase: a validated template and no model calls.
    assert trace.stages.explanation.validated
    assert trace.stages.explanation.text.startswith("Decision: refer to a human underwriter.")
    assert trace.stages.llm_calls == ()


def test_engine_inputs_carry_no_ground_truth(held_out: tuple[Path, list[CohortRecord]]) -> None:
    cohorts_dir, records = held_out

    inputs = load_engine_inputs(cohorts_dir, "H")

    assert [item.application for item in inputs] == [record.application for record in records]
    assert [item.claims for item in inputs] == [record.claims for record in records]
    # The cohort file also holds the true values and the outcome. Neither may leave here.
    assert all(not hasattr(item, "truth") and not hasattr(item, "outcome") for item in inputs)
    assert all(len(item) == 2 for item in inputs)


def test_find_engine_input_by_application_id(held_out: tuple[Path, list[CohortRecord]]) -> None:
    cohorts_dir, records = held_out

    item = find_engine_input(cohorts_dir, "H-0007")

    assert item.application == records[6].application
    assert item.claims == records[6].claims


@pytest.mark.parametrize("application_id", ["H-9999", "X-0001", "0007", ""])
def test_unknown_application_id_is_reported(
    held_out: tuple[Path, list[CohortRecord]], application_id: str
) -> None:
    cohorts_dir, _ = held_out

    with pytest.raises(ApplicationNotFoundError, match="No application"):
        find_engine_input(cohorts_dir, application_id)


def test_unknown_cohort_name_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown cohort 'Q'"):
        load_engine_inputs(tmp_path, "Q")


def test_cohort_that_was_not_generated_says_how_to_create_it(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="seed"):
        load_engine_inputs(tmp_path, "L")
