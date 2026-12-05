"""The insurance stub registers as a second domain without changing the pipeline."""

from pathlib import Path

from app.config import REPO_ROOT
from app.domain.base import load_policy_pack
from app.domain.insurance_stub import InsuranceDomainPack
from app.domain.registry import domain_pack_for
from app.engine.pipeline import run_pipeline
from app.services.bootstrap import build_params_v0
from tests.conftest import AS_OF, rohan_case

INSURANCE_PACK = REPO_ROOT / "policy_packs" / "insurance_stub.yaml"


def test_insurance_stub_loads_and_decides_through_the_loan_pipeline(
    risk_model,
) -> None:
    policy = load_policy_pack(INSURANCE_PACK)
    assert policy.domain == "insurance_stub"
    domain = domain_pack_for(policy)
    assert isinstance(domain, InsuranceDomainPack)

    params = build_params_v0(policy, risk_model, AS_OF)
    application, claims = rohan_case("INS-1", employer_tenure=36)
    stages = run_pipeline(application, claims, params, use_graph=False)

    assert stages.decision.label.value in {"APPROVE", "REJECT", "REFER_TO_HUMAN"}
    assert Path(INSURANCE_PACK).is_file()
