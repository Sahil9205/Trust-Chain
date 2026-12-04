"use client";

import { useEffect, useState } from "react";

import { API_URL, getHealth, type Health } from "@/lib/api";

type State =
  | { kind: "loading" }
  | { kind: "ok"; health: Health }
  | { kind: "error"; message: string };

export function HealthStatus() {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    getHealth(controller.signal)
      .then((health) => setState({ kind: "ok", health }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        const message = error instanceof Error ? error.message : "Unknown error.";
        setState({ kind: "error", message });
      });
    return () => controller.abort();
  }, [attempt]);

  const retry = () => {
    setState({ kind: "loading" });
    setAttempt((n) => n + 1);
  };

  return (
    <section
      aria-live="polite"
      className="rounded-lg border border-border bg-surface p-5"
    >
      <div className="flex items-center justify-between gap-4">
        <h2 className="text-sm font-medium">API connection</h2>
        <code className="font-mono text-xs text-muted">{API_URL}</code>
      </div>

      {state.kind === "loading" && (
        <p className="mt-4 flex items-center gap-2 text-sm text-muted">
          <span className="size-2 animate-pulse rounded-full bg-muted" aria-hidden />
          Checking the API…
        </p>
      )}

      {state.kind === "ok" && (
        <>
          <p className="mt-4 flex items-center gap-2 text-sm">
            <span className="size-2 rounded-full bg-ok" aria-hidden />
            API reachable
          </p>
          <dl className="mt-4 grid grid-cols-3 gap-4 border-t border-border pt-4 text-sm">
            <Field label="Version" value={state.health.version} />
            <Field label="Environment" value={state.health.env} />
            <Field label="LLM provider" value={state.health.llm_provider} />
          </dl>
        </>
      )}

      {state.kind === "error" && (
        <div className="mt-4">
          <p className="flex items-center gap-2 text-sm">
            <span className="size-2 rounded-full bg-bad" aria-hidden />
            API not reachable
          </p>
          <p className="mt-2 text-sm text-muted">{state.message}</p>
          <button
            type="button"
            onClick={retry}
            className="mt-4 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-background"
          >
            Retry
          </button>
        </div>
      )}
    </section>
  );
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="mt-1 font-mono">{value}</dd>
    </div>
  );
}
