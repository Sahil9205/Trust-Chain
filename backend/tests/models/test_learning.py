from typing import Any

import pytest
from pydantic import ValidationError

from app.models.claim import Attribute, SourceType
from app.models.learning import Attribution, AttributionClass, Outcome

CULPRIT: dict[str, Any] = {
    "culprit_attribute": Attribute.MONTHLY_INCOME,
    "culprit_claim_id": "clm_T-0001_salary_slip_monthly_income",
    "culprit_source_type": SourceType.SALARY_SLIP,
    "claim_ids": ("clm_T-0001_salary_slip_monthly_income",),
}


def _attribution(attribution_class: AttributionClass, **fields: Any) -> Attribution:
    return Attribution(
        trace_id="trc_0123456789abcdef",
        application_id="T-0001",
        params_version="v0",
        outcome=Outcome.DEFAULTED,
        p_used=0.91,
        p_oracle=0.62,
        attribution_class=attribution_class,
        deltas=(),
        **fields,
    )


def test_an_evidence_failure_names_its_culprit() -> None:
    attribution = _attribution(AttributionClass.UNRELIABLE_SOURCE_USED, **CULPRIT)

    assert attribution.culprit_source_type is SourceType.SALARY_SLIP
    assert _attribution(AttributionClass.IRREDUCIBLE_RISK).culprit_attribute is None


@pytest.mark.parametrize(
    "missing", ["culprit_attribute", "culprit_claim_id", "culprit_source_type", "claim_ids"]
)
def test_an_evidence_failure_without_a_complete_culprit_is_rejected(missing: str) -> None:
    # A record that blames the evidence without saying which claim cannot be acted on.
    fields = {name: value for name, value in CULPRIT.items() if name != missing}

    with pytest.raises(ValidationError, match="needs a culprit attribute and claim"):
        _attribution(AttributionClass.CONFLICT_MISRESOLVED, **fields)


@pytest.mark.parametrize("present", sorted(CULPRIT))
def test_an_irreducible_miss_that_names_a_culprit_is_rejected(present: str) -> None:
    # It would count a source as the cause of a miss that no evidence could have prevented.
    with pytest.raises(ValidationError, match="an irreducible miss has no culprit"):
        _attribution(AttributionClass.IRREDUCIBLE_RISK, **{present: CULPRIT[present]})
