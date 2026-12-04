"""Model artifacts: the fitted numbers of the risk and calibration models, as plain data.

They are stored inside a `Params` snapshot as JSON (no pickle), so a parameter version is
self-contained and a past decision can be replayed on any machine. The code that fits and
evaluates them is in `app.engine.risk` and `app.engine.calibrate`.
"""

import math
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RiskModelArtifact(BaseModel):
    """A logistic regression on standardised features. Its output is P(repay).

    P(repay) = sigmoid(intercept + sum(coefficient_i * (x_i - mean_i) / scale_i))
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["logistic_regression"] = "logistic_regression"
    # Order matters: coefficients, means and scales are in this order.
    feature_names: tuple[str, ...] = Field(min_length=1)
    coefficients: tuple[float, ...]
    intercept: float
    means: tuple[float, ...]
    scales: tuple[float, ...]
    # What it was fitted on, for the record.
    n_samples: int = Field(ge=1)
    n_repaid: int = Field(ge=0)

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        size = len(self.feature_names)
        if len(set(self.feature_names)) != size:
            raise ValueError("feature names must be unique")
        for name in ("coefficients", "means", "scales"):
            if len(getattr(self, name)) != size:
                raise ValueError(f"{name} must have one value per feature ({size})")
        numbers = (*self.coefficients, self.intercept, *self.means, *self.scales)
        if not all(math.isfinite(number) for number in numbers):
            raise ValueError("model numbers must be finite")
        if any(scale <= 0 for scale in self.scales):
            raise ValueError("scales must be positive")
        if self.n_repaid > self.n_samples:
            raise ValueError("n_repaid cannot exceed n_samples")
        return self


class CalibrationArtifact(BaseModel):
    """How a raw model probability becomes a calibrated one.

    Version 0 has seen no outcomes, so it is the identity. The learned (isotonic) form is
    added in Phase 4 together with the code that fits it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    method: Literal["identity"] = "identity"
