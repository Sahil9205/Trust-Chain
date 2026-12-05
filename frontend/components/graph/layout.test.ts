import { describe, expect, it } from "vitest";

import { boxesOverlap, layoutEvidenceGraph } from "./layout";

describe("layoutEvidenceGraph", () => {
  const graph = {
    nodes: [
      { id: "c1", kind: "claim", attribute: "monthly_income", label: "self" },
      { id: "c2", kind: "claim", attribute: "monthly_income", label: "slip" },
      { id: "c3", kind: "claim", attribute: "tenure_months", label: "employer" },
      { id: "r1", kind: "resolved", attribute: "monthly_income", label: "res income" },
      { id: "r2", kind: "resolved", attribute: "tenure_months", label: "res tenure" },
      { id: "rule1", kind: "rule", attribute: null, label: "emi" },
    ],
    edges: [
      { src_id: "r1", dst_id: "c2", type: "DERIVED_FROM" },
      { src_id: "r1", dst_id: "rule1", type: "SATISFIES" },
    ],
  };

  it("makes one column per attribute plus policy", () => {
    const laid = layoutEvidenceGraph(graph, {
      missing: [{ attribute: "bureau_score" }],
    });
    expect(laid.columns).toEqual(["monthly_income", "tenure_months", "bureau_score", "__policy__"]);
  });

  it("does not overlap node boxes", () => {
    const laid = layoutEvidenceGraph(graph, {
      missing: [{ attribute: "bureau_score" }],
    });
    for (let i = 0; i < laid.nodes.length; i += 1) {
      for (let j = i + 1; j < laid.nodes.length; j += 1) {
        expect(boxesOverlap(laid.nodes[i], laid.nodes[j])).toBe(false);
      }
    }
  });

  it("adds missing placeholders", () => {
    const laid = layoutEvidenceGraph(graph, {
      missing: [{ attribute: "bureau_score" }],
    });
    const missing = laid.nodes.filter((node) => node.kind === "missing");
    expect(missing).toHaveLength(1);
    expect(missing[0].placeholder).toBe(true);
    expect(missing[0].attribute).toBe("bureau_score");
  });
});
