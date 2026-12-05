"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { useAuditHead, useHealth } from "@/hooks/useApi";
import { USE_FIXTURES } from "@/lib/api";
import { shortenHash } from "@/lib/format";

const NAV = [
  { href: "/", label: "Overview" },
  { href: "/decisions", label: "Decisions" },
  { href: "/learning", label: "Learning" },
  { href: "/audit", label: "Audit" },
] as const;

export function Shell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const health = useHealth();
  const head = useAuditHead();

  return (
    <div className="flex min-h-screen flex-col">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex max-w-[1400px] items-center gap-8 px-6 py-3">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.2em] text-muted">TrustChain AI</p>
            <p className="text-sm font-semibold">Officer console</p>
          </div>
          <nav className="flex flex-wrap gap-1">
            {NAV.map((item) => {
              const active =
                item.href === "/"
                  ? pathname === "/"
                  : pathname === item.href || pathname.startsWith(`${item.href}/`);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`rounded-md px-3 py-1.5 text-sm ${
                    active ? "bg-surface-2 text-foreground" : "text-muted hover:text-foreground"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
          <div className="ml-auto flex items-center gap-3 text-xs text-muted">
            {USE_FIXTURES ? <span className="rounded border border-refer/40 px-2 py-0.5 text-refer">fixtures</span> : null}
            <span className="font-mono">{health.data?.env ?? "…"}</span>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1400px] flex-1 px-6 py-6">{children}</main>

      <footer className="border-t border-border bg-surface">
        <div className="mx-auto flex max-w-[1400px] flex-wrap items-center justify-between gap-3 px-6 py-3 text-xs text-muted">
          <p>Synthetic data only. Not a production underwriting system.</p>
          <p className="font-mono">
            head {shortenHash(head.data?.hash)} · seq {head.data?.seq ?? "—"}
          </p>
        </div>
      </footer>
    </div>
  );
}
