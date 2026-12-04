from collections.abc import Callable
from datetime import datetime
from typing import Any

import pytest
from pydantic import ValidationError

from app.models.application import Application


@pytest.mark.parametrize("tenor_months", [12, 60])
def test_application_accepts_the_tenor_limits(
    make_application: Callable[..., Application], tenor_months: int
) -> None:
    assert make_application(tenor_months=tenor_months).tenor_months == tenor_months


@pytest.mark.parametrize(
    "overrides",
    [
        {"requested_amount": 0},
        {"requested_amount": -50_000},
        {"requested_amount": float("inf")},
        {"tenor_months": 11},
        {"tenor_months": 61},
        {"annual_rate": -0.01},
        {"annual_rate": 14},  # a percentage where a fraction is expected
        {"as_of": datetime(2026, 11, 2, 10, 30)},  # no time zone
        {"application_id": ""},
        {"application_id": "S-0001|x"},  # "|" separates the parts hashed into ids
        {"application_id": "S 0001"},
    ],
)
def test_application_validation(
    make_application: Callable[..., Application], overrides: dict[str, Any]
) -> None:
    with pytest.raises(ValidationError):
        make_application(**overrides)


def test_application_has_no_place_for_ground_truth(
    make_application: Callable[..., Application],
) -> None:
    # The application is what the engine receives; a truth or outcome field must not fit in it.
    with pytest.raises(ValidationError):
        make_application(truth={"monthly_income": 50_000})
    with pytest.raises(ValidationError):
        make_application(outcome="DEFAULTED")
