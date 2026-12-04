"""Stage 5: list the attributes on which the evidence contradicts itself.

This is the numeric detector: it reads the CONTRADICTS edges that the graph stage derived
from the tolerances. (Text attributes get a language-model judgment in Phase 5; that
judgment arrives as data, and this stage stays a pure function.)
"""

from collections.abc import Sequence

from app.domain.base import DomainPack, value_difference
from app.models.claim import Attribute, Claim
from app.models.evidence import EdgeType
from app.models.trace import ConflictRecord, Detector, EvidenceGraph


def detect_conflicts(
    claims: Sequence[Claim], graph: EvidenceGraph, domain: DomainPack
) -> tuple[ConflictRecord, ...]:
    """One record per attribute that has at least one pair of contradicting claims.

    Which claim wins, by what margin, and whether the conflict is ambiguous are filled in
    by the resolution stage.
    """
    by_id = {claim.id: claim for claim in claims}
    pairs: dict[Attribute, list[tuple[Claim, Claim]]] = {}
    for edge in graph.edges:
        if edge.type is EdgeType.CONTRADICTS:
            first, second = by_id[edge.src_id], by_id[edge.dst_id]
            pairs.setdefault(first.attribute, []).append((first, second))

    records = []
    for attribute in Attribute:
        if attribute not in pairs:
            continue
        tolerance = domain.policy.tolerances[attribute]
        involved = {claim.id for pair in pairs[attribute] for claim in pair}
        records.append(
            ConflictRecord(
                attribute=attribute,
                claim_ids=tuple(claim.id for claim in claims if claim.id in involved),
                detector=Detector.NUMERIC,
                difference=max(
                    value_difference(tolerance, first.value, second.value)
                    for first, second in pairs[attribute]
                ),
                difference_kind=tolerance.kind,
                tolerance=tolerance.value,
            )
        )
    return tuple(records)
