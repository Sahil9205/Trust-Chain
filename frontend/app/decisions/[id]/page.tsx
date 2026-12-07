"use client";

import { useParams } from "next/navigation";
import { useState } from "react";

import { ConfidenceBreakdown } from "@/components/decision/ConfidenceBreakdown";
import { CounterfactualList } from "@/components/decision/CounterfactualList";
import { DecisionBadge } from "@/components/decision/DecisionBadge";
import { PolicyList } from "@/components/decision/PolicyList";
import { ProbabilityBar } from "@/components/decision/ProbabilityBar";
import { ReasonsList } from "@/components/decision/ReasonsList";
import { ReplayPanel } from "@/components/decision/ReplayPanel";
import { TraceTimeline } from "@/components/decision/TraceTimeline";
import { EvidenceGraph } from "@/components/graph/EvidenceGraph";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ErrorState } from "@/components/ui/ErrorState";
import { PageSkeleton } from "@/components/ui/Skeleton";
import { TabPanel, Tabs } from "@/components/ui/Tabs";
import { useCounterfactuals, useDecision } from "@/hooks/useApi";
import { exportReportsToExcel } from "@/lib/export/excel";
import { exportReportsToPdf } from "@/lib/export/pdf";
import { buildDecisionReport } from "@/lib/export/report";

const TABS = [
  { id: "summary", label: "Summary" },
  { id: "graph", label: "Evidence graph" },
  { id: "trace", label: "Trace" },
  { id: "counterfactuals", label: "Counterfactuals" },
  { id: "replay", label: "Replay & integrity" },
];

export default function DecisionDetailPage() {
  const params = useParams<{ id: string }>();
  const traceId = params.id;
  const [tab, setTab] = useState("summary");
  const [exporting, setExporting] = useState<"excel" | "pdf" | null>(null);
  const detail = useDecision(traceId);
  const counterfactuals = useCounterfactuals(tab === "counterfactuals" ? traceId : null);

  if (detail.isLoading) return <PageSkeleton />;
  if (detail.error || !detail.data) {
    return (
      <ErrorState
        message={detail.error instanceof Error ? detail.error.message : "Decision not found"}
        onRetry={() => detail.mutate()}
      />
    );
  }

  const { trace, outcome, attribution, verification } = detail.data;
  const stages = trace.stages as Record<string, unknown>;
  const decision = stages.decision as {
    label?: string;
    reasons?: unknown[];
  };
  const explanation = stages.explanation as { text?: string; validated?: boolean } | undefined;
  const calibration = stages.calibration as {
    p_cal?: number;
    interval_lo?: number;
    interval_hi?: number;
    bin_n?: number;
  };
  const confidence = stages.evidence_confidence as {
    score?: number;
    components?: Record<string, number>;
  };
  const policy = stages.policy as unknown[];
  const graph = stages.graph as { nodes: never[]; edges: never[] };
  const provenance = stages.provenance as never[];
  const conflicts = stages.conflicts as never[];
  const missing = stages.missing as { attribute?: string }[];

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-center gap-3">
        <div>
          <p className="font-mono text-xs text-muted">{trace.trace_id}</p>
          <h1 className="font-display text-3xl font-semibold tracking-tight">{trace.application_id}</h1>
        </div>
        <DecisionBadge label={String(decision?.label ?? "")} />
        <span className="text-sm text-muted">params {trace.params_version}</span>
        <div className="ml-auto flex flex-wrap gap-2">
          <Button
            variant="primary"
            busy={exporting === "excel"}
            onClick={() => {
              if (!detail.data) return;
              setExporting("excel");
              try {
                exportReportsToExcel([buildDecisionReport(detail.data)]);
              } finally {
                setExporting(null);
              }
            }}
          >
            Export Excel
          </Button>
          <Button
            variant="primary"
            busy={exporting === "pdf"}
            onClick={() => {
              if (!detail.data) return;
              setExporting("pdf");
              try {
                exportReportsToPdf([buildDecisionReport(detail.data)]);
              } finally {
                setExporting(null);
              }
            }}
          >
            Export PDF
          </Button>
        </div>
      </header>

      <Tabs items={TABS} active={tab} onChange={setTab} />

      <TabPanel when="summary" active={tab}>
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="Calibrated probability">
            <ProbabilityBar calibration={calibration} />
          </Card>
          <Card title="Evidence confidence">
            <ConfidenceBreakdown confidence={confidence} />
          </Card>
          <Card
            title="Explanation"
            action={
              explanation?.validated === false ? <Badge tone="refer">not validated</Badge> : null
            }
          >
            <p className="text-sm leading-relaxed">{explanation?.text ?? "No explanation."}</p>
          </Card>
          <Card title="Reasons">
            <ReasonsList reasons={decision?.reasons as never[]} />
          </Card>
          <Card title="Policy" className="lg:col-span-2">
            <PolicyList rules={policy as never[]} />
          </Card>
        </div>
      </TabPanel>

      <TabPanel when="graph" active={tab}>
        <Card title="Evidence graph">
          <EvidenceGraph
            graph={graph}
            provenance={provenance}
            conflicts={conflicts}
            missing={missing}
          />
        </Card>
      </TabPanel>

      <TabPanel when="trace" active={tab}>
        <Card title="Trace timeline">
          <TraceTimeline
            detail={{
              trace: { stages },
              outcome,
              attribution,
              verification,
            }}
          />
        </Card>
      </TabPanel>

      <TabPanel when="counterfactuals" active={tab}>
        <Card title="Counterfactuals">
          {counterfactuals.isLoading ? (
            <PageSkeleton />
          ) : counterfactuals.error ? (
            <ErrorState
              message={
                counterfactuals.error instanceof Error
                  ? counterfactuals.error.message
                  : "Failed"
              }
              onRetry={() => counterfactuals.mutate()}
            />
          ) : counterfactuals.data ? (
            <CounterfactualList data={counterfactuals.data} />
          ) : null}
        </Card>
      </TabPanel>

      <TabPanel when="replay" active={tab}>
        <Card title="Replay and integrity">
          <ReplayPanel
            traceId={trace.trace_id}
            integrity={trace.integrity as { seq?: number; prev_hash?: string; hash?: string }}
          />
        </Card>
      </TabPanel>
    </div>
  );
}
