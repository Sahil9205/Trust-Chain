"""A second domain pack that reuses the loan feature math.

It exists only to show that a new domain is a registry entry plus a YAML file: the
decision pipeline is not edited. It is not a realistic insurance underwriting model.
"""

from pathlib import Path
from typing import Self

from app.domain.base import load_policy_pack
from app.domain.loan import LoanDomainPack
from app.models.policy import PolicyPack


class InsuranceDomainPack(LoanDomainPack):
    """Same features and EMI formula as personal loans; different policy pack."""

    @classmethod
    def from_file(cls, path: Path) -> Self:
        return cls(load_policy_pack(path))


def insurance_pack_from_policy(policy: PolicyPack) -> InsuranceDomainPack:
    return InsuranceDomainPack(policy)
