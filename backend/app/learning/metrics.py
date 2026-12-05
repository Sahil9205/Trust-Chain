"""Evaluation metrics: how well predicted probabilities match what happened.

Every probability here is P(repay) and every outcome is True for "repaid", so a perfect
forecaster gives repaid loans 1 and defaulted loans 0.

    ECE        expected calibration error: in each bin, |mean prediction - share repaid|,
               averaged with the bins' sizes as weights. Lower is better; 0 is perfect.
    Brier      mean squared error of the probability. Lower is better.
    log loss   mean negative log-likelihood. Lower is better.
    AUC        probability that a repaid loan was scored above a defaulted one.

Nothing here draws random numbers. The bootstrap functions take the resampled row numbers
as an argument, so the caller owns the seed and the result is a pure function of its inputs.
"""

from collections.abc import Callable, Sequence
from typing import Self

import numpy as np
from numpy.typing import ArrayLike, NDArray
from pydantic import BaseModel, ConfigDict, Field

from app.models.learning import Outcome
from app.models.trace import DecisionLabel

DEFAULT_BINS = 10
# Probabilities are kept this far from 0 and 1 inside the logarithm, so one certain and
# wrong prediction gives a large loss instead of an infinite one.
LOG_LOSS_EPSILON = 1e-15
INTERVAL_LEVEL = 0.95

Metric = Callable[[NDArray[np.float64], NDArray[np.bool_]], float]


class _Result(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --- Calibration ---------------------------------------------------------------


class ReliabilityBin(_Result):
    """One point of a reliability diagram."""

    lower: float
    upper: float
    n: int = Field(ge=0)
    # None for a bin no prediction fell into.
    mean_predicted: float | None
    observed_rate: float | None


def reliability_bins(
    probabilities: ArrayLike, repaid: ArrayLike, bins: int = DEFAULT_BINS, adaptive: bool = False
) -> tuple[ReliabilityBin, ...]:
    """Predictions grouped into bins, with the mean prediction and the share repaid in each.

    Equal width (the default): `bins` intervals of width 1/bins; a prediction on an edge
    belongs to the bin above it, and 1.0 to the last. An interval nothing fell into is
    still returned, with n = 0. Adaptive: the predictions are sorted and cut into `bins`
    groups of equal count (fewer when there are fewer predictions than bins).
    """
    p, y = _validated(probabilities, repaid)
    if bins < 1:
        raise ValueError("bins must be at least 1")

    if adaptive:
        order = np.argsort(p, kind="stable")
        return tuple(
            _bin(float(p[group[0]]), float(p[group[-1]]), p[group], y[group])
            for group in np.array_split(order, bins)
            if len(group)
        )

    index = np.minimum((p * bins).astype(int), bins - 1)
    return tuple(
        _bin(number / bins, (number + 1) / bins, p[index == number], y[index == number])
        for number in range(bins)
    )


def expected_calibration_error(
    probabilities: ArrayLike, repaid: ArrayLike, bins: int = DEFAULT_BINS, adaptive: bool = False
) -> float:
    """ECE over equal-width bins, or over equal-count bins when `adaptive` is set."""
    groups = reliability_bins(probabilities, repaid, bins, adaptive)
    total = sum(group.n for group in groups)
    return float(
        sum(
            group.n / total * abs(group.mean_predicted - group.observed_rate)
            for group in groups
            if group.mean_predicted is not None and group.observed_rate is not None
        )
    )


def adaptive_calibration_error(probabilities: ArrayLike, repaid: ArrayLike) -> float:
    """ECE over ten equal-count bins."""
    return expected_calibration_error(probabilities, repaid, adaptive=True)


# --- Accuracy of the probability -------------------------------------------------


def brier_score(probabilities: ArrayLike, repaid: ArrayLike) -> float:
    p, y = _validated(probabilities, repaid)
    return float(np.mean((p - y) ** 2))


def log_loss(probabilities: ArrayLike, repaid: ArrayLike) -> float:
    p, y = _validated(probabilities, repaid)
    p = np.clip(p, LOG_LOSS_EPSILON, 1 - LOG_LOSS_EPSILON)
    return float(-np.mean(np.where(y, np.log(p), np.log(1 - p))))


def auc(probabilities: ArrayLike, repaid: ArrayLike) -> float | None:
    """Area under the ROC curve; a tie between a repaid and a defaulted loan counts half.
    None when every loan had the same outcome: there is then nothing to rank."""
    p, y = _validated(probabilities, repaid)
    positives = int(y.sum())
    negatives = len(y) - positives
    if positives == 0 or negatives == 0:
        return None
    # Rank the scores from 1, giving equal scores the average of the ranks they occupy.
    _, inverse, counts = np.unique(p, return_inverse=True, return_counts=True)
    last_rank = np.cumsum(counts)
    ranks = (last_rank - (counts - 1) / 2)[inverse]
    rank_sum = float(ranks[y].sum())
    return (rank_sum - positives * (positives + 1) / 2) / (positives * negatives)


# --- Decision rates ----------------------------------------------------------------


class Rate(_Result):
    """A share together with the two counts it was computed from."""

    numerator: int = Field(ge=0)
    denominator: int = Field(ge=0)
    # None when the denominator is zero: there is no rate, which is not the same as 0.
    value: float | None

    @classmethod
    def of(cls, numerator: int, denominator: int) -> Self:
        value = numerator / denominator if denominator else None
        return cls(numerator=numerator, denominator=denominator, value=value)


class DecisionRates(_Result):
    n: int
    approval: Rate
    referral: Rate
    rejection: Rate
    # Defaults among the approved, over the approved.
    bad_approval: Rate
    # Repaid among the rejected, over the rejected.
    good_rejection: Rate


def decision_rates(labels: Sequence[DecisionLabel], outcomes: Sequence[Outcome]) -> DecisionRates:
    if len(labels) != len(outcomes):
        raise ValueError("labels and outcomes must have the same length")
    pairs = list(zip(labels, outcomes, strict=True))

    def count(label: DecisionLabel, outcome: Outcome | None = None) -> int:
        return sum(
            1 for item in pairs if item[0] is label and (outcome is None or item[1] is outcome)
        )

    approved = count(DecisionLabel.APPROVE)
    rejected = count(DecisionLabel.REJECT)
    return DecisionRates(
        n=len(pairs),
        approval=Rate.of(approved, len(pairs)),
        referral=Rate.of(count(DecisionLabel.REFER_TO_HUMAN), len(pairs)),
        rejection=Rate.of(rejected, len(pairs)),
        bad_approval=Rate.of(count(DecisionLabel.APPROVE, Outcome.DEFAULTED), approved),
        good_rejection=Rate.of(count(DecisionLabel.REJECT, Outcome.REPAID), rejected),
    )


# --- Bootstrap -----------------------------------------------------------------------


class BootstrapEstimate(_Result):
    """A value computed on the data, and how much it moves when the data is resampled."""

    # The value on the data as it is.
    point: float
    # Mean and equal-tailed 95% interval of the value over the resamples.
    mean: float
    ci_lo: float
    ci_hi: float
    resamples: int = Field(ge=1)
    # True when the whole interval lies on one side of zero. For a difference, that is
    # the usual reading of "the change is distinguishable from no change".
    excludes_zero: bool


def bootstrap_metric(
    metric: Metric, probabilities: ArrayLike, repaid: ArrayLike, resample_rows: ArrayLike
) -> BootstrapEstimate:
    """`metric` on the data and on each resample of it.

    `resample_rows` has one row per resample; each row holds the row numbers of the data
    that make up that resample (drawn with replacement by the caller).
    """
    p, y = _validated(probabilities, repaid)
    rows = _validated_rows(resample_rows, len(p))
    values = np.array([metric(p[row], y[row]) for row in rows])
    return _estimate(metric(p, y), values)


def paired_bootstrap_difference(
    metric: Metric,
    baseline: ArrayLike,
    candidate: ArrayLike,
    repaid: ArrayLike,
    resample_rows: ArrayLike,
) -> BootstrapEstimate:
    """`metric(candidate) - metric(baseline)` on the data and on each resample.

    Paired: both sets of predictions are for the same applicants and each resample takes
    the same applicants from both, so the difference is not blurred by which applicants
    happened to be drawn. For a metric where lower is better, a negative difference
    means the candidate is better.
    """
    base, y = _validated(baseline, repaid)
    new, _ = _validated(candidate, repaid)
    rows = _validated_rows(resample_rows, len(y))
    values = np.array([metric(new[row], y[row]) - metric(base[row], y[row]) for row in rows])
    return _estimate(metric(new, y) - metric(base, y), values)


# --- Internals -------------------------------------------------------------------------


def _validated(
    probabilities: ArrayLike, repaid: ArrayLike
) -> tuple[NDArray[np.float64], NDArray[np.bool_]]:
    p = np.asarray(probabilities, dtype=float)
    y = np.asarray(repaid, dtype=bool)
    if p.ndim != 1 or p.shape != y.shape:
        raise ValueError("probabilities and outcomes must be two lists of the same length")
    if len(p) == 0:
        raise ValueError("a metric needs at least one prediction")
    if not np.all((p >= 0) & (p <= 1)):
        raise ValueError("probabilities must lie between 0 and 1")
    return p, y


def _validated_rows(resample_rows: ArrayLike, size: int) -> NDArray[np.int64]:
    rows = np.asarray(resample_rows, dtype=np.int64)
    if rows.ndim != 2 or rows.shape[0] == 0 or rows.shape[1] != size:
        raise ValueError(f"resample_rows must be a table with {size} row numbers per resample")
    if rows.min() < 0 or rows.max() >= size:
        raise ValueError("resample_rows refers to a row that does not exist")
    return rows


def _bin(
    lower: float, upper: float, p: NDArray[np.float64], y: NDArray[np.bool_]
) -> ReliabilityBin:
    return ReliabilityBin(
        lower=lower,
        upper=upper,
        n=len(p),
        mean_predicted=float(p.mean()) if len(p) else None,
        observed_rate=float(y.mean()) if len(p) else None,
    )


def _estimate(point: float, values: NDArray[np.float64]) -> BootstrapEstimate:
    tail = (1 - INTERVAL_LEVEL) / 2
    low, high = np.quantile(values, [tail, 1 - tail])
    return BootstrapEstimate(
        point=float(point),
        mean=float(values.mean()),
        ci_lo=float(low),
        ci_hi=float(high),
        resamples=len(values),
        excludes_zero=bool(low > 0 or high < 0),
    )
