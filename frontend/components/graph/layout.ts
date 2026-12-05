/** Pure layout for the evidence graph: one column per attribute. */

export type GraphNode = {
  id: string;
  kind: string;
  attribute?: string | null;
  label?: string;
};

export type GraphEdge = {
  src_id: string;
  dst_id: string;
  type: string;
};

export type EvidenceGraphInput = {
  nodes: GraphNode[];
  edges: GraphEdge[];
};

export type MissingItem = {
  attribute?: string | null;
  required_source_types?: string[] | null;
};

export type LaidOutNode = GraphNode & {
  x: number;
  y: number;
  width: number;
  height: number;
  placeholder?: boolean;
};

export type LaidOutGraph = {
  nodes: LaidOutNode[];
  edges: GraphEdge[];
  columns: string[];
};

const COL_GAP = 220;
const ROW_GAP = 90;
const NODE_W = 160;
const NODE_H = 44;

export function layoutEvidenceGraph(
  graph: EvidenceGraphInput,
  options: { missing?: MissingItem[] | null } = {},
): LaidOutGraph {
  const attributeOrder: string[] = [];
  const seen = new Set<string>();

  for (const node of graph.nodes) {
    if (!node.attribute || seen.has(node.attribute)) continue;
    seen.add(node.attribute);
    attributeOrder.push(node.attribute);
  }
  for (const item of options.missing ?? []) {
    const attr = item.attribute;
    if (!attr || seen.has(attr)) continue;
    seen.add(attr);
    attributeOrder.push(attr);
  }

  // Rules without attribute sit in a final "policy" column.
  const columns = [...attributeOrder, "__policy__"];
  const colIndex = new Map(columns.map((name, index) => [name, index]));

  const claimsByAttr = new Map<string, GraphNode[]>();
  const resolvedByAttr = new Map<string, GraphNode[]>();
  const rules: GraphNode[] = [];

  for (const node of graph.nodes) {
    if (node.kind === "claim" && node.attribute) {
      const list = claimsByAttr.get(node.attribute) ?? [];
      list.push(node);
      claimsByAttr.set(node.attribute, list);
    } else if (node.kind === "resolved" && node.attribute) {
      const list = resolvedByAttr.get(node.attribute) ?? [];
      list.push(node);
      resolvedByAttr.set(node.attribute, list);
    } else if (node.kind === "rule") {
      rules.push(node);
    }
  }

  const laid: LaidOutNode[] = [];
  const occupied = new Set<string>();

  function place(node: GraphNode, col: number, row: number, placeholder = false) {
    const x = col * COL_GAP;
    const y = row * ROW_GAP;
    const key = `${x}:${y}`;
    if (occupied.has(key)) {
      throw new Error(`overlapping node at ${key}`);
    }
    occupied.add(key);
    laid.push({
      ...node,
      x,
      y,
      width: NODE_W,
      height: NODE_H,
      placeholder,
    });
  }

  for (const [attr, claims] of claimsByAttr) {
    const col = colIndex.get(attr) ?? 0;
    claims.forEach((node, row) => place(node, col, row));
  }

  for (const [attr, resolved] of resolvedByAttr) {
    const col = colIndex.get(attr) ?? 0;
    const claimCount = claimsByAttr.get(attr)?.length ?? 0;
    resolved.forEach((node, offset) => place(node, col, claimCount + offset));
  }

  const missingAttrs = new Set(
    (options.missing ?? []).map((item) => item.attribute).filter(Boolean) as string[],
  );
  for (const attr of missingAttrs) {
    const col = colIndex.get(attr) ?? 0;
    const claimCount = claimsByAttr.get(attr)?.length ?? 0;
    const resolvedCount = resolvedByAttr.get(attr)?.length ?? 0;
    place(
      {
        id: `missing_${attr}`,
        kind: "missing",
        attribute: attr,
        label: `missing ${attr}`,
      },
      col,
      claimCount + resolvedCount,
      true,
    );
  }

  const policyCol = colIndex.get("__policy__") ?? columns.length - 1;
  rules.forEach((node, row) => place(node, policyCol, row));

  return { nodes: laid, edges: graph.edges, columns };
}

export function boxesOverlap(a: LaidOutNode, b: LaidOutNode): boolean {
  return !(
    a.x + a.width <= b.x ||
    b.x + b.width <= a.x ||
    a.y + a.height <= b.y ||
    b.y + b.height <= a.y
  );
}
