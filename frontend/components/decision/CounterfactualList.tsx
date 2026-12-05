import { Badge } from "@/components/ui/Badge";
import { DecisionBadge } from "@/components/decision/DecisionBadge";
import { formatLabel, formatNumber, formatProbability } from "@/lib/format";
import type { CounterfactualsResponse } from "@/lib/api";

export function CounterfactualList({ data }: { data: CounterfactualsResponse }) {
  const scenarios = data.scenarios ?? [];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="text-muted">Original</span>
        <DecisionBadge label={String(data.original?.label ?? "")} />
        <span className="tabular">p_cal {formatProbability(Number(data.original?.p_cal))}</span>
        {data.flipped ? (
          <Badge tone="approve">label flip found</Badge>
        ) : (
          <Badge tone="muted">no label flip</Badge>
        )}
      </div>
      <p className="text-sm text-muted">Smallest change that flips this decision</p>
      {scenarios.length === 0 ? (
        <p className="text-sm text-muted">No scenarios returned.</p>
      ) : (
        <ul className="space-y-2">
          {scenarios.map((scenario, index) => {
            const row = scenario as Record<string, unknown>;
            return (
              <li
                key={`${row.lever}-${index}`}
                className="grid gap-2 rounded border border-border bg-background px-3 py-2 text-sm md:grid-cols-[1.4fr_1fr_auto_auto]"
              >
                <div>
                  <p className="font-medium">{String(row.lever)}</p>
                  <p className="tabular text-xs text-muted">
                    {formatNumber(Number(row.from))} → {formatNumber(Number(row.to))}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <DecisionBadge label={String(row.new_decision)} />
                  <span className="tabular text-xs text-muted">
                    Δp {formatProbability(Number(row.delta_p))}
                  </span>
                </div>
                <span className="tabular text-xs text-muted">
                  {formatProbability(Number(row.new_p_cal))}
                </span>
                {row.hypothetical ? <Badge tone="info">hypothetical</Badge> : <Badge tone="muted">{formatLabel(String(row.kind ?? "actual"))}</Badge>}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
