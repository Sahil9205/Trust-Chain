"""Stage 9: the raw probability of repayment.

A logistic regression on four standardised features. It is fitted once on verified data
(true attributes and outcomes) and then applied to the resolved, possibly wrong, values of
live applications. That gap between training and serving is deliberate: it is what
calibration and source reliability later have to make up for.

Fitting uses scikit-learn. Scoring uses only the stored numbers, so a decision can be
recomputed from a `Params` snapshot without scikit-learn's model object.
"""

import math
from collections.abc import Mapping, Sequence

import numpy as np

from app.models.artifacts import RiskModelArtifact
from app.models.trace import RiskResult

# lbfgs is deterministic; the seed is fixed anyway so that stays true if the solver changes.
RANDOM_STATE = 0
MAX_ITERATIONS = 1_000


def fit_risk_model(
    feature_rows: Sequence[Mapping[str, float]],
    repaid: Sequence[bool],
    feature_names: Sequence[str],
) -> RiskModelArtifact:
    """Fit P(repay) on rows of features and their outcomes (True = repaid)."""
    # Imported here, not at the top: only fitting needs scikit-learn, and importing it
    # takes seconds that every decision, replay and verification would otherwise pay.
    from sklearn.linear_model import LogisticRegression

    if len(feature_rows) != len(repaid):
        raise ValueError("feature_rows and repaid must have the same length")
    if len(set(repaid)) < 2:
        raise ValueError("fitting needs both repaid and defaulted examples")
    try:
        matrix = np.array(
            [[float(row[name]) for name in feature_names] for row in feature_rows], dtype=float
        )
    except KeyError as error:
        raise ValueError(f"a training row has no value for feature {error.args[0]!r}") from error

    means = matrix.mean(axis=0)
    scales = matrix.std(axis=0)
    # A feature that never varies carries no information; dividing by 1 keeps it harmless.
    scales[scales == 0] = 1.0
    target = np.array(repaid, dtype=int)

    model = LogisticRegression(max_iter=MAX_ITERATIONS, random_state=RANDOM_STATE)
    model.fit((matrix - means) / scales, target)

    return RiskModelArtifact(
        feature_names=tuple(feature_names),
        coefficients=tuple(float(value) for value in model.coef_[0]),
        intercept=float(model.intercept_[0]),
        means=tuple(float(value) for value in means),
        scales=tuple(float(value) for value in scales),
        n_samples=len(target),
        n_repaid=int(target.sum()),
    )


def predict_repay(model: RiskModelArtifact, features: Mapping[str, float]) -> float:
    """P(repay) for one applicant. Raises `KeyError` if a feature the model needs is absent."""
    logit = model.intercept
    for name, coefficient, mean, scale in zip(
        model.feature_names, model.coefficients, model.means, model.scales, strict=True
    ):
        logit += coefficient * (features[name] - mean) / scale
    return _sigmoid(logit)


def score_risk(model: RiskModelArtifact, features: Mapping[str, float]) -> RiskResult:
    """The risk stage of a decision.

    When a feature could not be computed, `p_raw` is None. No value is imputed: a
    probability built on an invented input would look as solid as a real one.
    """
    computable = all(name in features for name in model.feature_names)
    return RiskResult(
        features=dict(features),
        p_raw=predict_repay(model, features) if computable else None,
    )


def _sigmoid(value: float) -> float:
    """Logistic function that cannot overflow for large positive or negative inputs."""
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-value))
    exponential = math.exp(value)
    return exponential / (1.0 + exponential)
