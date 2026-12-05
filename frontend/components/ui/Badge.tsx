import type { ReactNode } from "react";

const tones = {
  approve: "bg-approve/15 text-approve border-approve/40",
  refer: "bg-refer/15 text-refer border-refer/40",
  reject: "bg-reject/15 text-reject border-reject/40",
  muted: "bg-surface-2 text-muted border-border",
  info: "bg-info/15 text-info border-info/40",
} as const;

export function Badge({
  tone = "muted",
  children,
  className = "",
}: {
  tone?: keyof typeof tones;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-medium ${tones[tone]} ${className}`}
    >
      {children}
    </span>
  );
}
