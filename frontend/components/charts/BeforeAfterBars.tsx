"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

export function BeforeAfterBars({
  rows,
}: {
  rows: { metric: string; v0: number | null; v1: number | null }[];
}) {
  return (
    <div className="h-64 w-full">
      <ResponsiveContainer>
        <BarChart data={rows}>
          <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
          <XAxis dataKey="metric" tick={{ fill: "var(--muted)", fontSize: 11 }} />
          <YAxis tick={{ fill: "var(--muted)", fontSize: 11 }} />
          <Tooltip contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)" }} />
          <Legend />
          <Bar dataKey="v0" fill="var(--foreground)" name="v0" fillOpacity={0.75} />
          <Bar dataKey="v1" fill="var(--accent)" name="v1" />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
