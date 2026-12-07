"use client";

import {
  Background,
  Controls,
  MarkerType,
  ReactFlow,
  type Edge,
  type Node,
  type NodeMouseHandler,
} from "@xyflow/react";
import { useMemo, useState } from "react";
import "@xyflow/react/dist/style.css";

import { layoutEvidenceGraph, type GraphEdge, type GraphNode } from "./layout";
import { NodeInspector } from "./NodeInspector";

const SOURCE_COLOR: Record<string, string> = {
  SELF_DECLARED: "var(--source-self)",
  SALARY_SLIP: "var(--source-slip)",
  ITR: "var(--source-itr)",
  EMPLOYER_VERIFICATION: "var(--source-employer)",
  BUREAU_API: "var(--source-bureau)",
};

type Provenance = {
  claim_id?: string;
  source_type?: string;
  reliability?: number;
};

type Props = {
  graph: { nodes: GraphNode[]; edges: GraphEdge[] };
  provenance?: Provenance[] | null;
  conflicts?: { attribute?: string; claim_ids?: string[]; resolved_to?: string }[] | null;
  missing?: { attribute?: string | null }[] | null;
};

export function EvidenceGraph({ graph, provenance, conflicts, missing }: Props) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const laid = useMemo(() => layoutEvidenceGraph(graph, { missing }), [graph, missing]);

  const provById = useMemo(() => {
    const map = new Map<string, Provenance>();
    for (const item of provenance ?? []) {
      if (item.claim_id) map.set(item.claim_id, item);
    }
    return map;
  }, [provenance]);

  const winning = useMemo(() => {
    const set = new Set<string>();
    for (const edge of laid.edges) {
      if (edge.type === "DERIVED_FROM" || edge.type === "SATISFIES" || edge.type === "VIOLATES") {
        set.add(edge.src_id);
        set.add(edge.dst_id);
      }
    }
    return set;
  }, [laid.edges]);

  const nodes: Node[] = useMemo(
    () =>
      laid.nodes.map((node) => {
        const prov = provById.get(node.id);
        const color =
          node.kind === "missing"
            ? "transparent"
            : node.kind === "rule"
              ? "var(--border)"
              : SOURCE_COLOR[prov?.source_type ?? ""] ?? "var(--surface-2)";
        const size =
          node.kind === "claim" && prov?.reliability != null
            ? 36 + prov.reliability * 18
            : 44;
        return {
          id: node.id,
          position: { x: node.x, y: node.y },
          data: { label: node.label ?? node.id },
          style: {
            width: node.width,
            height: size,
            border: node.placeholder ? "1px dashed var(--muted)" : "1px solid var(--border)",
            borderRadius: 8,
            background: node.kind === "missing" ? "transparent" : "var(--surface)",
            color: "var(--foreground)",
            fontSize: 11,
            boxShadow: winning.has(node.id) ? "0 0 0 1px var(--approve)" : undefined,
            borderLeft: `4px solid ${color}`,
          },
        } satisfies Node;
      }),
    [laid.nodes, provById, winning],
  );

  const edges: Edge[] = useMemo(
    () =>
      laid.edges.map((edge, index) => {
        const contradicts = edge.type === "CONTRADICTS";
        const path =
          edge.type === "DERIVED_FROM" || edge.type === "SATISFIES" || edge.type === "VIOLATES";
        return {
          id: `${edge.src_id}-${edge.dst_id}-${index}`,
          source: edge.type === "DERIVED_FROM" ? edge.dst_id : edge.src_id,
          target: edge.type === "DERIVED_FROM" ? edge.src_id : edge.dst_id,
          label: edge.type,
          style: {
            stroke: contradicts ? "var(--reject)" : path ? "var(--approve)" : "var(--muted)",
            strokeDasharray: edge.type.includes("MISSING") ? "4 4" : undefined,
          },
          markerEnd: { type: MarkerType.ArrowClosed },
        } satisfies Edge;
      }),
    [laid.edges],
  );

  const onNodeClick: NodeMouseHandler = (_event, node) => setSelectedId(node.id);
  const selected = laid.nodes.find((node) => node.id === selectedId) ?? null;

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_280px]">
      <div className="h-[520px] overflow-hidden rounded-lg border border-border bg-background">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          fitView
          onNodeClick={onNodeClick}
          proOptions={{ hideAttribution: true }}
        >
          <Background color="#000000" gap={20} size={1} className="opacity-15" />
          <Controls />
        </ReactFlow>
      </div>
      <NodeInspector
        node={selected}
        provenance={provenance}
        conflicts={conflicts}
        onClose={() => setSelectedId(null)}
      />
    </div>
  );
}
