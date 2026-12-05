"use client";

import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";

const COLORS = [
  "var(--muted)",
  "var(--info)",
  "var(--refer)",
  "var(--reject)",
  "var(--approve)",
];

type ClassShare = {
  attribution_class?: string;
  share?: { value?: number | null; numerator?: number; denominator?: number };
};

export function AttributionBreakdownChart({
  byClass,
}: {
  byClass: ClassShare[];
}) {
  const data = byClass.map((item) => ({
    name: item.attribution_class ?? "unknown",
    value: item.share?.value ?? 0,
  }));

  return (
    <div className="h-72 w-full">
      <ResponsiveContainer>
        <PieChart>
          <Pie data={data} dataKey="value" nameKey="name" outerRadius={100} label>
            {data.map((entry, index) => (
              <Cell
                key={entry.name}
                fill={
                  entry.name === "IRREDUCIBLE_RISK"
                    ? "var(--muted)"
                    : COLORS[index % COLORS.length]
                }
              />
            ))}
          </Pie>
          <Tooltip contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)" }} />
        </PieChart>
      </ResponsiveContainer>
    </div>
  );
}
