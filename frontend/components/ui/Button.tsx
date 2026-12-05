"use client";

import type { ButtonHTMLAttributes } from "react";

const variants = {
  primary: "bg-info/20 text-foreground border-info/40 hover:bg-info/30",
  ghost: "bg-transparent text-foreground border-border hover:bg-surface-2",
  danger: "bg-reject/15 text-reject border-reject/40 hover:bg-reject/25",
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
      className={`inline-flex items-center justify-center gap-2 rounded-md border px-3 py-1.5 text-sm transition disabled:opacity-50 ${variants[variant]} ${className}`}
      {...rest}
    >
      {busy ? "Working…" : children}
    </button>
  );
}
