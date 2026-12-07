"use client";

import Link from "next/link";
import { useState } from "react";

import { DecisionBadge } from "@/components/decision/DecisionBadge";
import { BeforeAfterBars } from "@/components/charts/BeforeAfterBars";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { PageSkeleton } from "@/components/ui/Skeleton";
import { useAuditVerify, useDecisions, useMetricsSummary, useSourcesReliability } from "@/hooks/useApi";
import {
  postIngest,
  postLearn,
  postRunCohort,
  postSimulateCohort,
} from "@/lib/api";
import { formatPercent, formatProbability } from "@/lib/format";

type ActionState =
  | { kind: "idle" }
  | { kind: "busy"; label: string }
  | { kind: "done"; label: string; detail: string }
  | { kind: "error"; label: string; message: string };

export default function OverviewPage() {
  const summary = useMetricsSummary();
  const decisions = useDecisions({ limit: 8 });
  const audit = useAuditVerify();
  const reliability = useSourcesReliability();
  const [action, setAction] = useState<ActionState>({ kind: "idle" });

  async function runAction(label: string, fn: () => Promise<unknown>) {
    setAction({ kind: "busy", label });
    try {
      const result = await fn();
      setAction({ kind: "done", label, detail: JSON.stringify(result) });
      await Promise.all([summary.mutate(), decisions.mutate(), audit.mutate()]);
    } catch (error) {
      setAction({
        kind: "error",
        label,
        message: error instanceof Error ? error.message : "Action failed",
      });
    }
  }

  if (summary.isLoading && decisions.isLoading) return <PageSkeleton />;
  if (summary.error) {
    return (
      <ErrorState
        message={summary.error instanceof Error ? summary.error.message : "Failed to load metrics"}
        onRetry={() => summary.mutate()}
      />
    );
  }

  const data = summary.data as Record<string, unknown> | undefined;
  const hMetrics = (data?.h_metrics ?? {}) as Record<string, Record<string, unknown>>;
  const v0 = hMetrics.v0 ?? {};
  const v1 = hMetrics.v1 ?? {};
  const rates0 = (v0.rates ?? {}) as Record<string, { value?: number | null }>;
  const rates1 = (v1.rates ?? {}) as Record<string, { value?: number | null }>;

  const bars = [
    { metric: "ECE", v0: num(v0.ece), v1: num(v1.ece) },
    { metric: "Brier", v0: num(v0.brier), v1: num(v1.brier) },
  ];

  return (
    <div className="space-y-8">
      <header>
        <h1 className="font-display text-3xl font-semibold tracking-tight">Overview</h1>
        <p className="mt-2 max-w-2xl text-sm text-muted">
          Held-out metrics and the audit head for the current experiment.
        </p>
      </header>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Kpi title="ECE v0 → v1" value={`${formatProbability(num(v0.ece))} → ${formatProbability(num(v1.ece))}`} />
        <Kpi title="Brier v0 → v1" value={`${formatProbability(num(v0.brier))} → ${formatProbability(num(v1.brier))}`} />
        <Kpi title="Bad-approval rate (v1)" value={formatPercent(rates1.bad_approval?.value ?? rates0.bad_approval?.value)} />
        <Kpi title="Referral rate (v1)" value={formatPercent(rates1.referral?.value ?? rates0.referral?.value)} />
      </div>

      <div className="grid gap-4 lg:grid-cols-[1.2fr_1fr]">
        <Card title="Calibration before / after">
          {data ? <BeforeAfterBars rows={bars} /> : <EmptyState title="Run the experiment to populate metrics." />}
        </Card>
        <Card title="Pipeline actions">
          <div className="flex flex-wrap gap-2">
            <Button
              variant="primary"
              busy={action.kind === "busy" && action.label === "Generate cohort"}
              onClick={() =>
                runAction("Generate cohort", () =>
                  postSimulateCohort({ name: "L", n: 40, seed: 5023 }),
                )
              }
            >
              Generate cohort
            </Button>
            <Button
              busy={action.kind === "busy" && action.label === "Run decisions"}
              onClick={() => runAction("Run decisions", () => postRunCohort({ cohort: "L" }))}
            >
              Run decisions
            </Button>
            <Button
              busy={action.kind === "busy" && action.label === "Ingest outcomes"}
              onClick={() => runAction("Ingest outcomes", () => postIngest())}
            >
              Ingest outcomes
            </Button>
            <Button
              busy={action.kind === "busy" && action.label === "Learn"}
              onClick={() => runAction("Learn", () => postLearn())}
            >
              Learn
            </Button>
          </div>
          {action.kind === "done" ? (
            <p className="mt-3 text-sm text-ok">{action.label}: done</p>
          ) : null}
          {action.kind === "error" ? (
            <p className="mt-3 text-sm text-reject">
              {action.label}: {action.message}
            </p>
          ) : null}
          <dl className="mt-4 grid grid-cols-2 gap-3 text-sm">
            <div>
              <dt className="text-xs text-muted">Applications (listed)</dt>
              <dd className="tabular mt-1">{decisions.data?.total ?? "—"}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted">Audit chain</dt>
              <dd className="mt-1">{audit.data?.ok ? "ok" : audit.data ? "broken" : "—"}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted">Source series</dt>
              <dd className="tabular mt-1">{Array.isArray(reliability.data) ? reliability.data.length : "—"}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted">Approval share (v1)</dt>
              <dd className="tabular mt-1">{formatPercent(rates1.approval?.value)}</dd>
            </div>
          </dl>
        </Card>
      </div>

      <Card title="Recent decisions">
        {decisions.error ? (
          <ErrorState
            message={decisions.error instanceof Error ? decisions.error.message : "Failed"}
            onRetry={() => decisions.mutate()}
          />
        ) : !decisions.data?.items?.length ? (
          <EmptyState title="No decisions yet">
            Use Run decisions on a generated cohort, or open an application from the Decisions page.
          </EmptyState>
        ) : (
          <ul className="divide-y divide-border">
            {decisions.data.items.map((item) => (
              <li
                key={item.trace_id}
                className="flex flex-wrap items-center justify-between gap-3 py-2.5 text-sm"
              >
                <Link
                  className="font-mono font-bold text-accent-ink hover:underline"
                  href={`/decisions/${item.trace_id}`}
                >
                  {item.application_id}
                </Link>
                <DecisionBadge label={item.label} />
                <span className="tabular font-bold text-foreground">
                  {formatProbability(item.p_cal)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

function Kpi({ title, value }: { title: string; value: string }) {
  return (
    <Card>
      <p className="text-sm text-muted">{title}</p>
      <p className="tabular mt-3 text-2xl font-bold tracking-tight text-foreground">{value}</p>
      <div className="mt-4 h-1 w-10 rounded-full bg-sand" aria-hidden />
    </Card>
  );
}

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}
