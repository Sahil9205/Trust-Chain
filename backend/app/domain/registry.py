"""Which domain implementation goes with a policy pack.

A parameter version embeds its policy pack, and the pack names its domain. The pipeline
asks this registry for the matching `DomainPack`, so adding a domain means adding one
entry here and never touching the pipeline.
"""

from collections.abc import Callable

from app.domain.base import DomainPack, PolicyPackError
from app.domain.insurance_stub import InsuranceDomainPack
from app.domain.loan import LoanDomainPack
from app.models.policy import PolicyPack

DOMAIN_PACKS: dict[str, Callable[[PolicyPack], DomainPack]] = {
    "personal_loan": LoanDomainPack,
    "insurance_stub": InsuranceDomainPack,
}


def domain_pack_for(policy: PolicyPack) -> DomainPack:
    """The domain implementation for `policy.domain`."""
    try:
        factory = DOMAIN_PACKS[policy.domain]
    except KeyError:
        raise PolicyPackError(
            f"Policy pack {policy.pack_id!r} names the domain {policy.domain!r}, which is not "
            f"registered. Known domains: {sorted(DOMAIN_PACKS)}."
        ) from None
    return factory(policy)
