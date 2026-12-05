import { Badge } from "@/components/ui/Badge";
import { formatNumber } from "@/lib/format";

type Rule = {
  rule_id?: string;
  status?: string;
  feature?: string | null;
  threshold?: number | null;
  value?: number | null;
  observed?: number | null;
  hard?: boolean | null;
};

export function PolicyList({ rules }: { rules: Rule[] | null | undefined }) {
  if (!rules?.length) return <p className="text-sm text-muted">No policy results.</p>;
  return (
    <ul className="space-y-2">
      {rules.map((rule) => {
        const tone =
          rule.status === "pass" ? "approve" : rule.status === "fail" ? "reject" : "muted";
        const observed = rule.value ?? rule.observed;
        return (
          <li
            key={rule.rule_id}
            className="flex flex-wrap items-center justify-between gap-2 rounded border border-border bg-background px-3 py-2 text-sm"
          >
            <div>
              <p className="font-medium">
                {rule.rule_id}
                {rule.hard ? (
                  <span className="ml-2 text-xs uppercase text-muted">hard</span>
                ) : (
                  <span className="ml-2 text-xs uppercase text-muted">soft</span>
                )}
              </p>
              <p className="tabular text-xs text-muted">
                {rule.feature ?? "—"} · observed {formatNumber(observed ?? null)} · threshold{" "}
                {formatNumber(rule.threshold ?? null)}
              </p>
            </div>
            <Badge tone={tone}>{rule.status ?? "na"}</Badge>
          </li>
        );
      })}
    </ul>
  );
}
