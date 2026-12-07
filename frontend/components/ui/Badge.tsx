import type { ReactNode } from "react";

const tones = {
  approve: "bg-approve/10 text-approve border-approve/25",
  refer: "bg-refer/10 text-refer border-refer/25",
  reject: "bg-reject/10 text-reject border-reject/25",
  muted: "bg-surface-2 text-muted border-border",
  info: "bg-accent/15 text-accent-ink border-accent/40",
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
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-bold ${tones[tone]} ${className}`}
    >
      {children}
    </span>
  );
}
