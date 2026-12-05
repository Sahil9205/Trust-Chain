import { DecisionBadge } from "@/components/decision/DecisionBadge";
import { Card } from "@/components/ui/Card";

type Case = {
  application_id?: string;
  old_label?: string;
  new_label?: string;
  outcome?: string;
  attribution?: { attribution_class?: string };
};

type Search = {
  pair?: { case_a?: Case; case_b?: Case } | null;
  reason?: string | null;
  best_candidate?: unknown;
  counts?: Record<string, number>;
};

export function WowPair({ search }: { search: Search | null | undefined }) {
  if (!search) {
    return <Card title="Illustration pair">No wow-pair payload in the results file.</Card>;
  }

  if (!search.pair) {
    return (
      <Card title="Illustration pair">
        <p className="text-sm text-muted">None found.</p>
        {search.reason ? <p className="mt-2 text-sm">{search.reason}</p> : null}
      </Card>
    );
  }

  const { case_a: a, case_b: b } = search.pair;
  return (
    <Card title="Illustration pair">
      <p className="mb-4 text-sm text-muted">Demonstration only — not a causal claim.</p>
      <div className="grid gap-4 md:grid-cols-2">
        <CaseCard title="Case A" item={a} />
        <CaseCard title="Case B" item={b} />
      </div>
    </Card>
  );
}

function CaseCard({ title, item }: { title: string; item?: Case }) {
  if (!item) return <div className="rounded border border-border p-3 text-sm text-muted">Missing</div>;
  return (
    <div className="rounded border border-border bg-background p-3 text-sm">
      <p className="font-medium">{title}</p>
      <p className="mt-1 font-mono text-xs">{item.application_id}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        {item.old_label ? <DecisionBadge label={item.old_label} /> : null}
        {item.new_label ? <DecisionBadge label={item.new_label} /> : null}
      </div>
      <p className="mt-2 text-muted">Outcome: {item.outcome ?? "—"}</p>
      <p className="mt-1 text-muted">
        Attribution: {item.attribution?.attribution_class ?? "—"}
      </p>
    </div>
  );
}
