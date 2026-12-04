from typing import Any

import pytest
from pydantic import ValidationError

from app.models.trace import DecisionTrace


def _as_data(trace: DecisionTrace) -> dict[str, Any]:
    return trace.model_dump(mode="json")


def test_trace_survives_a_json_round_trip(rohan_trace: DecisionTrace) -> None:
    # Phase 3 stores the trace as JSON and replay reads it back: nothing may be lost or
    # change type on the way (tuples, enum keys of the coverage table, the timestamp).
    restored = DecisionTrace.model_validate_json(rohan_trace.model_dump_json())

    assert restored == rohan_trace


def test_trace_rejects_unknown_label(rohan_trace: DecisionTrace) -> None:
    data = _as_data(rohan_trace)
    data["stages"]["decision"]["label"] = "APPROVE_WITH_CONDITIONS"

    with pytest.raises(ValidationError, match="label"):
        DecisionTrace.model_validate(data)


@pytest.mark.parametrize(
    ("stage", "field", "value"),
    [
        ("risk", "p_raw", 1.2),
        ("calibration", "p_cal", -0.1),
        ("evidence_confidence", "score", 1.01),
    ],
)
def test_trace_rejects_a_probability_outside_zero_to_one(
    rohan_trace: DecisionTrace, stage: str, field: str, value: float
) -> None:
    data = _as_data(rohan_trace)
    data["stages"][stage][field] = value

    with pytest.raises(ValidationError, match=field):
        DecisionTrace.model_validate(data)


def test_trace_rejects_a_field_the_schema_does_not_define(rohan_trace: DecisionTrace) -> None:
    # A stored trace with an extra field was written by different code than the schema
    # describes. It must fail loudly, not be read with the field dropped.
    data = _as_data(rohan_trace)
    data["stages"]["decision"]["override"] = "APPROVE"

    with pytest.raises(ValidationError, match="override"):
        DecisionTrace.model_validate(data)


def test_a_decision_must_give_at_least_one_reason(rohan_trace: DecisionTrace) -> None:
    data = _as_data(rohan_trace)
    data["stages"]["decision"]["reasons"] = []

    with pytest.raises(ValidationError, match="reasons"):
        DecisionTrace.model_validate(data)


@pytest.mark.parametrize("trace_id", ["trc_123", "TRC_0123456789abcdef", "0123456789abcdef"])
def test_trace_id_format(rohan_trace: DecisionTrace, trace_id: str) -> None:
    data = _as_data(rohan_trace) | {"trace_id": trace_id}

    with pytest.raises(ValidationError, match="trace_id"):
        DecisionTrace.model_validate(data)
