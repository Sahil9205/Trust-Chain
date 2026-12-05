import hashlib
from datetime import datetime
from typing import Any

import pytest
from pydantic import ValidationError

from app.models.claim import Attribute, Claim, SourceType, make_claim_id
from tests.conftest import AS_OF


def _claim(**overrides: Any) -> Claim:
    fields: dict[str, Any] = {
        "application_id": "S-0001",
        "attribute": Attribute.MONTHLY_INCOME,
        "value": 62_000,
        "unit": "INR/month",
        "source_id": "salary_slip",
        "source_type": SourceType.SALARY_SLIP,
        "observed_at": AS_OF,
        "raw_ref": "salary_slip:2026-10 net pay",
    }
    return Claim.create(**(fields | overrides))


def test_claim_id_is_deterministic() -> None:
    # D8: "clm_" + first 12 hex digits of sha256("application_id|source_id|attribute").
    expected = "clm_" + hashlib.sha256(b"S-0001|salary_slip|monthly_income").hexdigest()[:12]

    assert make_claim_id("S-0001", "salary_slip", Attribute.MONTHLY_INCOME) == expected
    assert _claim().id == expected
    # The value is not part of the id, so a replay that re-reads the source gets the same id.
    assert _claim(value=99_000).id == expected


def test_claim_id_differs_when_any_part_differs() -> None:
    ids = {
        make_claim_id("S-0001", "salary_slip", Attribute.MONTHLY_INCOME),
        make_claim_id("S-0002", "salary_slip", Attribute.MONTHLY_INCOME),
        make_claim_id("S-0001", "itr", Attribute.MONTHLY_INCOME),
        make_claim_id("S-0001", "salary_slip", Attribute.TENURE_MONTHS),
    }

    assert len(ids) == 4


def test_claim_rejects_an_id_that_does_not_match_its_content() -> None:
    data = _claim().model_dump()

    with pytest.raises(ValidationError, match="does not match"):
        Claim(**(data | {"id": "clm_000000000000"}))
    # The id of a claim about another application cannot be reused either.
    with pytest.raises(ValidationError, match="does not match"):
        Claim(**(data | {"application_id": "S-0002"}))


@pytest.mark.parametrize(
    "overrides",
    [
        {"value": -1},
        {"value": float("nan")},
        {"value": float("inf")},
        {"observed_at": datetime(2026, 11, 2, 10, 30)},  # no time zone
        {"attribute": "net_worth"},
        {"source_type": "FRIEND"},
        {"source_id": ""},
    ],
)
def test_claim_validation(overrides: dict[str, Any]) -> None:
    # ValueError covers both Pydantic's ValidationError and the unknown-attribute error
    # raised while deriving the id.
    with pytest.raises(ValueError):
        _claim(**overrides)


def test_employment_type_is_text_only() -> None:
    claim = Claim.create(
        application_id="S-0001",
        attribute=Attribute.EMPLOYMENT_TYPE,
        text_value="permanent",
        unit="",
        source_id="application_notes",
        source_type=SourceType.SELF_DECLARED,
        observed_at=AS_OF,
        raw_ref="notes:job",
    )
    assert claim.is_text
    assert claim.text_value == "permanent"
    with pytest.raises(TypeError, match="text"):
        _ = claim.numeric_value
    with pytest.raises(ValueError, match="text_value"):
        Claim.create(
            application_id="S-0001",
            attribute=Attribute.EMPLOYMENT_TYPE,
            value=1.0,
            unit="",
            source_id="application_notes",
            source_type=SourceType.SELF_DECLARED,
            observed_at=AS_OF,
            raw_ref="notes:job",
        )
