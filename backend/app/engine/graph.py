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
from app.models.claim import Attribute, Claim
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


def resolved_node_id(attribute: Attribute) -> str:
    return f"res_{attribute.value}"


def rule_node_id(rule_id: str) -> str:
    return f"rule_{rule_id}"


def missing_node_id(item_id: str) -> str:
    return f"missing_{item_id}"


def build_claim_graph(claims: Sequence[Claim], domain: DomainPack) -> EvidenceGraph:
    """Claim nodes, and one SUPPORTS or CONTRADICTS edge per pair of claims on an attribute.

    Nodes are in claim order and each edge runs from the earlier claim to the later one, so
    the same claims always give the same lists.
    """
    graph = nx.Graph()
    for claim in claims:
        graph.add_node(claim.id, claim=claim)
    for index, first in enumerate(claims):
        for second in claims[index + 1 :]:
            if first.attribute != second.attribute:
                continue
            agree = domain.within_tolerance(first.attribute, first.value, second.value)
            graph.add_edge(
                first.id, second.id, type=EdgeType.SUPPORTS if agree else EdgeType.CONTRADICTS
            )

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
    return f"{claim.source_type.value}: {format_number(claim.value)} {claim.unit}".rstrip()


def _extended(
    graph: EvidenceGraph, nodes: tuple[GraphNode, ...], edges: tuple[EvidenceEdge, ...]
) -> EvidenceGraph:
    """A new graph with the additions appended. The input graph is not changed."""
    return EvidenceGraph(nodes=(*graph.nodes, *nodes), edges=(*graph.edges, *edges))
