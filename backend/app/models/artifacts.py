"""Model artifacts: the fitted numbers of the risk and calibration models, as plain data.

They are stored inside a `Params` snapshot as JSON (no pickle), so a parameter version is
self-contained and a past decision can be replayed on any machine. The code that fits and
evaluates them is in `app.engine.risk` and `app.engine.calibrate`.
"""

import math
from itertools import pairwise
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

    identity   Version 0 has seen no outcomes: the raw probability is used as it is, and
               every other field is empty.
    isotonic   Learned from outcomes. The point estimate is a non-decreasing curve given by
               its knots: linear between two knots, flat outside the first and the last.
               The interval comes from bins of the raw probability: bin i holds raw values
               in (bin_edges[i-1], bin_edges[i]], the first bin is open below and the last
               open above. For each bin the artifact stores how many outcomes it was fitted
               on, how many of them repaid, and the 95% interval that follows from those
               two counts.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    method: Literal["identity", "isotonic"] = "identity"
    knots_x: tuple[float, ...] = ()
    knots_y: tuple[float, ...] = ()
    bin_edges: tuple[float, ...] = ()
    bin_total: tuple[int, ...] = ()
    bin_repaid: tuple[int, ...] = ()
    bin_ci_lo: tuple[float, ...] = ()
    bin_ci_hi: tuple[float, ...] = ()
    # What it was fitted on, for the record.
    n_samples: int = Field(default=0, ge=0)
    n_repaid: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        sequences = (
            self.knots_x,
            self.knots_y,
            self.bin_edges,
            self.bin_total,
            self.bin_repaid,
            self.bin_ci_lo,
            self.bin_ci_hi,
        )
        if self.method == "identity":
            if any(sequences) or self.n_samples or self.n_repaid:
                raise ValueError("identity calibration carries no fitted numbers")
            return self

        if not self.knots_x or len(self.knots_x) != len(self.knots_y):
            raise ValueError("isotonic calibration needs as many knot values as knot positions")
        if any(later <= earlier for earlier, later in pairwise(self.knots_x)):
            raise ValueError("knot positions must be strictly increasing")
        if any(later < earlier for earlier, later in pairwise(self.knots_y)):
            raise ValueError("knot values must not decrease")
        if any(later <= earlier for earlier, later in pairwise(self.bin_edges)):
            raise ValueError("bin edges must be strictly increasing")
        probabilities = (*self.knots_x, *self.knots_y, *self.bin_edges)
        if not all(0 <= value <= 1 for value in (*probabilities, *self.bin_ci_lo, *self.bin_ci_hi)):
            raise ValueError("knots, bin edges and intervals must lie between 0 and 1")

        bins = len(self.bin_edges) + 1
        for name in ("bin_total", "bin_repaid", "bin_ci_lo", "bin_ci_hi"):
            if len(getattr(self, name)) != bins:
                raise ValueError(f"{name} must have one value per bin ({bins})")
        for total, repaid, low, high in zip(
            self.bin_total, self.bin_repaid, self.bin_ci_lo, self.bin_ci_hi, strict=True
        ):
            if total < 1 or not 0 <= repaid <= total:
                raise ValueError("every bin needs at least one outcome and 0 <= repaid <= total")
            if low > high:
                raise ValueError("a bin's interval must have its lower end below its upper end")
        if sum(self.bin_total) != self.n_samples or sum(self.bin_repaid) != self.n_repaid:
            raise ValueError("the bin counts must add up to n_samples and n_repaid")
        return self
