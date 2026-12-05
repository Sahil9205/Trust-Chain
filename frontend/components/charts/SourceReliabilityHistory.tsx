"use client";

import {
  CartesianGrid,
  Legend,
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

export function SourceReliabilityHistory({ series }: { series: Series[] }) {
  const versions = Array.from(
    new Set(series.flatMap((item) => (item.points ?? []).map((p) => p.version ?? ""))),
  ).filter(Boolean);

  const data = versions.map((version) => {
    const row: Record<string, string | number | null> = { version };
    for (const item of series) {
      const key = `${item.source_type}:${item.attribute}`;
      const point = (item.points ?? []).find((p) => p.version === version);
      row[key] = point?.mean ?? null;
    }
    return row;
  });

  const keys = series.map((item) => `${item.source_type}:${item.attribute}`);

  return (
    <div className="h-80 w-full">
      <ResponsiveContainer>
        <LineChart data={data}>
          <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
          <XAxis dataKey="version" tick={{ fill: "var(--muted)", fontSize: 11 }} />
          <YAxis domain={[0, 1]} tick={{ fill: "var(--muted)", fontSize: 11 }} />
          <Tooltip contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)" }} />
          <Legend />
          {keys.slice(0, 8).map((key, index) => (
            <Line
              key={key}
              type="monotone"
              dataKey={key}
              stroke={`hsl(${(index * 47) % 360} 70% 65%)`}
              dot
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
