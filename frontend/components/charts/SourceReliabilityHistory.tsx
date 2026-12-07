"use client";

import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

type Point = { version?: string; mean?: number };
type Series = {
  source_type?: string;
  attribute?: string;
  points?: Point[];
};

const LINE_STYLES = [
  { opacity: 1, dash: undefined },
  { opacity: 0.85, dash: "6 4" },
  { opacity: 0.7, dash: "2 3" },
  { opacity: 0.55, dash: "8 3 2 3" },
  { opacity: 1, dash: "10 5" },
  { opacity: 0.8, dash: "1 4" },
  { opacity: 0.65, dash: "4 2 1 2" },
  { opacity: 0.5, dash: "12 4" },
] as const;

function prettyPart(value: string): string {
  return value
    .toLowerCase()
    .split("_")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

function seriesLabel(source?: string, attribute?: string): string {
  const left = source ? prettyPart(source) : "Source";
  const right = attribute ? prettyPart(attribute) : "attribute";
  return `${left} · ${right}`;
}

export function SourceReliabilityHistory({ series }: { series: Series[] }) {
  const versions = Array.from(
    new Set(series.flatMap((item) => (item.points ?? []).map((p) => p.version ?? ""))),
  ).filter(Boolean);

  const rows = series.slice(0, 8).map((item, index) => ({
    key: `${item.source_type}:${item.attribute}`,
    label: seriesLabel(item.source_type, item.attribute),
    style: LINE_STYLES[index] ?? LINE_STYLES[0],
  }));

  const data = versions.map((version) => {
    const row: Record<string, string | number | null> = { version };
    for (const item of series) {
      const key = `${item.source_type}:${item.attribute}`;
      const point = (item.points ?? []).find((p) => p.version === version);
      row[key] = point?.mean ?? null;
    }
    return row;
  });

  return (
    <div className="space-y-5">
      <div className="h-72 w-full rounded-[var(--radius)] border border-border bg-white p-2">
        <ResponsiveContainer>
          <LineChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
            <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="version" tick={{ fill: "var(--muted)", fontSize: 11 }} />
            <YAxis domain={[0, 1]} tick={{ fill: "var(--muted)", fontSize: 11 }} width={36} />
            <Tooltip
              contentStyle={{
                background: "#ffffff",
                border: "1px solid var(--border)",
                borderRadius: 8,
                color: "var(--foreground)",
              }}
              labelStyle={{ fontWeight: 700 }}
              formatter={(value, name) => {
                const match = rows.find((row) => row.key === name);
                const num = typeof value === "number" ? value.toFixed(3) : String(value ?? "—");
                return [num, match?.label ?? String(name)];
              }}
            />
            {rows.map((row) => (
              <Line
                key={row.key}
                type="monotone"
                dataKey={row.key}
                name={row.key}
                stroke="var(--foreground)"
                strokeOpacity={row.style.opacity}
                strokeDasharray={row.style.dash}
                strokeWidth={2}
                dot={false}
                activeDot={{ r: 3, fill: "var(--foreground)" }}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>

      <ul className="grid gap-2 sm:grid-cols-2">
        {rows.map((row) => (
          <li
            key={row.key}
            className="flex items-center gap-3 rounded-[var(--radius)] border border-border bg-white px-3 py-2.5"
          >
            <svg width="28" height="10" viewBox="0 0 28 10" aria-hidden className="shrink-0">
              <line
                x1="0"
                y1="5"
                x2="28"
                y2="5"
                stroke="var(--foreground)"
                strokeWidth="2"
                strokeOpacity={row.style.opacity}
                strokeDasharray={row.style.dash}
              />
            </svg>
            <span className="text-sm font-semibold text-foreground">{row.label}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
