"""Stage 4: the evidence graph.

Built first from the claims alone: two claims about the same attribute SUPPORT each other
when their values agree within the attribute's tolerance, and CONTRADICT otherwise. Later
stages extend it, so that the finished graph connects every piece of evidence to the
policy outcome:

    claim --SUPPORTS / CONTRADICTS--> claim
    resolved value --DERIVED_FROM--> the claim it was taken from
    resolved value --SATISFIES / VIOLATES--> policy rule
    missing verification (a node of its own, grouped by attribute)

The graph is stored in the trace as plain node and edge lists.
"""

from collections.abc import Sequence

import networkx as nx

from app.domain.base import DomainPack
from app.engine.formatting import format_number
from app.models.claim import NUMERIC_ATTRIBUTES, Attribute, Claim
from app.models.evidence import EdgeType, EvidenceEdge
from app.models.trace import (
    EvidenceGraph,
    GraphNode,
    MissingItem,
    NodeKind,
    ResolvedAttribute,
    RuleResult,
    RuleStatus,
)

# NLI judgment → graph edge. NEUTRAL adds no edge between the pair.
_NLI_EDGE = {
    "SUPPORT": EdgeType.SUPPORTS,
    "CONTRADICT": EdgeType.CONTRADICTS,
}


def resolved_node_id(attribute: Attribute) -> str:
    return f"res_{attribute.value}"


def rule_node_id(rule_id: str) -> str:
    return f"rule_{rule_id}"


def missing_node_id(item_id: str) -> str:
    return f"missing_{item_id}"


def build_claim_graph(
    claims: Sequence[Claim],
    domain: DomainPack,
    nli_judgments: Sequence[tuple[str, str, str]] = (),
) -> EvidenceGraph:
    """Claim nodes, and SUPPORTS / CONTRADICTS edges.

    Numeric attributes: one edge per pair, from the pack's tolerance. Text attributes: edges
    only from the NLI judgments passed in as `(claim_id_a, claim_id_b, SUPPORT|CONTRADICT|
    NEUTRAL)` (NEUTRAL adds nothing). Nodes are in claim order; each edge runs from the
    earlier claim to the later one, so the same inputs always give the same lists.
    """
    graph = nx.Graph()
    for claim in claims:
        graph.add_node(claim.id, claim=claim)
    for index, first in enumerate(claims):
        for second in claims[index + 1 :]:
            if first.attribute != second.attribute:
                continue
            if first.attribute not in NUMERIC_ATTRIBUTES:
                continue
            agree = domain.within_tolerance(
                first.attribute, first.numeric_value, second.numeric_value
            )
            graph.add_edge(
                first.id, second.id, type=EdgeType.SUPPORTS if agree else EdgeType.CONTRADICTS
            )

    by_id = {claim.id: claim for claim in claims}
    position = {claim.id: index for index, claim in enumerate(claims)}
    for left_id, right_id, label in nli_judgments:
        edge_type = _NLI_EDGE.get(label)
        if edge_type is None:
            continue
        if left_id not in by_id or right_id not in by_id:
            raise ValueError(f"NLI judgment names unknown claims: {left_id!r}, {right_id!r}")
        if by_id[left_id].attribute != by_id[right_id].attribute:
            raise ValueError("NLI judgment must compare two claims of the same attribute")
        # Earlier claim in the evidence list is the edge source, same as numeric pairs.
        src, dst = (
            (left_id, right_id) if position[left_id] < position[right_id] else (right_id, left_id)
        )
        graph.add_edge(src, dst, type=edge_type)

    nodes = tuple(
        GraphNode(
            id=claim_id,
            kind=NodeKind.CLAIM,
            attribute=data["claim"].attribute,
            label=_claim_label(data["claim"]),
        )
        for claim_id, data in graph.nodes(data=True)
    )
    edges = tuple(
        EvidenceEdge(src_id=src, dst_id=dst, type=data["type"])
        for src, dst, data in graph.edges(data=True)
    )
    return EvidenceGraph(nodes=nodes, edges=edges)


def contradicting_pairs(graph: EvidenceGraph) -> set[frozenset[str]]:
    """The pairs of claim ids joined by a CONTRADICTS edge."""
    return {
        frozenset((edge.src_id, edge.dst_id))
        for edge in graph.edges
        if edge.type is EdgeType.CONTRADICTS
    }


def add_resolution(graph: EvidenceGraph, resolution: Sequence[ResolvedAttribute]) -> EvidenceGraph:
    """A node per resolved value, linked to the claim it was taken from."""
    nodes = tuple(
        GraphNode(
            id=resolved_node_id(item.attribute),
            kind=NodeKind.RESOLVED,
            attribute=item.attribute,
            label=f"{item.attribute.value} = {format_number(item.value)}",
        )
        for item in resolution
    )
    edges = tuple(
        EvidenceEdge(
            src_id=resolved_node_id(item.attribute),
            dst_id=item.resolved_from_claim_id,
            type=EdgeType.DERIVED_FROM,
        )
        for item in resolution
    )
    return _extended(graph, nodes, edges)


def add_missing(graph: EvidenceGraph, missing: Sequence[MissingItem]) -> EvidenceGraph:
    """A node per verification that was expected and is absent. It has no edges: nothing
    in the evidence supports it, which is the point."""
    nodes = tuple(
        GraphNode(
            id=missing_node_id(item.id),
            kind=NodeKind.MISSING,
            attribute=item.attribute,
            label=(
                f"no {' or '.join(source.value for source in item.expected_sources)} "
                f"for {item.attribute.value}"
            ),
        )
        for item in missing
    )
    return _extended(graph, nodes, ())


def add_policy(
    graph: EvidenceGraph, policy: Sequence[RuleResult], domain: DomainPack
) -> EvidenceGraph:
    """A node per policy rule, linked from every resolved value the rule's feature uses.
    A rule that could not be evaluated gets a node and no edges."""
    present = {node.id for node in graph.nodes}
    nodes = []
    edges = []
    for result in policy:
        nodes.append(
            GraphNode(
                id=rule_node_id(result.rule_id),
                kind=NodeKind.RULE,
                label=(
                    f"{result.rule_id}: {result.feature} {result.op.value} "
                    f"{format_number(result.threshold)}"
                ),
            )
        )
        if result.status is RuleStatus.NA:
            continue
        edge_type = EdgeType.SATISFIES if result.status is RuleStatus.PASS else EdgeType.VIOLATES
        for attribute in domain.feature_inputs(result.feature):
            source = resolved_node_id(attribute)
            if source in present:
                edges.append(
                    EvidenceEdge(src_id=source, dst_id=rule_node_id(result.rule_id), type=edge_type)
                )
    return _extended(graph, tuple(nodes), tuple(edges))


def _claim_label(claim: Claim) -> str:
    if claim.is_text:
        return f"{claim.source_type.value}: {claim.text_value}"
    return f"{claim.source_type.value}: {format_number(claim.numeric_value)} {claim.unit}".rstrip()


def _extended(
    graph: EvidenceGraph, nodes: tuple[GraphNode, ...], edges: tuple[EvidenceEdge, ...]
) -> EvidenceGraph:
    """A new graph with the additions appended. The input graph is not changed."""
    return EvidenceGraph(nodes=(*graph.nodes, *nodes), edges=(*graph.edges, *edges))
