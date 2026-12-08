import Link from "next/link";

import { ArchitectureFlowBoard } from "@/components/ArchitectureFlowBoard";
import { Card } from "@/components/ui/Card";

const LAYERS = [
  {
    title: "Officer console",
    tech: "Next.js",
    body: "Pages for overview, decisions, learning, audit, about, and this architecture view. Numbers come from the API — never typed into the UI.",
  },
  {
    title: "API + services",
    tech: "FastAPI",
    body: "HTTP entry points parse the request, call a service, return a response. Business logic does not live in route handlers.",
  },
  {
    title: "Deterministic engine",
    tech: "Python · LangGraph · pure functions",
    body: "Intake → provenance → graph → conflicts → resolve → missing → policy → risk → calibrate → confidence → decide. No clock, no random, no network inside the engine.",
  },
  {
    title: "Learning",
    tech: "Beta reliabilities · isotonic calibration",
    body: "Outcomes and audits update how much each source is trusted and how probabilities are calibrated. Held-out cohort H is never used for fitting.",
  },
  {
    title: "Audit store",
    tech: "SQLite · hash chain",
    body: "Append-only events. Each row hashes the previous one — tamper-evident, not a blockchain.",
  },
  {
    title: "LLM (optional)",
    tech: "Mock by default · Anthropic optional",
    body: "May extract claims from notes, judge text contradictions, and draft explanations. Never computes a probability, applies policy, or chooses the label.",
  },
] as const;

const FLOW = [
  {
    step: "1",
    title: "Application in",
    body: "Form fields (amount, tenor, rate, as-of) plus claims from sources: self-declared form, salary slip, ITR, employer, bureau — and optional free-text notes.",
    out: "Structured application + list of claims",
  },
  {
    step: "2",
    title: "Intake",
    body: "Compute the new EMI from principal, rate and tenor so policy and risk share one instalment figure.",
    out: "new_emi on the trace",
  },
  {
    step: "3",
    title: "Provenance",
    body: "Each claim gets an effective reliability from a Beta prior for (source type, attribute), with recency decay on bureau claims.",
    out: "Trust score per claim",
  },
  {
    step: "4–5",
    title: "Graph & conflicts",
    body: "Claims on the same attribute SUPPORT each other inside tolerance, or CONTRADICT outside it. Conflicts are recorded with margin and ambiguity.",
    out: "Evidence graph + conflict list",
  },
  {
    step: "6–7",
    title: "Resolve & missing",
    body: "Highest-reliability claim wins each attribute. Required verifications that never arrived become missing items with confidence penalties.",
    out: "One resolved value per attribute",
  },
  {
    step: "8",
    title: "Policy",
    body: "Hard and soft rules run on resolved values (EMI ratio, bureau floor, tenure, loan-to-income). A hard fail forces reject later.",
    out: "Pass / fail / n.a. per rule",
  },
  {
    step: "9–10",
    title: "Risk & calibration",
    body: "Logistic model outputs p_raw = P(repay). Calibration maps that to p_cal (identity in v0; isotonic after learning).",
    out: "p_raw, p_cal, interval",
  },
  {
    step: "11–12",
    title: "Confidence & decide",
    body: "Evidence confidence is separate from repayment probability. Label ladder: hard fail or low p_cal → REJECT; high p_cal + confidence + clean soft/ambiguity → APPROVE; else REFER.",
    out: "APPROVE / REFER_TO_HUMAN / REJECT + reasons",
  },
  {
    step: "13",
    title: "Explain, store, chain",
    body: "Optional LLM explanation (validated). Full trace appended as a DECISION_MADE event on the hash-chained audit log.",
    out: "Replayable trace + audit hash",
  },
  {
    step: "14",
    title: "Outcomes → learn → measure",
    body: "Repaid/defaulted outcomes, random audits, attribution of confident misses, then Beta + calibrator updates to v1. Score only on held-out H.",
    out: "New params + honest before/after metrics",
  },
] as const;

const ENDING = [
  {
    title: "A label you can defend",
    body: "APPROVE, REFER_TO_HUMAN, or REJECT with machine reasons that cite policy, probability, confidence, or ambiguity — not a bare score.",
  },
  {
    title: "A full decision report",
    body: "Applicant claims vs verified sources, resolution, conflicts, policy, and why-summary — viewable in the console or exported as Excel / PDF.",
  },
  {
    title: "An audit trail",
    body: "Hash-chained events you can verify. Replay recomputes the same decision from stored inputs and params.",
  },
  {
    title: "A measured learning loop",
    body: "Whether reliabilities and calibration helped is shown on held-out metrics. If learning hurt, the Overview says so.",
  },
] as const;

export default function ArchitecturePage() {
  return (
    <div className="space-y-8">
      <header className="max-w-3xl">
        <h1 className="font-display text-3xl font-semibold tracking-tight">Architecture</h1>
        <p className="mt-3 text-base leading-relaxed text-muted">
          How TrustChain is put together, how data moves from an application to a
          decision, and what you hold at the end. The engine decides; optional LLM
          steps only assist.
        </p>
        <p className="mt-2 text-sm font-medium text-foreground/80">
          Synthetic demo domain: unsecured personal loans. Same pipeline can host another
          policy pack.
        </p>
      </header>

      <Card title="System layers">
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {LAYERS.map((layer) => (
            <li
              key={layer.title}
              className="rounded-[var(--radius)] border border-border bg-surface-2/40 p-4"
            >
              <p className="text-sm font-semibold text-foreground">{layer.title}</p>
              <p className="mt-0.5 font-mono text-xs text-accent">{layer.tech}</p>
              <p className="mt-1.5 text-sm leading-relaxed text-muted">{layer.body}</p>
            </li>
          ))}
        </ul>
      </Card>

      <Card title="Data flow — start to finish">
        <ArchitectureFlowBoard tiles={FLOW} />
        <ol className="mt-6 space-y-0 border-t border-border">
          {FLOW.map((item, index) => (
            <li
              key={item.step}
              className={`grid gap-2 border-border py-5 md:grid-cols-[4.5rem_1fr_minmax(0,14rem)] md:gap-4 ${
                index < FLOW.length - 1 ? "border-b" : ""
              }`}
            >
              <p className="font-mono text-sm font-bold text-accent">{item.step}</p>
              <div>
                <p className="text-sm font-semibold text-foreground">{item.title}</p>
                <p className="mt-1.5 text-sm leading-relaxed text-muted">{item.body}</p>
              </div>
              <p className="rounded-[var(--radius)] border border-border bg-surface-2 px-3 py-2 text-xs leading-relaxed text-foreground md:self-start">
                <span className="font-semibold text-muted">You get: </span>
                {item.out}
              </p>
            </li>
          ))}
        </ol>
      </Card>

      <Card title="At the end of the pipeline — what we hold">
        <ul className="grid gap-3 sm:grid-cols-2">
          {ENDING.map((item) => (
            <li
              key={item.title}
              className="rounded-[var(--radius)] border border-border bg-surface-2/40 p-4"
            >
              <p className="text-sm font-semibold text-foreground">{item.title}</p>
              <p className="mt-1.5 text-sm leading-relaxed text-muted">{item.body}</p>
            </li>
          ))}
        </ul>
      </Card>

      <p className="text-sm text-muted">
        Product story lives on{" "}
        <Link href="/about" className="font-semibold text-accent underline-offset-2 hover:underline">
          About
        </Link>
        . Walk a live case on{" "}
        <Link
          href="/decisions"
          className="font-semibold text-accent underline-offset-2 hover:underline"
        >
          Decisions
        </Link>
        .
      </p>
    </div>
  );
}
