"use client";

import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

type Point = {
  outcomes?: number;
  ece?: number | { point?: number; ci_lo?: number; ci_hi?: number };
  brier?: number | { point?: number; ci_lo?: number; ci_hi?: number };
};

function metric(value: Point["ece"]): { point: number | null; lo: number | null; hi: number | null } {
  if (value == null) return { point: null, lo: null, hi: null };
  if (typeof value === "number") return { point: value, lo: value, hi: value };
  return { point: value.point ?? null, lo: value.ci_lo ?? null, hi: value.ci_hi ?? null };
}

export function LearningCurve({ points }: { points: Point[] }) {
  const data = points.map((point) => {
    const ece = metric(point.ece);
    const brier = metric(point.brier);
    return {
      outcomes: point.outcomes ?? 0,
      ece: ece.point,
      eceLo: ece.lo,
      eceHi: ece.hi,
      brier: brier.point,
      brierLo: brier.lo,
      brierHi: brier.hi,
    };
  });

  return (
    <div className="h-72 w-full">
      <ResponsiveContainer>
        <ComposedChart data={data}>
          <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
          <XAxis dataKey="outcomes" tick={{ fill: "var(--muted)", fontSize: 11 }} />
          <YAxis tick={{ fill: "var(--muted)", fontSize: 11 }} />
          <Tooltip contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)" }} />
          <Legend />
          <Area dataKey="eceHi" stroke="none" fill="var(--accent)" fillOpacity={0.18} name="ECE band" />
          <Area dataKey="eceLo" stroke="none" fill="var(--background)" fillOpacity={1} legendType="none" />
          <Line type="monotone" dataKey="ece" stroke="var(--accent-ink)" name="ECE" />
          <Line type="monotone" dataKey="brier" stroke="var(--reject)" name="Brier" />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
