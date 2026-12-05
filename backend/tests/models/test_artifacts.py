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


def _isotonic(**overrides: Any) -> CalibrationArtifact:
    """A small curve fitted on 10 outcomes: two bins of 4 and 6, 2 and 5 of them repaid."""
    fields: dict[str, Any] = {
        "method": "isotonic",
        "knots_x": (0.2, 0.6, 0.9),
        "knots_y": (0.3, 0.5, 0.9),
        "bin_edges": (0.5,),
        "bin_total": (4, 6),
        "bin_repaid": (2, 5),
        "bin_ci_lo": (0.15, 0.42),
        "bin_ci_hi": (0.85, 0.96),
        "n_samples": 10,
        "n_repaid": 7,
    }
    return CalibrationArtifact(**(fields | overrides))


def test_isotonic_calibration_survives_a_json_round_trip() -> None:
    model = _isotonic(knots_y=(0.1 + 0.2, 0.5, 2 / 3))

    assert CalibrationArtifact.model_validate_json(model.model_dump_json()) == model


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        # A snapshot that names the method but carries no curve must not load.
        ({"knots_x": (), "knots_y": ()}, "as many knot values as knot positions"),
        ({"knots_y": (0.3, 0.5)}, "as many knot values as knot positions"),
        # Interpolation divides by the distance between two knots.
        ({"knots_x": (0.2, 0.2, 0.9)}, "knot positions must be strictly increasing"),
        # A curve that goes down would rank a safer applicant below a riskier one.
        ({"knots_y": (0.3, 0.29, 0.9)}, "knot values must not decrease"),
        ({"knots_y": (0.3, 0.5, 1.01)}, "must lie between 0 and 1"),
        ({"bin_ci_lo": (-0.01, 0.42)}, "must lie between 0 and 1"),
        ({"bin_edges": (0.5, 0.5)}, "bin edges must be strictly increasing"),
        ({"bin_total": (4, 6, 1)}, "bin_total must have one value per bin"),
        ({"bin_ci_hi": (0.85,)}, "bin_ci_hi must have one value per bin"),
        ({"bin_total": (0, 10)}, "every bin needs at least one outcome"),
        ({"bin_repaid": (5, 2)}, "0 <= repaid <= total"),
        ({"bin_ci_lo": (0.86, 0.42)}, "lower end below its upper end"),
        ({"n_samples": 11}, "must add up to n_samples and n_repaid"),
        ({"n_repaid": 6}, "must add up to n_samples and n_repaid"),
    ],
)
def test_inconsistent_isotonic_calibration_is_rejected(
    overrides: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        _isotonic(**overrides)


def test_identity_calibration_with_fitted_numbers_is_rejected() -> None:
    # A curve stored under "identity" would be ignored without anyone noticing.
    with pytest.raises(ValidationError, match="identity calibration carries no fitted numbers"):
        CalibrationArtifact(knots_x=(0.2, 0.9), knots_y=(0.3, 0.9))
    with pytest.raises(ValidationError, match="identity calibration carries no fitted numbers"):
        CalibrationArtifact(n_samples=300)
