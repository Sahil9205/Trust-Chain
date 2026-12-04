import numpy as np
import pytest
from sklearn.linear_model import LogisticRegression

from app.engine.risk import fit_risk_model, predict_repay, score_risk
from app.models.artifacts import RiskModelArtifact
from app.models.params import Params

FEATURES = ("total_emi_ratio", "bureau_score")

# The feature means of the hand-written model in conftest.
AT_MEANS = {
    "total_emi_ratio": 0.30,
    "bureau_score": 700.0,
    "tenure_months": 36.0,
    "loan_to_income": 4.0,
}


def _synthetic_rows(n: int = 400) -> tuple[list[dict[str, float]], list[bool]]:
    """Applicants whose chance of repaying falls with the EMI ratio and rises with the score."""
    rng = np.random.default_rng(20261203)
    ratio = rng.uniform(0.05, 0.70, n)
    score = rng.uniform(550, 850, n)
    p_repay = 1 / (1 + np.exp(-(1.5 - 6 * (ratio - 0.35) + 0.01 * (score - 700))))
    repaid = rng.random(n) < p_repay
    rows = [
        {"total_emi_ratio": float(r), "bureau_score": float(s)}
        for r, s in zip(ratio, score, strict=True)
    ]
    return rows, [bool(flag) for flag in repaid]


@pytest.mark.parametrize(
    ("changed", "p_repay"),
    [
        ({}, 0.880797),  # at the means the logit is the intercept: sigmoid(2.0)
        ({"total_emi_ratio": 0.40}, 0.731059),  # one scale up, coefficient -1: sigmoid(1.0)
        ({"bureau_score": 750.0}, 0.952574),  # one scale up, coefficient +1: sigmoid(3.0)
        ({"tenure_months": 66.0}, 0.900250),  # one scale up, coefficient 0.2: sigmoid(2.2)
    ],
)
def test_prediction_matches_the_formula(
    risk_model: RiskModelArtifact, changed: dict[str, float], p_repay: float
) -> None:
    assert predict_repay(risk_model, AT_MEANS | changed) == pytest.approx(p_repay, abs=1e-6)


def test_risk_model_direction(risk_model: RiskModelArtifact, trained_params: Params) -> None:
    # Checked on the hand-written model and on the one really fitted on cohort S: a model
    # that learned the opposite sign would approve the applicants most likely to default.
    for model in (risk_model, trained_params.risk_model):
        base = predict_repay(model, AT_MEANS)

        assert predict_repay(model, AT_MEANS | {"total_emi_ratio": 0.50}) < base
        assert predict_repay(model, AT_MEANS | {"bureau_score": 780.0}) > base


def test_risk_model_roundtrip() -> None:
    rows, repaid = _synthetic_rows()
    model = fit_risk_model(rows, repaid, FEATURES)

    # scikit-learn's own prediction on the same standardised data.
    matrix = np.array([[row[name] for name in FEATURES] for row in rows])
    standardised = (matrix - matrix.mean(axis=0)) / matrix.std(axis=0)
    reference = LogisticRegression(max_iter=1_000, random_state=0).fit(standardised, repaid)
    expected = reference.predict_proba(standardised)[:, 1]

    predicted = [predict_repay(model, row) for row in rows]
    assert predicted == pytest.approx(expected, abs=1e-9)

    # Stored as JSON in a Params snapshot and loaded again, it predicts exactly the same.
    restored = RiskModelArtifact.model_validate_json(model.model_dump_json())
    assert [predict_repay(restored, row) for row in rows] == predicted


def test_fit_records_what_it_was_fitted_on() -> None:
    rows, repaid = _synthetic_rows()

    model = fit_risk_model(rows, repaid, FEATURES)

    assert model.feature_names == FEATURES
    assert (model.n_samples, model.n_repaid) == (400, sum(repaid))
    assert model.means[1] == pytest.approx(sum(row["bureau_score"] for row in rows) / 400)
    # The data was generated with these signs.
    assert model.coefficients[0] < 0 < model.coefficients[1]


def test_fit_is_deterministic() -> None:
    rows, repaid = _synthetic_rows()

    assert fit_risk_model(rows, repaid, FEATURES) == fit_risk_model(rows, repaid, FEATURES)


def test_feature_that_never_varies_does_not_break_the_fit() -> None:
    rows, repaid = _synthetic_rows(100)
    constant = [row | {"bureau_score": 700.0} for row in rows]

    model = fit_risk_model(constant, repaid, FEATURES)

    # A zero standard deviation would make scoring divide by zero.
    assert model.scales[1] == 1.0
    assert 0 < predict_repay(model, constant[0]) < 1


@pytest.mark.parametrize(
    ("rows", "repaid", "message"),
    [
        ([{"total_emi_ratio": 0.3, "bureau_score": 700.0}] * 3, [True, False], "same length"),
        # With one class only there is nothing to tell apart.
        ([{"total_emi_ratio": 0.3, "bureau_score": 700.0}] * 2, [True, True], "both repaid and"),
        ([{"total_emi_ratio": 0.3}, {"total_emi_ratio": 0.5}], [True, False], "bureau_score"),
    ],
)
def test_fit_rejects_unusable_training_data(
    rows: list[dict[str, float]], repaid: list[bool], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        fit_risk_model(rows, repaid, FEATURES)


def test_missing_feature_gives_no_probability(risk_model: RiskModelArtifact) -> None:
    # No bureau score was resolved. Imputing one would produce a probability that looks
    # as solid as a real one.
    features = {name: value for name, value in AT_MEANS.items() if name != "bureau_score"}

    result = score_risk(risk_model, features)

    assert result.p_raw is None
    assert result.features == features


def test_score_reports_the_features_it_used(risk_model: RiskModelArtifact) -> None:
    result = score_risk(risk_model, AT_MEANS)

    assert result.features == AT_MEANS
    assert result.p_raw == pytest.approx(0.880797, abs=1e-6)


@pytest.mark.parametrize(("bureau_score", "p_repay"), [(1e7, 1.0), (-1e7, 0.0)])
def test_extreme_input_saturates_instead_of_overflowing(
    risk_model: RiskModelArtifact, bureau_score: float, p_repay: float
) -> None:
    # math.exp overflows above about 709; a logit of +-200,000 must still give a probability.
    assert predict_repay(risk_model, AT_MEANS | {"bureau_score": bureau_score}) == p_repay
