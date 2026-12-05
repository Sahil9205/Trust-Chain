"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

import { DecisionBadge } from "@/components/decision/DecisionBadge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { PageSkeleton } from "@/components/ui/Skeleton";
import { Table, Td, Th } from "@/components/ui/Table";
import { useDecisions } from "@/hooks/useApi";
import { formatProbability } from "@/lib/format";

const PAGE_SIZE = 50;

export default function DecisionsPage() {
  const [label, setLabel] = useState("");
  const [conflict, setConflict] = useState("");
  const [lowConfidence, setLowConfidence] = useState("");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);

  const query = useMemo(
    () => ({
      label: label || undefined,
      conflict: conflict === "" ? undefined : conflict === "true",
      low_confidence: lowConfidence === "" ? undefined : lowConfidence === "true",
      q: q || undefined,
      limit: PAGE_SIZE,
      offset,
    }),
    [label, conflict, lowConfidence, q, offset],
  );

  const { data, error, isLoading, mutate } = useDecisions(query);

  if (isLoading && !data) return <PageSkeleton />;
  if (error) {
    return (
      <ErrorState
        message={error instanceof Error ? error.message : "Failed to load decisions"}
        onRetry={() => mutate()}
      />
    );
  }

  const items = data?.items ?? [];
  const total = data?.total ?? 0;

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold">Decisions</h1>
        <p className="mt-1 text-sm text-muted">Search and filter stored decision traces.</p>
      </header>

      <Card>
        <div className="mb-4 grid gap-3 md:grid-cols-4">
          <label className="text-xs text-muted">
            Search
            <input
              value={q}
              onChange={(e) => {
                setOffset(0);
                setQ(e.target.value);
              }}
              className="mt-1 w-full rounded border border-border bg-background px-2 py-1.5 text-sm"
              placeholder="application or trace id"
            />
          </label>
          <label className="text-xs text-muted">
            Label
            <select
              value={label}
              onChange={(e) => {
                setOffset(0);
                setLabel(e.target.value);
              }}
              className="mt-1 w-full rounded border border-border bg-background px-2 py-1.5 text-sm"
            >
              <option value="">Any</option>
              <option value="APPROVE">Approve</option>
              <option value="REFER_TO_HUMAN">Refer</option>
              <option value="REJECT">Reject</option>
            </select>
          </label>
          <label className="text-xs text-muted">
            Conflict
            <select
              value={conflict}
              onChange={(e) => {
                setOffset(0);
                setConflict(e.target.value);
              }}
              className="mt-1 w-full rounded border border-border bg-background px-2 py-1.5 text-sm"
            >
              <option value="">Any</option>
              <option value="true">Has conflict</option>
              <option value="false">No conflict</option>
            </select>
          </label>
          <label className="text-xs text-muted">
            Confidence
            <select
              value={lowConfidence}
              onChange={(e) => {
                setOffset(0);
                setLowConfidence(e.target.value);
              }}
              className="mt-1 w-full rounded border border-border bg-background px-2 py-1.5 text-sm"
            >
              <option value="">Any</option>
              <option value="true">Low confidence</option>
              <option value="false">Not low</option>
            </select>
          </label>
        </div>

        {!items.length ? (
          <EmptyState title="No decisions match">Adjust filters or run a cohort.</EmptyState>
        ) : (
          <Table>
            <thead>
              <tr>
                <Th>Application</Th>
                <Th>Label</Th>
                <Th>p_cal</Th>
                <Th>Confidence</Th>
                <Th>Flags</Th>
                <Th>Params</Th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.trace_id}>
                  <Td>
                    <Link className="font-mono text-info hover:underline" href={`/decisions/${item.trace_id}`}>
                      {item.application_id}
                    </Link>
                  </Td>
                  <Td>
                    <DecisionBadge label={item.label} />
                  </Td>
                  <Td className="tabular">{formatProbability(item.p_cal)}</Td>
                  <Td className="tabular">{formatProbability(item.evidence_confidence)}</Td>
                  <Td className="text-xs text-muted">
                    {item.has_conflict ? "conflict " : ""}
                    {item.has_missing ? "missing" : ""}
                    {!item.has_conflict && !item.has_missing ? "—" : ""}
                  </Td>
                  <Td className="font-mono text-xs">{item.params_version}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}

        <div className="mt-4 flex items-center justify-between text-sm text-muted">
          <span className="tabular">
            {total} total · showing {offset + 1}–{Math.min(offset + PAGE_SIZE, total)}
          </span>
          <div className="flex gap-2">
            <Button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
              Previous
            </Button>
            <Button
              disabled={offset + PAGE_SIZE >= total}
              onClick={() => setOffset(offset + PAGE_SIZE)}
            >
              Next
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
}
