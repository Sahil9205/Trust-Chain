"""Stage 3: how much each claim is trusted under the parameter version in force.

effective reliability = mean of the source's Beta distribution * recency factor

The recency factor is 1 except for the source types the policy pack lists under `recency`
(bureau reports): for those it is exp(-rate_per_year * max(0, age_days - grace_days) / 365),
so a report that is months old counts for less than a fresh one.
"""

import math
from collections.abc import Sequence
from datetime import datetime

from app.models.claim import Claim
from app.models.params import Params
from app.models.policy import RecencyConfig
from app.models.trace import ClaimProvenance

SECONDS_PER_DAY = 86_400
DAYS_PER_YEAR = 365


def recency_factor(recency: RecencyConfig, claim: Claim, age_days: float) -> float:
    if claim.source_type not in recency.applies_to:
        return 1.0
    days_past_grace = max(0.0, age_days - recency.grace_days)
    return math.exp(-recency.rate_per_year * days_past_grace / DAYS_PER_YEAR)


def tag_provenance(
    claims: Sequence[Claim], params: Params, as_of: datetime
) -> tuple[ClaimProvenance, ...]:
    """One provenance record per claim, in claim order.

    `as_of` is the decision's reference time (from the application); the clock is never read.
    A claim from a source type that the parameters hold no reliability for is an error: the
    engine does not guess how far to trust an unknown kind of source.
    """
    records = []
    for claim in claims:
        try:
            reliability = params.reliability_for(claim.source_type, claim.attribute)
        except KeyError as error:
            raise ValueError(
                f"Claim {claim.id} states {claim.attribute.value} from {claim.source_type.value}, "
                f"and params {params.version} holds no reliability for that pair."
            ) from error

        # A claim dated after the decision time is treated as fresh, not as negative age.
        age_days = max(0.0, (as_of - claim.observed_at).total_seconds() / SECONDS_PER_DAY)
        factor = recency_factor(params.policy_pack.recency, claim, age_days)
        low, high = reliability.credible_interval()
        records.append(
            ClaimProvenance(
                claim_id=claim.id,
                source_type=claim.source_type,
                attribute=claim.attribute,
                base_reliability=reliability.mean,
                age_days=age_days,
                recency_factor=factor,
                effective_reliability=reliability.mean * factor,
                reliability_ci=(low * factor, high * factor),
            )
        )
    return tuple(records)
