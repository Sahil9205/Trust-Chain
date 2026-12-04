from typing import Any

import pytest
from pydantic import ValidationError

from app.models.policy import ConfidenceConfig, PolicyPack, Thresholds


def _thresholds(theta_reject: float, theta_approve: float) -> Thresholds:
    return Thresholds(
        theta_reject=theta_reject, theta_approve=theta_approve, c_min=0.6, ambiguity_margin=0.1
    )


def test_thresholds_must_be_ordered() -> None:
    assert _thresholds(0.5, 0.8).theta_approve == 0.8

    # Reversed or equal thresholds would leave no REFER band, or make REJECT and APPROVE overlap.
    with pytest.raises(ValidationError, match="theta_reject must be below theta_approve"):
        _thresholds(0.8, 0.5)
    with pytest.raises(ValidationError, match="theta_reject must be below theta_approve"):
        _thresholds(0.7, 0.7)
    with pytest.raises(ValidationError):
        _thresholds(0.5, 1.2)


def test_confidence_weights_must_cover_every_attribute_and_sum_to_one() -> None:
    weights = {
        "monthly_income": 0.35,
        "bureau_score": 0.30,
        "existing_emi": 0.20,
        "tenure_months": 0.15,
    }
    penalties = {"conflict_penalty": 0.05, "ambiguity_penalty": 0.10}

    assert ConfidenceConfig(weights=weights, **penalties).weights

    with pytest.raises(ValidationError, match="must sum to 1"):
        ConfidenceConfig(weights=weights | {"tenure_months": 0.25}, **penalties)
    without_tenure = {key: value for key, value in weights.items() if key != "tenure_months"}
    with pytest.raises(ValidationError, match="weights missing"):
        ConfidenceConfig(weights=without_tenure, **penalties)
    with pytest.raises(ValidationError, match="must not be negative"):
        ConfidenceConfig(
            weights=weights | {"monthly_income": 0.60, "tenure_months": -0.10}, **penalties
        )


def test_pack_rejects_a_misspelled_setting(policy_pack_data: dict[str, Any]) -> None:
    # Without this, a typo such as "treshold" would silently leave the default in force.
    policy_pack_data["thresholds"]["c_minimum"] = 0.7

    with pytest.raises(ValidationError, match="c_minimum"):
        PolicyPack.model_validate(policy_pack_data)


def test_pack_rejects_duplicate_rule_ids(policy_pack_data: dict[str, Any]) -> None:
    policy_pack_data["rules"].append(dict(policy_pack_data["rules"][0]))

    with pytest.raises(ValidationError, match="duplicate rule ids"):
        PolicyPack.model_validate(policy_pack_data)


def test_pack_needs_a_tolerance_for_every_attribute(policy_pack_data: dict[str, Any]) -> None:
    del policy_pack_data["tolerances"]["existing_emi"]

    with pytest.raises(ValidationError, match="tolerances missing"):
        PolicyPack.model_validate(policy_pack_data)


def test_pack_needs_a_source_for_every_attribute(policy_pack_data: dict[str, Any]) -> None:
    # Only the bureau states the score; without it the attribute could never be resolved.
    del policy_pack_data["sources"]["BUREAU_API"]

    with pytest.raises(ValidationError, match="no source states"):
        PolicyPack.model_validate(policy_pack_data)


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("tolerances", "monthly_income", {"kind": "relative", "value": 0}),
        ("tolerances", "monthly_income", {"kind": "percent", "value": 0.15}),
        ("sources", "SELF_DECLARED", {"attributes": ["monthly_income"], "prior_mean": 1.0}),
        ("recency", "rate_per_year", -0.25),
    ],
)
def test_pack_rejects_out_of_range_values(
    policy_pack_data: dict[str, Any], section: str, key: str, value: Any
) -> None:
    policy_pack_data[section][key] = value

    with pytest.raises(ValidationError):
        PolicyPack.model_validate(policy_pack_data)
