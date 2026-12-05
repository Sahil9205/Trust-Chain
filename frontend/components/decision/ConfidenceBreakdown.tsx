import { formatProbability } from "@/lib/format";

type Confidence = {
  score?: number;
  components?: Record<string, unknown> | null;
};

function flatten(components: Record<string, unknown>): { key: string; value: number }[] {
  const rows: { key: string; value: number }[] = [];
  for (const [key, value] of Object.entries(components)) {
    if (typeof value === "number") {
      rows.push({ key, value });
    } else if (value && typeof value === "object") {
      for (const [inner, innerValue] of Object.entries(value as Record<string, unknown>)) {
        if (typeof innerValue === "number") {
          rows.push({ key: `${key}.${inner}`, value: innerValue });
        }
      }
    }
  }
  return rows;
}

export function ConfidenceBreakdown({ confidence }: { confidence: Confidence | null | undefined }) {
  if (!confidence) return <p className="text-sm text-muted">No confidence score.</p>;
  const entries = flatten((confidence.components ?? {}) as Record<string, unknown>);

  return (
    <div>
      <p className="tabular text-2xl font-semibold">{formatProbability(confidence.score ?? null)}</p>
      {entries.length === 0 ? (
        <p className="mt-2 text-sm text-muted">No component breakdown.</p>
      ) : (
        <ul className="mt-3 max-h-56 space-y-2 overflow-auto">
          {entries.map((row) => (
            <li key={row.key} className="flex items-center justify-between gap-3 text-sm">
              <span className="text-muted">{row.key.replaceAll("_", " ")}</span>
              <span className="tabular">{formatProbability(row.value)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
