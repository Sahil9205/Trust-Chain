import math
from typing import Any

import pytest
from pydantic import ValidationError

from app.models.artifacts import CalibrationArtifact, RiskModelArtifact


def _risk_model(**overrides: Any) -> RiskModelArtifact:
    fields: dict[str, Any] = {
        "feature_names": ("total_emi_ratio", "bureau_score"),
        "coefficients": (-1.0, 1.0),
        "intercept": 2.0,
        "means": (0.30, 700.0),
        "scales": (0.10, 50.0),
        "n_samples": 800,
        "n_repaid": 680,
    }
    return RiskModelArtifact(**(fields | overrides))


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        # A coefficient with no feature would silently be ignored by the scorer.
        ({"coefficients": (-1.0,)}, "coefficients must have one value per feature"),
        ({"means": (0.30, 700.0, 36.0)}, "means must have one value per feature"),
        ({"scales": (0.10,)}, "scales must have one value per feature"),
        ({"feature_names": ("bureau_score", "bureau_score")}, "feature names must be unique"),
        # Scoring divides by the scale.
        ({"scales": (0.10, 0.0)}, "scales must be positive"),
        ({"scales": (0.10, -50.0)}, "scales must be positive"),
        ({"intercept": math.nan}, "model numbers must be finite"),
        ({"coefficients": (math.inf, 1.0)}, "model numbers must be finite"),
        ({"n_repaid": 801}, "n_repaid cannot exceed n_samples"),
    ],
)
def test_inconsistent_risk_model_is_rejected(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _risk_model(**overrides)


def test_risk_model_survives_a_json_round_trip() -> None:
    # The artifact is stored as JSON inside a Params snapshot and read back for replay.
    model = _risk_model(coefficients=(-0.1 - 0.2, 1 / 3))

    assert RiskModelArtifact.model_validate_json(model.model_dump_json()) == model


def test_calibration_method_other_than_identity_is_rejected() -> None:
    # Until Phase 4 adds the isotonic form, a snapshot naming it must not load as identity.
    with pytest.raises(ValidationError):
        CalibrationArtifact.model_validate({"method": "isotonic"})
