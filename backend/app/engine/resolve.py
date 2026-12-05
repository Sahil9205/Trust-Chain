"""Stage 6: settle on one value per attribute.

The claim with the highest effective reliability wins. The margin is the winner's
reliability minus the runner-up's. A conflict is ambiguous when the two most reliable
claims contradict each other and the margin is below `ambiguity_margin`: the engine then
cannot honestly say which one to believe, and that blocks an approval.

Claims that lose are not removed. They stay in the evidence, the graph and the conflict
record, so an auditor sees what was set aside and why.
"""

from collections.abc import Sequence

from app.engine.graph import contradicting_pairs
from app.models.claim import NUMERIC_ATTRIBUTES, Attribute, Claim, SourceType
from app.models.policy import Thresholds
from app.models.trace import (
    ClaimProvenance,
    ConflictRecord,
    EvidenceGraph,
    ResolutionMethod,
    ResolvedAttribute,
)

# Equal reliabilities are broken in this fixed order, then by claim id, so the result
# never depends on the order in which the sources happened to answer.
TIE_BREAK_ORDER: tuple[SourceType, ...] = (
    SourceType.EMPLOYER_VERIFICATION,
    SourceType.BUREAU_API,
    SourceType.ITR,
    SourceType.SALARY_SLIP,
    SourceType.SELF_DECLARED,
)

# Margins are rounded before they are compared with the threshold: 0.90 - 0.80 is
# 0.09999999999999998 in floating point and must not count as "below 0.10".
MARGIN_DECIMALS = 9


def resolve_attributes(
    claims: Sequence[Claim],
    provenance: Sequence[ClaimProvenance],
    graph: EvidenceGraph,
    conflicts: Sequence[ConflictRecord],
    thresholds: Thresholds,
) -> tuple[tuple[ResolvedAttribute, ...], tuple[ConflictRecord, ...]]:
    """The resolved value of every attribute that has a claim, and the conflict records
    completed with the winner, the margin and the ambiguity flag."""
    trust = {record.claim_id: record for record in provenance}
    contradicting = contradicting_pairs(graph)
    in_conflict = {conflict.attribute for conflict in conflicts}

    def rank(claim: Claim) -> tuple[float, int, str]:
        tie_break = TIE_BREAK_ORDER.index(claim.source_type)
        return (-trust[claim.id].effective_reliability, tie_break, claim.id)

    resolution: list[ResolvedAttribute] = []
    ambiguous: dict[Attribute, bool] = {}
    winners: dict[Attribute, Claim] = {}
    margins: dict[Attribute, float | None] = {}
    for attribute in Attribute:
        candidates = sorted((claim for claim in claims if claim.attribute == attribute), key=rank)
        if not candidates:
            continue
        winner = candidates[0]
        winners[attribute] = winner
        winner_trust = trust[winner.id].effective_reliability

        margin: float | None = None
        ambiguous[attribute] = False
        if len(candidates) == 1:
            method = ResolutionMethod.SINGLE_SOURCE
        else:
            runner_up = candidates[1]
            margin = round(
                winner_trust - trust[runner_up.id].effective_reliability, MARGIN_DECIMALS
            )
            if attribute in in_conflict:
                method = ResolutionMethod.HIGHEST_RELIABILITY
                top_two_contradict = frozenset((winner.id, runner_up.id)) in contradicting
                # NLI contradictions are already a firm judgment; only numeric conflicts
                # can be ambiguous from a thin reliability margin.
                ambiguous[attribute] = (
                    attribute in NUMERIC_ATTRIBUTES
                    and top_two_contradict
                    and margin < thresholds.ambiguity_margin
                )
            else:
                method = ResolutionMethod.AGREEING_SOURCES
        margins[attribute] = margin

        # Text attributes stay in the conflict list and the evidence; they are not a
        # resolved number the risk model or policy can read.
        if attribute not in NUMERIC_ATTRIBUTES:
            continue

        resolution.append(
            ResolvedAttribute(
                attribute=attribute,
                value=winner.numeric_value,
                resolved_from_claim_id=winner.id,
                source_type=winner.source_type,
                effective_reliability=winner_trust,
                method=method,
                margin=margin,
            )
        )

    completed = tuple(
        conflict.model_copy(
            update={
                "resolved_to": winners[conflict.attribute].id,
                "margin": margins[conflict.attribute],
                "ambiguous": ambiguous[conflict.attribute],
            }
        )
        for conflict in conflicts
    )
    return tuple(resolution), completed


def resolved_values(resolution: Sequence[ResolvedAttribute]) -> dict[Attribute, float]:
    """Attribute -> resolved value, the form the domain's feature builder takes."""
    return {item.attribute: item.value for item in resolution}
