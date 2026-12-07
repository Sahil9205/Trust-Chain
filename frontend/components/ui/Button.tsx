"use client";

import type { ButtonHTMLAttributes } from "react";

const variants = {
  primary:
    "bg-foreground text-surface border-foreground hover:bg-foreground/90 focus-visible:outline-accent",
  ghost:
    "bg-surface text-foreground border-border hover:border-foreground/25 hover:bg-surface-2 focus-visible:outline-accent",
  danger:
    "bg-reject/10 text-reject border-reject/30 hover:bg-reject/15 focus-visible:outline-reject",
} as const;

type Props = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: keyof typeof variants;
  busy?: boolean;
};

export function Button({
  variant = "ghost",
  busy,
  className = "",
  disabled,
  children,
  ...rest
}: Props) {
  return (
    <button
      type="button"
      disabled={disabled || busy}
      className={`inline-flex h-9 items-center justify-center gap-2 rounded-[var(--radius)] border px-4 text-sm font-medium transition-colors disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 ${variants[variant]} ${className}`}
      {...rest}
    >
      {busy ? "Working…" : children}
    </button>
  );
}
