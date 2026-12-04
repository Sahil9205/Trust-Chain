"""Stage 10: turn the raw model probability into a calibrated one with an interval.

Version 0 of the parameters has seen no outcomes, so its calibration is the identity and
its interval is the whole range [0, 1]: the honest statement of "no outcome evidence yet".
Fitting a calibration model from outcomes is added in Phase 4.
"""

from app.models.artifacts import CalibrationArtifact
from app.models.trace import CalibrationResult


def calibrate(p_raw: float | None, model: CalibrationArtifact) -> CalibrationResult:
    """The calibrated probability of repayment. None in, None out: a probability that
    could not be computed cannot be calibrated."""
    if p_raw is None:
        return CalibrationResult(p_cal=None, ci_lo=None, ci_hi=None, bin_n=0)
    # `method` has a single value today; Phase 4 adds the learned form here.
    return CalibrationResult(p_cal=p_raw, ci_lo=0.0, ci_hi=1.0, bin_n=0)
