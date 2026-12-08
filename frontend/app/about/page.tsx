import Link from "next/link";

import { Card } from "@/components/ui/Card";

const CONSOLE_SHOWS = [
  {
    title: "Overview",
    body: "Held-out metrics before and after learning, recent decisions, and the live audit head — so you can see whether the loop actually helped.",
  },
  {
    title: "Decisions",
    body: "Every application as a full trace: multi-source evidence, conflicts, policy gates, calibrated risk, label, and reasons. Select one or many rows and export a full report as Excel or PDF.",
  },
  {
    title: "Learning",
    body: "How source reliabilities and calibration move on the learning cohort, with attribution when misses happen — so updates are inspectable, not opaque.",
  },
  {
    title: "Audit",
    body: "The append-only, hash-chained event log: verify integrity, inspect the chain head, and run a tamper demo that proves breakage is detectable.",
  },
] as const;

const SOLVES = [
  {
    title: "Conflicting evidence",
    body: "Bureau, bank, employer, and notes rarely agree. TrustChain resolves conflicts with source reliability instead of picking a favourite file by hand.",
  },
  {
    title: "Opaque underwriting",
    body: "Officers and auditors get a replayable decision record — not a black-box score and a shrug.",
  },
  {
    title: "Unmeasured “improvement”",
    body: "Learning is scored only on a held-out cohort. If calibration or reliability updates hurt ECE or Brier, the console shows it honestly.",
  },
  {
    title: "Silent log edits",
    body: "Each event hashes the previous one. Changing history breaks the chain; verify fails instead of pretending nothing happened.",
  },
] as const;

const UNIQUE = [
  {
    title: "Deterministic engine decides",
    body: "An LLM may extract claims, flag text contradictions, or draft explanations. It never computes a probability, applies policy, or chooses APPROVE / REFER / REJECT.",
  },
  {
    title: "Every decision is a trace",
    body: "Evidence, provenance, conflicts, resolution, missing checks, policy, risk, calibration, confidence, and reasons stay attached to the outcome.",
  },
  {
    title: "Learning with a firewall",
    body: "Cohort L updates Beta reliabilities and an isotonic calibrator. Cohort H is never used for fitting or threshold tuning — evaluation stays honest.",
  },
  {
    title: "Runs offline by default",
    body: "Mock LLM, local SQLite audit store, synthetic cohorts. No API key and no internet required for a full demo.",
  },
] as const;

const TRUST = [
  {
    title: "Tamper-evident audit chain",
    body: "Append-only events linked by hashes. Integrity is machine-checked on the Audit page — not claimed in marketing copy.",
  },
  {
    title: "Replayable decisions",
    body: "The same inputs and policy pack produce the same label. Traces can be replayed from the log without inventing a new story.",
  },
  {
    title: "Measured, not asserted",
    body: "ECE, Brier, rates, and attribution come from experiment data. The UI never types a metric by hand.",
  },
  {
    title: "Clear limits",
    body: "All applicants are synthetic. The chain is tamper-evident, not a blockchain or a legal guarantee. Shadow-mode learning sees outcomes a live lender would not always see.",
  },
] as const;

export default function AboutPage() {
  return (
    <div className="space-y-8">
      <header className="max-w-3xl">
        <h1 className="font-display text-3xl font-semibold tracking-tight">About TrustChain</h1>
        <p className="mt-3 text-base leading-relaxed text-muted">
          TrustChain AI is a self-auditing decision engine for unsecured personal-loan
          underwriting. It collects multi-source evidence, resolves conflicts with source
          reliability, applies policy and a calibrated risk model, and stores a complete
          decision trace in a tamper-evident event log — then learns from outcomes and
          measures whether that learning helped.
        </p>
        <p className="mt-2 text-sm font-medium text-foreground/80">
          Synthetic data only. Not a production underwriting system.
        </p>
      </header>

      <Card title="What this console shows">
        <ul className="grid gap-5 sm:grid-cols-2">
          {CONSOLE_SHOWS.map((item) => (
            <li key={item.title}>
              <p className="text-sm font-semibold text-foreground">{item.title}</p>
              <p className="mt-1.5 text-sm leading-relaxed text-muted">{item.body}</p>
            </li>
          ))}
        </ul>
      </Card>

      <Card title="What it solves">
        <ul className="grid gap-5 sm:grid-cols-2">
          {SOLVES.map((item) => (
            <li key={item.title}>
              <p className="text-sm font-semibold text-foreground">{item.title}</p>
              <p className="mt-1.5 text-sm leading-relaxed text-muted">{item.body}</p>
            </li>
          ))}
        </ul>
      </Card>

      <Card title="What makes it distinct">
        <ul className="grid gap-5 sm:grid-cols-2">
          {UNIQUE.map((item) => (
            <li key={item.title}>
              <p className="text-sm font-semibold text-foreground">{item.title}</p>
              <p className="mt-1.5 text-sm leading-relaxed text-muted">{item.body}</p>
            </li>
          ))}
        </ul>
      </Card>

      <Card title="How it stays trustworthy">
        <ul className="grid gap-5 sm:grid-cols-2">
          {TRUST.map((item) => (
            <li key={item.title}>
              <p className="text-sm font-semibold text-foreground">{item.title}</p>
              <p className="mt-1.5 text-sm leading-relaxed text-muted">{item.body}</p>
            </li>
          ))}
        </ul>
      </Card>

      <p className="text-sm text-muted">
        For layers and the full data-flow pipeline, open{" "}
        <Link
          href="/architecture"
          className="font-semibold text-accent underline-offset-2 hover:underline"
        >
          Architecture
        </Link>
        . Start on the{" "}
        <Link href="/" className="font-semibold text-accent underline-offset-2 hover:underline">
          Overview
        </Link>{" "}
        for metrics, or{" "}
        <Link
          href="/decisions"
          className="font-semibold text-accent underline-offset-2 hover:underline"
        >
          Decisions
        </Link>{" "}
        to walk a single application end to end.
      </p>
    </div>
  );
}
