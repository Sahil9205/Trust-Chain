"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { HeaderPet } from "@/components/HeaderPet";
import { NetworkBackdrop } from "@/components/NetworkBackdrop";
import { useAuditHead } from "@/hooks/useApi";
import { USE_FIXTURES } from "@/lib/api";
import { shortenHash } from "@/lib/format";

const NAV = [
  { href: "/", label: "Overview" },
  { href: "/decisions", label: "Decisions" },
  { href: "/learning", label: "Learning" },
  { href: "/audit", label: "Audit" },
  { href: "/architecture", label: "Architecture" },
  { href: "/about", label: "About" },
] as const;

export function Shell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const head = useAuditHead();

  return (
    <div className="relative flex min-h-screen flex-col">
      <NetworkBackdrop />

      <header className="relative z-10 border-b border-border bg-white/85 backdrop-blur-sm">
        <div className="relative mx-auto flex max-w-[1400px] items-center gap-4 px-6 py-3">
          <div className="relative z-10 flex min-w-0 shrink-0 items-center gap-2">
            <Link
              href="/"
              className="min-w-0 rounded-[var(--radius)] transition-opacity hover:opacity-80 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >
              <p className="font-display text-lg font-semibold tracking-tight text-foreground">
                TrustChain
              </p>
              <p className="text-sm text-muted">Officer console</p>
            </Link>
            <HeaderPet kind="wave" />
          </div>
          <nav className="absolute left-1/2 z-10 flex -translate-x-1/2 flex-wrap items-center justify-center gap-1">
            {NAV.map((item) => {
              const active =
                item.href === "/"
                  ? pathname === "/"
                  : pathname === item.href || pathname.startsWith(`${item.href}/`);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`rounded-[var(--radius)] px-3 py-2 text-sm font-semibold transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent ${
                    active
                      ? "bg-accent text-white"
                      : "text-muted hover:bg-white/80 hover:text-foreground"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
            <HeaderPet kind="right" />
          </nav>
          <div className="relative z-10 ml-auto flex items-center gap-2">
            {USE_FIXTURES ? (
              <span className="rounded border border-refer/40 px-2 py-0.5 text-xs font-semibold text-refer">
                fixtures
              </span>
            ) : null}
          </div>
        </div>
      </header>

      <main className="relative z-10 mx-auto w-full max-w-[1400px] flex-1 px-6 py-8">
        {children}
      </main>

      <footer className="relative z-10 border-t border-border bg-white/85 backdrop-blur-sm">
        <div className="mx-auto flex max-w-[1400px] flex-wrap items-center justify-between gap-3 px-6 py-4 text-xs text-muted">
          <p>Synthetic data only. Not a production underwriting system.</p>
          <p className="font-mono font-medium text-foreground/80">
            <span className="inline-block h-1.5 w-1.5 rounded-full bg-accent align-middle" aria-hidden />{" "}
            head {shortenHash(head.data?.hash)} · seq {head.data?.seq ?? "—"}
          </p>
        </div>
      </footer>
    </div>
  );
}
