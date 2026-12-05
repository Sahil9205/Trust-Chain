"use client";

import { useState } from "react";

import { JsonView } from "@/components/ui/JsonView";

type Detail = {
  trace: {
    stages: Record<string, unknown>;
  };
  outcome?: unknown;
  attribution?: unknown;
  verification?: unknown;
};

const STEPS: { id: string; title: string; pick: (d: Detail) => unknown }[] = [
  { id: "evidence", title: "Evidence", pick: (d) => ({ evidence: d.trace.stages.evidence, provenance: d.trace.stages.provenance }) },
  {
    id: "reasoning",
    title: "Reasoning",
    pick: (d) => ({ resolution: d.trace.stages.resolution, risk: d.trace.stages.risk }),
  },
  {
    id: "uncertainty",
    title: "Uncertainty",
    pick: (d) => ({
      calibration: d.trace.stages.calibration,
      evidence_confidence: d.trace.stages.evidence_confidence,
      missing: d.trace.stages.missing,
    }),
  },
  { id: "conflicts", title: "Conflicts", pick: (d) => d.trace.stages.conflicts },
  { id: "policy", title: "Policy", pick: (d) => d.trace.stages.policy },
  { id: "decision", title: "Decision", pick: (d) => d.trace.stages.decision },
  {
    id: "outcome",
    title: "Outcome",
    pick: (d) => ({
      outcome: d.outcome ?? "awaiting outcome",
      verification: d.verification,
      attribution: d.attribution,
    }),
  },
];

export function TraceTimeline({ detail }: { detail: Detail }) {
  const [open, setOpen] = useState<string | null>("decision");

  return (
    <ol className="space-y-2">
      {STEPS.map((step, index) => {
        const expanded = open === step.id;
        return (
          <li key={step.id} className="rounded border border-border bg-surface">
            <button
              type="button"
              className="flex w-full items-center gap-3 px-3 py-2 text-left text-sm"
              onClick={() => setOpen(expanded ? null : step.id)}
            >
              <span className="font-mono text-xs text-muted">{index + 1}</span>
              <span className="font-medium">{step.title}</span>
              <span className="ml-auto text-xs text-muted">{expanded ? "Collapse" : "Expand"}</span>
            </button>
            {expanded ? (
              <div className="border-t border-border p-3">
                {step.id === "outcome" && detail.outcome == null ? (
                  <p className="mb-2 text-sm text-muted">Awaiting outcome.</p>
                ) : null}
                <JsonView value={step.pick(detail)} label={`${step.title} payload`} />
              </div>
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}
