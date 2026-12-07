"use client";

import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";

/** Warm plate only: sand · brown · ink (+ two mixes). No rainbow. */
const FILLS = ["#F0E4E4", "#830000", "#000000", "#BC0202", "#C48A8A"] as const;

type ClassShare = {
  attribution_class?: string;
  share?: { value?: number | null; numerator?: number; denominator?: number };
};

type Slice = {
  name: string;
  label: string;
  value: number;
  pct: number;
  count: number | null;
  fill: string;
  hatched: boolean;
};

function prettyClass(name: string): string {
  return name
    .toLowerCase()
    .split("_")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

function PercentLabel({
  cx,
  cy,
  midAngle,
  innerRadius,
  outerRadius,
  percent,
}: {
  cx?: number;
  cy?: number;
  midAngle?: number;
  innerRadius?: number;
  outerRadius?: number;
  percent?: number;
}) {
  if (
    cx == null ||
    cy == null ||
    midAngle == null ||
    innerRadius == null ||
    outerRadius == null ||
    percent == null ||
    percent < 0.06
  ) {
    return null;
  }
  const radius = innerRadius + (outerRadius - innerRadius) * 0.52;
  const x = cx + radius * Math.cos((-midAngle * Math.PI) / 180);
  const y = cy + radius * Math.sin((-midAngle * Math.PI) / 180);
  const dark = percent > 0.2;
  return (
    <text
      x={x}
      y={y}
      fill={dark ? "#000000" : "#FFFFFF"}
      textAnchor="middle"
      dominantBaseline="central"
      className="text-[11px] font-bold"
    >
      {`${Math.round(percent * 100)}%`}
    </text>
  );
}

export function AttributionBreakdownChart({
  byClass,
}: {
  byClass: ClassShare[];
}) {
  const prepared = byClass
    .map((item, index) => {
      const value = item.share?.value ?? 0;
      const name = item.attribution_class ?? "unknown";
      return {
        name,
        label: prettyClass(name),
        value,
        pct: value,
        count: item.share?.numerator ?? null,
        fill: FILLS[index % FILLS.length],
        hatched: index === byClass.length - 1 || name.includes("UNRELIABLE"),
      } satisfies Slice;
    })
    .filter((item) => item.value > 0)
    .sort((a, b) => b.value - a.value)
    .map((item, index) => ({
      ...item,
      fill: FILLS[index % FILLS.length],
      hatched: index === 4 || item.hatched,
    }));

  if (!prepared.length) {
    return <p className="text-sm text-muted">No attribution shares to chart.</p>;
  }

  return (
    <div className="flex flex-wrap items-center justify-center gap-4 md:gap-6">
      <ul className="order-2 w-full max-w-xs space-y-3 md:order-1 md:w-auto">
        {prepared.map((slice) => (
          <li key={slice.name} className="flex items-start gap-3">
            <span
              className="mt-1.5 h-3 w-3 shrink-0 rounded-sm border border-border"
              style={{
                backgroundColor: slice.hatched ? "transparent" : slice.fill,
                backgroundImage: slice.hatched
                  ? `repeating-linear-gradient(135deg, ${slice.fill}, ${slice.fill} 1px, transparent 1px, transparent 4px)`
                  : undefined,
              }}
              aria-hidden
            />
            <div className="min-w-0">
              <p className="text-sm font-bold text-foreground">{slice.label}</p>
              <p className="text-xs text-muted">
                {Math.round(slice.pct * 100)}%
                {slice.count != null ? ` · ${slice.count} misses` : null}
              </p>
            </div>
          </li>
        ))}
      </ul>

      <div className="order-1 h-64 w-64 shrink-0 md:order-2">
        <ResponsiveContainer>
          <PieChart>
            <defs>
              <pattern
                id="attr-hatch"
                width="6"
                height="6"
                patternUnits="userSpaceOnUse"
                patternTransform="rotate(45)"
              >
                <rect width="6" height="6" fill="#F0E4E4" />
                <line x1="0" y1="0" x2="0" y2="6" stroke="#830000" strokeWidth="2" />
              </pattern>
            </defs>
            <Pie
              data={prepared}
              dataKey="value"
              nameKey="label"
              cx="50%"
              cy="50%"
              innerRadius={58}
              outerRadius={96}
              paddingAngle={5}
              cornerRadius={8}
              stroke="#ffffff"
              strokeWidth={3}
              label={PercentLabel}
              labelLine={false}
            >
              {prepared.map((slice) => (
                <Cell
                  key={slice.name}
                  fill={slice.hatched ? "url(#attr-hatch)" : slice.fill}
                />
              ))}
            </Pie>
            <Tooltip
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null;
                const slice = payload[0]?.payload as Slice | undefined;
                if (!slice) return null;
                return (
                  <div className="rounded-[8px] border border-border bg-white px-3 py-2 shadow-sm">
                    <p className="text-sm font-bold text-foreground">
                      {slice.label}
                      <span className="text-muted"> · </span>
                      <span className="tabular text-foreground">
                        {Math.round(slice.pct * 100)}%
                      </span>
                    </p>
                    {slice.count != null ? (
                      <p className="mt-0.5 text-xs font-semibold text-muted">
                        {slice.count} misses
                      </p>
                    ) : null}
                  </div>
                );
              }}
            />
          </PieChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
