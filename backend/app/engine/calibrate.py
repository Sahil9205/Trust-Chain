"""Stage 10: turn the raw model probability into a calibrated one with an interval.

Version 0 of the parameters has seen no outcomes, so its calibration is the identity and
its interval is the whole range [0, 1]: the honest statement of "no outcome evidence yet".

A learned version carries an isotonic calibration, fitted by `fit_calibration` on the
outcomes of applications that were decided:

- point estimate: isotonic regression of the outcome (1 = repaid) on the raw probability,
  clipped to [0.01, 0.99] so that no outcome is ever called certain;
- interval: the raw probabilities are cut into ten bins of equal count. In a bin where k
  of n applicants repaid, the interval is the 2.5% and 97.5% quantiles of
  Beta(k + 1, n - k + 1), and `bin_n` is n.

Fitting uses scikit-learn. Calibrating uses only the numbers stored in the artifact, so a
decision can be recomputed from a `Params` snapshot alone.
"""

from bisect import bisect_left, bisect_right
from collections.abc import Sequence

import numpy as np

from app.models.artifacts import CalibrationArtifact
from app.models.evidence import beta_interval
from app.models.trace import CalibrationResult

# With fewer outcomes than this, or with outcomes of one kind only, no curve is fitted and
# the calibration stays the identity.
MIN_OUTCOMES = 50
CLIP_LOW = 0.01
CLIP_HIGH = 0.99
INTERVAL_BINS = 10
INTERVAL_LEVEL = 0.95


def fit_calibration(p_raw: Sequence[float], repaid: Sequence[bool]) -> CalibrationArtifact:
    """Fit a calibration on raw probabilities and what happened (True = repaid).

    Returns the identity when there is too little to learn from: fewer than
    `MIN_OUTCOMES` outcomes, or only repayments, or only defaults.
    """
    if len(p_raw) != len(repaid):
        raise ValueError("p_raw and repaid must have the same length")
    if not all(0 <= value <= 1 for value in p_raw):
        raise ValueError("raw probabilities must lie between 0 and 1")
    if len(p_raw) < MIN_OUTCOMES or len(set(repaid)) < 2:
        return CalibrationArtifact()

    # Imported here, not at the top: only fitting needs scikit-learn (see `engine.risk`).
    from sklearn.isotonic import IsotonicRegression

    x = np.asarray(p_raw, dtype=float)
    y = np.asarray(repaid, dtype=float)
    curve = IsotonicRegression(
        y_min=CLIP_LOW, y_max=CLIP_HIGH, increasing=True, out_of_bounds="clip"
    ).fit(x, y)

    # Bin edges: the largest raw probability of each equal-count group but the last. Equal
    # values can make two groups end at the same number, so duplicates are dropped; an
    # edge at the maximum is dropped too, because nothing would lie above it.
    ordered = np.sort(x)
    groups = np.array_split(ordered, INTERVAL_BINS)
    edges = sorted({float(group[-1]) for group in groups[:-1]} - {float(ordered[-1])})
    # Counted with the same rule `calibrate` uses to look a value up, so the counts stored
    # for a bin are exactly the outcomes of the applicants that fall into it.
    bins = np.searchsorted(edges, x, side="left")
    totals = np.bincount(bins, minlength=len(edges) + 1)
    repaid_counts = np.bincount(bins, weights=y, minlength=len(edges) + 1).round().astype(int)
    intervals = [
        beta_interval(float(k + 1), float(n - k + 1), INTERVAL_LEVEL)
        for k, n in zip(repaid_counts, totals, strict=True)
    ]

    return CalibrationArtifact(
        method="isotonic",
        knots_x=tuple(float(value) for value in curve.X_thresholds_),
        knots_y=tuple(float(value) for value in curve.y_thresholds_),
        bin_edges=tuple(edges),
        bin_total=tuple(int(value) for value in totals),
        bin_repaid=tuple(int(value) for value in repaid_counts),
        bin_ci_lo=tuple(low for low, _ in intervals),
        bin_ci_hi=tuple(high for _, high in intervals),
        n_samples=len(x),
        n_repaid=int(y.sum()),
    )


def calibrate(p_raw: float | None, model: CalibrationArtifact) -> CalibrationResult:
    """The calibrated probability of repayment. None in, None out: a probability that
    could not be computed cannot be calibrated."""
    if p_raw is None:
        return CalibrationResult(p_cal=None, ci_lo=None, ci_hi=None, bin_n=0)
    if model.method == "identity":
        return CalibrationResult(p_cal=p_raw, ci_lo=0.0, ci_hi=1.0, bin_n=0)

    p_cal = _interpolate(model.knots_x, model.knots_y, p_raw)
    index = bisect_left(model.bin_edges, p_raw)
    # The curve and the bins are two estimates from the same outcomes and can disagree at
    # the edge of a bin. The interval is widened to contain the point estimate, so the two
    # numbers shown together never contradict each other.
    return CalibrationResult(
        p_cal=p_cal,
        ci_lo=min(model.bin_ci_lo[index], p_cal),
        ci_hi=max(model.bin_ci_hi[index], p_cal),
        bin_n=model.bin_total[index],
    )


def _interpolate(xs: Sequence[float], ys: Sequence[float], x: float) -> float:
    """The curve through the knots at `x`: linear between knots, flat outside them."""
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    right = bisect_right(xs, x)
    x0, x1 = xs[right - 1], xs[right]
    y0, y1 = ys[right - 1], ys[right]
    return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
