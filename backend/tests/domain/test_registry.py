import pytest

from app.domain.base import PolicyPackError
from app.domain.loan import LoanDomainPack
from app.domain.registry import domain_pack_for
from app.models.policy import PolicyPack


def test_shipped_pack_gets_the_loan_domain(policy_pack: PolicyPack) -> None:
    domain = domain_pack_for(policy_pack)

    assert isinstance(domain, LoanDomainPack)
    assert domain.policy is policy_pack


def test_pack_for_an_unregistered_domain_is_rejected(policy_pack: PolicyPack) -> None:
    # A pack for another domain must not be run through the loan formulas.
    pack = policy_pack.model_copy(update={"domain": "motor_insurance"})

    with pytest.raises(PolicyPackError, match="motor_insurance"):
        domain_pack_for(pack)
