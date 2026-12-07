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

type Bin = {
  mean_predicted?: number;
  mean_observed?: number;
  predicted_mean?: number;
  observed_rate?: number;
};

export function ReliabilityDiagram({
  v0,
  v1,
}: {
  v0: Bin[];
  v1: Bin[];
}) {
  const n = Math.max(v0.length, v1.length);
  const data = Array.from({ length: n }, (_, i) => {
    const a = v0[i] ?? {};
    const b = v1[i] ?? {};
    const x = a.mean_predicted ?? a.predicted_mean ?? b.mean_predicted ?? b.predicted_mean ?? i / 10;
    return {
      x,
      diagonal: x,
      v0: a.mean_observed ?? a.observed_rate ?? null,
      v1: b.mean_observed ?? b.observed_rate ?? null,
    };
  });

  return (
    <div className="h-72 w-full">
      <ResponsiveContainer>
        <LineChart data={data}>
          <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
          <XAxis dataKey="x" tick={{ fill: "var(--muted)", fontSize: 11 }} />
          <YAxis tick={{ fill: "var(--muted)", fontSize: 11 }} domain={[0, 1]} />
          <Tooltip contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)" }} />
          <Legend />
          <Line type="linear" dataKey="diagonal" stroke="var(--muted)" dot={false} name="diagonal" />
          <Line type="monotone" dataKey="v0" stroke="var(--foreground)" name="v0" />
          <Line type="monotone" dataKey="v1" stroke="var(--accent-ink)" name="v1" />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
