"""Stage 7: record the verification that was expected and did not arrive.

Missing evidence is information. An income that only the applicant vouches for is a
different situation from one a salary slip confirms, even when the number is the same,
so each absence is written into the trace and costs evidence confidence.
"""

from collections.abc import Sequence

from app.domain.base import DomainPack
from app.models.claim import Claim
from app.models.trace import MissingItem


def find_missing(claims: Sequence[Claim], domain: DomainPack) -> tuple[MissingItem, ...]:
    """One item per required verification that no claim satisfies, in policy-pack order.

    A requirement is satisfied by any claim about its attribute from one of its accepted
    source types.
    """
    supplied = {(claim.attribute, claim.source_type) for claim in claims}
    return tuple(
        MissingItem(
            id=requirement.id,
            attribute=requirement.attribute,
            expected_sources=tuple(requirement.any_of),
            why_it_matters=requirement.why_it_matters,
            confidence_penalty=requirement.penalty,
        )
        for requirement in domain.policy.required_verification
        if not any((requirement.attribute, source) in supplied for source in requirement.any_of)
    )
