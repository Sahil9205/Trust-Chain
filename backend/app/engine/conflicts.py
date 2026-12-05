"""Stage 5: list the attributes on which the evidence contradicts itself.

Numeric attributes: the CONTRADICTS edges that the graph stage derived from the
tolerances. Text attributes: the CONTRADICTS edges that came from NLI judgments. Both
kinds of edge are already on the graph; this stage only turns them into records. The
language-model call itself happened outside the graph (D23).
"""

from collections.abc import Sequence

from app.domain.base import DomainPack, value_difference
from app.models.claim import NUMERIC_ATTRIBUTES, Attribute, Claim
from app.models.evidence import EdgeType
from app.models.policy import ToleranceKind
from app.models.trace import ConflictRecord, Detector, EvidenceGraph


def detect_conflicts(
    claims: Sequence[Claim], graph: EvidenceGraph, domain: DomainPack
) -> tuple[ConflictRecord, ...]:
    """One record per attribute that has at least one pair of contradicting claims.

    Which claim wins, by what margin, and whether the conflict is ambiguous are filled in
    by the resolution stage. Text conflicts use detector `nli` and a unit difference of 1
    (contradict) against a tolerance of 0; they are never marked ambiguous later from a
    numeric margin alone — the NLI label already chose CONTRADICT.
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
        involved = {claim.id for pair in pairs[attribute] for claim in pair}
        claim_ids = tuple(claim.id for claim in claims if claim.id in involved)
        if attribute in NUMERIC_ATTRIBUTES:
            tolerance = domain.policy.tolerances[attribute]
            records.append(
                ConflictRecord(
                    attribute=attribute,
                    claim_ids=claim_ids,
                    detector=Detector.NUMERIC,
                    difference=max(
                        value_difference(tolerance, first.numeric_value, second.numeric_value)
                        for first, second in pairs[attribute]
                    ),
                    difference_kind=tolerance.kind,
                    tolerance=tolerance.value,
                )
            )
        else:
            records.append(
                ConflictRecord(
                    attribute=attribute,
                    claim_ids=claim_ids,
                    detector=Detector.NLI,
                    difference=1.0,
                    difference_kind=ToleranceKind.ABSOLUTE,
                    tolerance=0.0,
                )
            )
    return tuple(records)
