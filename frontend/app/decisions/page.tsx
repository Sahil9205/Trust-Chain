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
import { exportReportsToExcel } from "@/lib/export/excel";
import { fetchDecisionReports } from "@/lib/export/fetchReports";
import {
  fetchAllMatchingDecisionIds,
  fetchDecisionIdsInRange,
  resolveExportRange,
  type DecisionListFilters,
} from "@/lib/export/listIds";
import { exportReportsToPdf } from "@/lib/export/pdf";
import { formatProbability } from "@/lib/format";

type ExportKind = "excel" | "pdf";
type ExportScope = "selected" | "range" | "all";

const PAGE_SIZES = [50, 100, 200] as const;

export default function DecisionsPage() {
  const [label, setLabel] = useState("");
  const [conflict, setConflict] = useState("");
  const [lowConfidence, setLowConfidence] = useState("");
  const [q, setQ] = useState("");
  const [pageSize, setPageSize] = useState<(typeof PAGE_SIZES)[number]>(50);
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [rangeFrom, setRangeFrom] = useState("");
  const [rangeTo, setRangeTo] = useState("");
  const [jumpTo, setJumpTo] = useState("");
  const [exporting, setExporting] = useState<ExportKind | null>(null);
  const [exportScope, setExportScope] = useState<ExportScope | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [exportStatus, setExportStatus] = useState<string | null>(null);

  const filters: DecisionListFilters = useMemo(
    () => ({
      label: label || undefined,
      conflict: conflict === "" ? undefined : conflict === "true",
      low_confidence: lowConfidence === "" ? undefined : lowConfidence === "true",
      q: q || undefined,
    }),
    [label, conflict, lowConfidence, q],
  );

  const query = useMemo(
    () => ({
      ...filters,
      limit: pageSize,
      offset,
    }),
    [filters, pageSize, offset],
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
  const pageIds = items.map((item) => item.trace_id);
  const allPageSelected = pageIds.length > 0 && pageIds.every((id) => selected.has(id));
  const selectedCount = selected.size;
  const busy = exporting != null;

  function toggleOne(traceId: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(traceId)) next.delete(traceId);
      else next.add(traceId);
      return next;
    });
  }

  function togglePage() {
    setSelected((prev) => {
      const next = new Set(prev);
      if (allPageSelected) {
        for (const id of pageIds) next.delete(id);
      } else {
        for (const id of pageIds) next.add(id);
      }
      return next;
    });
  }

  async function exportTraceIds(kind: ExportKind, scope: ExportScope, traceIds: string[], note: string) {
    if (!traceIds.length) throw new Error("Nothing to export for that selection.");
    setExportStatus(`${note} · loading ${traceIds.length} full reports…`);
    const reports = await fetchDecisionReports(traceIds);
    if (kind === "excel") exportReportsToExcel(reports);
    else exportReportsToPdf(reports);
    setExportStatus(`Exported ${reports.length} decision${reports.length === 1 ? "" : "s"}.`);
    setExportScope(scope);
  }

  async function runExport(kind: ExportKind, scope: ExportScope) {
    setExportError(null);
    setExportStatus(null);
    setExporting(kind);
    setExportScope(scope);
    try {
      if (scope === "selected") {
        await exportTraceIds(kind, scope, [...selected], "Selected rows");
        return;
      }
      if (scope === "all") {
        setExportStatus("Collecting every matching decision…");
        const { traceIds, total: matchTotal } = await fetchAllMatchingDecisionIds(filters);
        await exportTraceIds(kind, scope, traceIds, `All ${matchTotal} matching`);
        return;
      }
      const { from, to } = resolveExportRange(rangeFrom, rangeTo, total);
      setExportStatus(`Collecting rows ${from}–${to}…`);
      const { traceIds } = await fetchDecisionIdsInRange(filters, from, to);
      await exportTraceIds(kind, scope, traceIds, `Rows ${from}–${to}`);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "Export failed");
      setExportStatus(null);
    } finally {
      setExporting(null);
    }
  }

  function goToRow() {
    setExportError(null);
    try {
      const { from } = resolveExportRange(jumpTo, jumpTo, total || 1);
      const nextOffset = Math.floor((from - 1) / pageSize) * pageSize;
      setOffset(nextOffset);
      setExportStatus(`Showing page that includes row ${from}.`);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "Invalid row");
    }
  }

  const inputClass =
    "mt-1 w-full rounded-[var(--radius)] border border-border bg-white px-3 py-2 text-sm font-semibold text-foreground focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent";

  return (
    <div className="space-y-8">
      <header>
        <h1 className="font-display text-3xl font-semibold tracking-tight">Decisions</h1>
        <p className="mt-2 text-sm text-muted">
          Filter the list, then export selected rows, a row range (e.g. 350–390), or every match —
          without paging fifty at a time.
        </p>
      </header>

      <Card>
        <div className="mb-4 grid gap-3 md:grid-cols-4">
          <label className="text-sm font-bold text-foreground">
            Search
            <input
              value={q}
              onChange={(e) => {
                setOffset(0);
                setQ(e.target.value);
              }}
              className={inputClass}
              placeholder="application or trace id"
            />
          </label>
          <label className="text-sm font-bold text-foreground">
            Label
            <select
              value={label}
              onChange={(e) => {
                setOffset(0);
                setLabel(e.target.value);
              }}
              className={inputClass}
            >
              <option value="">Any</option>
              <option value="APPROVE">Approve</option>
              <option value="REFER_TO_HUMAN">Refer</option>
              <option value="REJECT">Reject</option>
            </select>
          </label>
          <label className="text-sm font-bold text-foreground">
            Conflict
            <select
              value={conflict}
              onChange={(e) => {
                setOffset(0);
                setConflict(e.target.value);
              }}
              className={inputClass}
            >
              <option value="">Any</option>
              <option value="true">Has conflict</option>
              <option value="false">No conflict</option>
            </select>
          </label>
          <label className="text-sm font-bold text-foreground">
            Confidence
            <select
              value={lowConfidence}
              onChange={(e) => {
                setOffset(0);
                setLowConfidence(e.target.value);
              }}
              className={inputClass}
            >
              <option value="">Any</option>
              <option value="true">Low confidence</option>
              <option value="false">Not low</option>
            </select>
          </label>
        </div>

        <div className="mb-4 space-y-3 rounded-[var(--radius)] border border-border bg-surface-2 px-3 py-3">
          <div className="flex flex-wrap items-end gap-3">
            <label className="text-sm font-bold text-foreground">
              From row
              <input
                type="number"
                min={1}
                value={rangeFrom}
                onChange={(e) => setRangeFrom(e.target.value)}
                className={`${inputClass} w-28`}
                placeholder="350"
              />
            </label>
            <label className="text-sm font-bold text-foreground">
              To row
              <input
                type="number"
                min={1}
                value={rangeTo}
                onChange={(e) => setRangeTo(e.target.value)}
                className={`${inputClass} w-28`}
                placeholder="390"
              />
            </label>
            <p className="pb-2 text-xs text-muted">
              1-based position in the filtered list ({total} match
              {total === 1 ? "" : "es"}). Example: 350–390.
            </p>
            <div className="ml-auto flex flex-wrap gap-2">
              <Button
                variant="primary"
                disabled={busy || !rangeFrom || !rangeTo || total === 0}
                busy={exporting === "excel" && exportScope === "range"}
                onClick={() => runExport("excel", "range")}
              >
                Range → Excel
              </Button>
              <Button
                variant="primary"
                disabled={busy || !rangeFrom || !rangeTo || total === 0}
                busy={exporting === "pdf" && exportScope === "range"}
                onClick={() => runExport("pdf", "range")}
              >
                Range → PDF
              </Button>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3 border-t border-border pt-3">
            <p className="text-sm font-semibold text-foreground">
              {selectedCount ? `${selectedCount} checkbox selected` : "Or tick rows on this page"}
            </p>
            <div className="ml-auto flex flex-wrap gap-2">
              <Button disabled={!selectedCount || busy} onClick={() => setSelected(new Set())}>
                Clear ticks
              </Button>
              <Button
                disabled={!selectedCount || busy}
                busy={exporting === "excel" && exportScope === "selected"}
                onClick={() => runExport("excel", "selected")}
              >
                Selected → Excel
              </Button>
              <Button
                disabled={!selectedCount || busy}
                busy={exporting === "pdf" && exportScope === "selected"}
                onClick={() => runExport("pdf", "selected")}
              >
                Selected → PDF
              </Button>
              <Button
                variant="primary"
                disabled={busy || total === 0}
                busy={exporting === "excel" && exportScope === "all"}
                onClick={() => runExport("excel", "all")}
              >
                All matching → Excel
              </Button>
              <Button
                variant="primary"
                disabled={busy || total === 0}
                busy={exporting === "pdf" && exportScope === "all"}
                onClick={() => runExport("pdf", "all")}
              >
                All matching → PDF
              </Button>
            </div>
          </div>
        </div>

        {exportError ? (
          <p className="mb-3 text-sm font-semibold text-reject" role="alert">
            {exportError}
          </p>
        ) : null}
        {exportStatus ? (
          <p className="mb-3 text-sm font-semibold text-foreground" role="status">
            {exportStatus}
          </p>
        ) : null}

        {!items.length ? (
          <EmptyState title="No decisions match">Adjust filters or run a cohort.</EmptyState>
        ) : (
          <Table>
            <thead>
              <tr>
                <Th>
                  <input
                    type="checkbox"
                    checked={allPageSelected}
                    onChange={togglePage}
                    aria-label="Select all on this page"
                    className="h-4 w-4 accent-accent"
                  />
                </Th>
                <Th>#</Th>
                <Th>Application</Th>
                <Th>Label</Th>
                <Th>p_cal</Th>
                <Th>Confidence</Th>
                <Th>Flags</Th>
                <Th>Params</Th>
              </tr>
            </thead>
            <tbody>
              {items.map((item, index) => (
                <tr key={item.trace_id}>
                  <Td>
                    <input
                      type="checkbox"
                      checked={selected.has(item.trace_id)}
                      onChange={() => toggleOne(item.trace_id)}
                      aria-label={`Select ${item.application_id}`}
                      className="h-4 w-4 accent-accent"
                    />
                  </Td>
                  <Td className="tabular text-muted">{offset + index + 1}</Td>
                  <Td>
                    <Link
                      className="font-mono font-bold text-accent-ink hover:underline"
                      href={`/decisions/${item.trace_id}`}
                    >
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

        <div className="mt-4 flex flex-wrap items-center gap-3 text-sm text-muted">
          <span className="tabular">
            {total} total · showing {total === 0 ? 0 : offset + 1}–
            {Math.min(offset + pageSize, total)}
          </span>
          <label className="flex items-center gap-2 font-semibold text-foreground">
            Page size
            <select
              value={pageSize}
              onChange={(e) => {
                setOffset(0);
                setPageSize(Number(e.target.value) as (typeof PAGE_SIZES)[number]);
              }}
              className="rounded-[var(--radius)] border border-border bg-white px-2 py-1 text-sm"
            >
              {PAGE_SIZES.map((size) => (
                <option key={size} value={size}>
                  {size}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-2 font-semibold text-foreground">
            Go to row
            <input
              type="number"
              min={1}
              value={jumpTo}
              onChange={(e) => setJumpTo(e.target.value)}
              className="w-24 rounded-[var(--radius)] border border-border bg-white px-2 py-1 text-sm"
              placeholder="350"
            />
          </label>
          <Button disabled={!jumpTo || total === 0} onClick={goToRow}>
            Jump
          </Button>
          <div className="ml-auto flex gap-2">
            <Button
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - pageSize))}
            >
              Previous
            </Button>
            <Button
              disabled={offset + pageSize >= total}
              onClick={() => setOffset(offset + pageSize)}
            >
              Next
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
}
