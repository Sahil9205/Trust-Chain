"use client";

import { useState } from "react";

export function JsonView({ value, label = "JSON" }: { value: unknown; label?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded border border-border bg-background">
      <button
        type="button"
        className="flex w-full items-center justify-between px-3 py-2 text-left text-xs text-muted hover:text-foreground"
        onClick={() => setOpen((v) => !v)}
      >
        <span>{label}</span>
        <span>{open ? "Hide" : "Show"}</span>
      </button>
      {open ? (
        <pre className="max-h-80 overflow-auto border-t border-border p-3 font-mono text-xs leading-relaxed text-muted">
          {JSON.stringify(value, null, 2)}
        </pre>
      ) : null}
    </div>
  );
}
