from typing import Any

import pytest
from pydantic import ValidationError

from app.domain.base import initial_reliabilities
from app.models.artifacts import CalibrationArtifact, RiskModelArtifact
from app.models.claim import Attribute, SourceType
from app.models.params import Params
from app.models.policy import PolicyPack
from tests.conftest import AS_OF

RISK_MODEL = RiskModelArtifact(
    feature_names=("bureau_score",),
    coefficients=(1.0,),
    intercept=2.0,
    means=(700.0,),
    scales=(50.0,),
    n_samples=10,
    n_repaid=8,
)


def _params(policy_pack: PolicyPack, **overrides: Any) -> Params:
    fields: dict[str, Any] = {
        "version": "v0",
        "created_at": AS_OF,
        "reliabilities": tuple(initial_reliabilities(policy_pack)),
        "thresholds": policy_pack.thresholds,
        "policy_pack": policy_pack,
        "risk_model": RISK_MODEL,
        "calibration": CalibrationArtifact(),
    }
    return Params(**(fields | overrides))


def test_reliability_lookup(policy_pack: PolicyPack) -> None:
    params = _params(policy_pack)

    slip = params.reliability_for(SourceType.SALARY_SLIP, Attribute.MONTHLY_INCOME)
    assert (slip.source_type, slip.attribute) == (
        SourceType.SALARY_SLIP,
        Attribute.MONTHLY_INCOME,
    )
    assert slip.mean == pytest.approx(0.90)
    # The bureau states the score, a salary slip does not: asking is a programming error.
    with pytest.raises(KeyError, match="SALARY_SLIP/bureau_score"):
        params.reliability_for(SourceType.SALARY_SLIP, Attribute.BUREAU_SCORE)


def test_params_reject_two_reliabilities_for_the_same_source_and_attribute(
    policy_pack: PolicyPack,
) -> None:
    reliabilities = tuple(initial_reliabilities(policy_pack))

    with pytest.raises(ValidationError, match="more than one reliability"):
        _params(policy_pack, reliabilities=(*reliabilities, reliabilities[0]))


@pytest.mark.parametrize("version", ["0", "v", "version-1", "v1.2"])
def test_params_version_format(policy_pack: PolicyPack, version: str) -> None:
    with pytest.raises(ValidationError):
        _params(policy_pack, version=version)


def test_params_survive_a_json_round_trip(policy_pack: PolicyPack) -> None:
    # Replay loads the snapshot back from JSON (D11) and must get the same parameters,
    # including the embedded policy pack.
    params = _params(policy_pack, version="v3", parent_version="v2")

    restored = Params.model_validate_json(params.model_dump_json())

    assert restored == params
    assert restored.policy_pack.rules == policy_pack.rules
    assert restored.risk_model == RISK_MODEL
