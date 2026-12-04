import pytest

from app.engine.calibrate import calibrate
from app.models.artifacts import CalibrationArtifact


@pytest.mark.parametrize("p_raw", [0.0, 0.73, 1.0])
def test_identity_calibration_v0(p_raw: float) -> None:
    result = calibrate(p_raw, CalibrationArtifact())

    assert result.p_cal == p_raw
    # No outcome has been seen yet: the honest interval is the whole range, backed by
    # zero observations.
    assert (result.ci_lo, result.ci_hi, result.bin_n) == (0.0, 1.0, 0)


def test_a_probability_that_could_not_be_computed_stays_unknown() -> None:
    result = calibrate(None, CalibrationArtifact())

    assert (result.p_cal, result.ci_lo, result.ci_hi, result.bin_n) == (None, None, None, 0)
