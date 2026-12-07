"use client";

import { AttributionBreakdownChart } from "@/components/charts/AttributionBreakdown";
import { BeforeAfterBars } from "@/components/charts/BeforeAfterBars";
import { LearningCurve } from "@/components/charts/LearningCurve";
import { ReliabilityDiagram } from "@/components/charts/ReliabilityDiagram";
import { SourceReliabilityHistory } from "@/components/charts/SourceReliabilityHistory";
import { WowPair } from "@/components/learning/WowPair";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { PageSkeleton } from "@/components/ui/Skeleton";
import { Table, Td, Th } from "@/components/ui/Table";
import {
  useAttribution,
  useLearningCurve,
  useMetricsCalibration,
  useMetricsSummary,
  useSourcesReliability,
} from "@/hooks/useApi";
import { formatProbability } from "@/lib/format";

export default function LearningPage() {
  const summary = useMetricsSummary();
  const cal0 = useMetricsCalibration("v0");
  const cal1 = useMetricsCalibration("v1");
  const curve = useLearningCurve();
  const attribution = useAttribution();
  const sources = useSourcesReliability();

  if (summary.isLoading) return <PageSkeleton />;
  if (summary.error) {
    return (
      <ErrorState
        message={
          summary.error instanceof Error
            ? summary.error.message
            : "No experiment result. Run the experiment command first."
        }
        onRetry={() => summary.mutate()}
      />
    );
  }

  const data = summary.data as Record<string, unknown>;
  const hMetrics = (data.h_metrics ?? {}) as Record<string, Record<string, unknown>>;
  const hDiffs = (data.h_diffs ?? {}) as Record<
    string,
    Record<string, { point?: number; ci_lo?: number; ci_hi?: number; excludes_zero?: boolean }>
  >;
  const v0 = hMetrics.v0 ?? {};
  const v1 = hMetrics.v1 ?? {};
  const diff = hDiffs.v1 ?? {};
  const wow = data.wow_pair as Record<string, unknown> | undefined;
  const cohorts = (data.cohorts ?? {}) as Record<string, { size?: number }>;

  const eceDiff = diff.ece;
  const brierDiff = diff.brier;

  const ablationRows = ["v0", "calibration_only", "reliability_only", "v1"].map((name) => {
    const metrics = hMetrics[name] ?? {};
    return {
      name,
      ece: num(metrics.ece),
      brier: num(metrics.brier),
    };
  });

  const bins0 = ((cal0.data as { bins?: unknown[] } | undefined)?.bins ?? []) as never[];
  const bins1 = ((cal1.data as { bins?: unknown[] } | undefined)?.bins ?? []) as never[];
  const curvePoints = ((curve.data as { points?: unknown[] } | undefined)?.points ?? []) as never[];
  const byClass =
    ((attribution.data as { by_class?: unknown[] } | undefined)?.by_class ?? []) as never[];

  return (
    <div className="space-y-6">
      <header>
        <h1 className="font-display text-3xl font-semibold tracking-tight">Learning</h1>
        <p className="mt-1 text-sm text-muted">
          Held-out cohort H, n={cohorts.H?.size ?? "—"}, shadow-mode learning, synthetic data.
        </p>
      </header>

      <Card title="v0 against v1">
        <div className="grid gap-4 md:grid-cols-2">
          <DiffBlock
            title="ECE"
            v0={num(v0.ece)}
            v1={num(v1.ece)}
            diff={eceDiff}
          />
          <DiffBlock
            title="Brier"
            v0={num(v0.brier)}
            v1={num(v1.brier)}
            diff={brierDiff}
          />
        </div>
        <div className="mt-4">
          <BeforeAfterBars
            rows={[
              { metric: "ECE", v0: num(v0.ece), v1: num(v1.ece) },
              { metric: "Brier", v0: num(v0.brier), v1: num(v1.brier) },
            ]}
          />
        </div>
      </Card>

      <Card title="Reliability diagram">
        {cal0.isLoading || cal1.isLoading ? (
          <PageSkeleton />
        ) : (
          <ReliabilityDiagram v0={bins0} v1={bins1} />
        )}
      </Card>

      <Card title="Learning curve">
        {curve.isLoading ? <PageSkeleton /> : <LearningCurve points={curvePoints} />}
      </Card>

      <Card title="Ablation">
        <Table>
          <thead>
            <tr>
              <Th>Variant</Th>
              <Th>ECE</Th>
              <Th>Brier</Th>
            </tr>
          </thead>
          <tbody>
            {ablationRows.map((row) => (
              <tr key={row.name}>
                <Td className="font-mono text-xs">{row.name}</Td>
                <Td className="tabular">{formatProbability(row.ece)}</Td>
                <Td className="tabular">{formatProbability(row.brier)}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </Card>

      <Card title="Attribution">
        {attribution.isLoading ? (
          <PageSkeleton />
        ) : byClass.length ? (
          <AttributionBreakdownChart byClass={byClass} />
        ) : (
          <EmptyState title="No attribution breakdown" />
        )}
      </Card>

      <Card title="Source reliability by version">
        {sources.isLoading ? (
          <PageSkeleton />
        ) : Array.isArray(sources.data) ? (
          <SourceReliabilityHistory series={sources.data as never[]} />
        ) : (
          <EmptyState title="No reliability history" />
        )}
      </Card>

      <WowPair search={wow as never} />
    </div>
  );
}

function DiffBlock({
  title,
  v0,
  v1,
  diff,
}: {
  title: string;
  v0: number | null;
  v1: number | null;
  diff?: { point?: number; ci_lo?: number; ci_hi?: number; excludes_zero?: boolean };
}) {
  return (
    <div className="rounded border border-border bg-background p-3 text-sm">
      <p className="text-sm text-muted">{title}</p>
      <p className="tabular mt-2 text-lg">
        {formatProbability(v0)} → {formatProbability(v1)}
      </p>
      <p className="tabular mt-2 text-muted">
        Δ {formatProbability(diff?.point ?? null)} [{" "}
        {formatProbability(diff?.ci_lo ?? null)}, {formatProbability(diff?.ci_hi ?? null)} ]
      </p>
      <p className="mt-2 text-xs">
        {diff?.excludes_zero
          ? "The 95% interval excludes zero."
          : "The 95% interval includes zero (no clear change)."}
      </p>
    </div>
  );
}

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}
