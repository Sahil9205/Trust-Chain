"""Error attribution: why a confident decision turned out wrong.

A confident miss is a loan that defaulted although its calibrated probability of repayment
was at least 0.70, or one that was repaid although it was at most 0.30.

Once an investigation has established the applicant's true values, the miss is explained
in three steps, all with the model and parameters the decision itself used:

1. `p_oracle`: the probability on the true value of every attribute. If knowing the truth
   would have moved the prediction toward what happened by less than 0.05, better evidence
   would not have helped: IRREDUCIBLE_RISK. That includes the case where the truth would
   have made the prediction worse.
2. Otherwise the truth is substituted for one resolved attribute at a time. The attribute
   whose correction moves the probability furthest toward what happened is the culprit.
3. The culprit is classified by how its wrong value got into the decision, checked in
   this order:
     - only self-declared claims existed for it               MISSING_VERIFICATION
     - sources contradicted each other and a claim that lost
       was within tolerance of the truth                      CONFLICT_MISRESOLVED
     - the value came from a source that is normally accurate  STALE_OR_NOISY_SOURCE
     - anything else                                           UNRELIABLE_SOURCE_USED
"""

from collections.abc import Mapping

from app.domain.registry import domain_pack_for
from app.engine.calibrate import calibrate
from app.engine.resolve import resolved_values
from app.engine.risk import score_risk
from app.models.application import Application
from app.models.claim import NUMERIC_ATTRIBUTES, Attribute, SourceType
from app.models.learning import AttributeDelta, Attribution, AttributionClass, Outcome
from app.models.params import Params
from app.models.trace import DecisionTrace

# A default at or above MISS_HIGH, or a repayment at or below MISS_LOW, is a confident miss.
MISS_HIGH = 0.70
MISS_LOW = 0.30
# Perfect information must improve the prediction by at least this much for the miss to
# count as an evidence failure.
MIN_IMPROVEMENT = 0.05

# Sources whose claims are right unless something went wrong with that one report.
NORMALLY_ACCURATE_SOURCES = frozenset(
    {SourceType.BUREAU_API, SourceType.ITR, SourceType.EMPLOYER_VERIFICATION}
)


def is_confident_miss(p_cal: float | None, outcome: Outcome) -> bool:
    """Whether a decision with this calibrated P(repay) was confidently wrong. A decision
    without a probability made no prediction, so it cannot be a miss."""
    if p_cal is None:
        return False
    if outcome is Outcome.DEFAULTED:
        return p_cal >= MISS_HIGH
    return p_cal <= MISS_LOW


def attribute_miss(
    trace: DecisionTrace, truth: Mapping[Attribute, float], outcome: Outcome, params: Params
) -> Attribution:
    """Attribute the miss recorded in `trace`, given the applicant's true values.

    `params` must be the version the trace was decided under and `truth` must hold every
    attribute; a trace without a probability cannot be attributed. Each of these raises
    `ValueError`.
    """
    stages = trace.stages
    p_used = stages.calibration.p_cal
    raw_used = stages.risk.p_raw
    if p_used is None or raw_used is None:
        raise ValueError(f"trace {trace.trace_id} has no probability to attribute")
    if params.version != trace.params_version:
        raise ValueError(
            f"trace {trace.trace_id} was decided under params {trace.params_version}, "
            f"not {params.version}"
        )
    # Text attributes (employment_type) are not risk inputs and need no numeric truth.
    unverified = [attribute.value for attribute in NUMERIC_ATTRIBUTES if attribute not in truth]
    if unverified:
        raise ValueError(f"the verification holds no true value for: {unverified}")

    domain = domain_pack_for(params.policy_pack)
    intake = stages.intake
    application = Application(
        application_id=trace.application_id,
        requested_amount=intake.requested_amount,
        tenor_months=intake.tenor_months,
        annual_rate=intake.annual_rate,
        as_of=intake.as_of,
    )

    def probabilities(values: Mapping[Attribute, float]) -> tuple[float, float]:
        """Calibrated and raw P(repay) on these attribute values."""
        risk = score_risk(params.risk_model, domain.features(application, values))
        calibrated = calibrate(risk.p_raw, params.calibration).p_cal
        if risk.p_raw is None or calibrated is None:
            raise ValueError(
                f"no probability can be computed for {trace.application_id} on these values"
            )
        return calibrated, risk.p_raw

    def toward_outcome(change: float) -> float:
        """How far a change in P(repay) moves the prediction toward what happened."""
        return -change if outcome is Outcome.DEFAULTED else change

    resolved = resolved_values(stages.resolution)
    p_oracle, _ = probabilities(truth)

    deltas: list[AttributeDelta] = []
    # Per attribute: improvement of the calibrated probability, then of the raw one. The
    # raw one only breaks ties, which a stepwise calibration curve can produce.
    improvements: dict[Attribute, tuple[float, float]] = {}
    for attribute in Attribute:
        if attribute not in resolved:
            continue
        p_substituted, raw_substituted = probabilities(resolved | {attribute: truth[attribute]})
        deltas.append(
            AttributeDelta(
                attribute=attribute,
                resolved_value=resolved[attribute],
                true_value=truth[attribute],
                p_substituted=p_substituted,
                delta_p=p_substituted - p_used,
            )
        )
        improvements[attribute] = (
            toward_outcome(p_substituted - p_used),
            toward_outcome(raw_substituted - raw_used),
        )

    record = {
        "trace_id": trace.trace_id,
        "application_id": trace.application_id,
        "params_version": trace.params_version,
        "outcome": outcome,
        "p_used": p_used,
        "p_oracle": p_oracle,
        "deltas": tuple(deltas),
    }
    if toward_outcome(p_oracle - p_used) < MIN_IMPROVEMENT:
        return Attribution(attribution_class=AttributionClass.IRREDUCIBLE_RISK, **record)

    # max() keeps the first of equal candidates, so ties fall to the attribute order.
    culprit = max(improvements, key=lambda attribute: improvements[attribute])
    winner_id = next(
        item.resolved_from_claim_id for item in stages.resolution if item.attribute is culprit
    )
    claims = [claim for claim in stages.evidence if claim.attribute is culprit]
    winner = next(claim for claim in claims if claim.id == winner_id)
    in_conflict = any(conflict.attribute is culprit for conflict in stages.conflicts)
    a_loser_was_right = any(
        domain.within_tolerance(culprit, claim.value, truth[culprit])
        for claim in claims
        if claim.id != winner_id
    )

    if all(claim.source_type is SourceType.SELF_DECLARED for claim in claims):
        attribution_class = AttributionClass.MISSING_VERIFICATION
    elif in_conflict and a_loser_was_right:
        attribution_class = AttributionClass.CONFLICT_MISRESOLVED
    elif winner.source_type in NORMALLY_ACCURATE_SOURCES:
        attribution_class = AttributionClass.STALE_OR_NOISY_SOURCE
    else:
        attribution_class = AttributionClass.UNRELIABLE_SOURCE_USED

    return Attribution(
        attribution_class=attribution_class,
        culprit_attribute=culprit,
        culprit_claim_id=winner_id,
        culprit_source_type=winner.source_type,
        claim_ids=tuple(claim.id for claim in claims),
        **record,
    )
