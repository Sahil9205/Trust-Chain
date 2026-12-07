import { getDecisions, type DecisionListItem } from "@/lib/api";

const API_PAGE = 200;

export type DecisionListFilters = {
  label?: string;
  conflict?: boolean;
  low_confidence?: boolean;
  q?: string;
};

/** Parse 1-based inclusive range against a known total. */
export function resolveExportRange(
  fromRaw: string,
  toRaw: string,
  total: number,
): { from: number; to: number } {
  if (total < 1) throw new Error("No decisions match the current filters.");
  const from = Number.parseInt(fromRaw, 10);
  const to = Number.parseInt(toRaw, 10);
  if (!Number.isFinite(from) || !Number.isFinite(to)) {
    throw new Error("Enter whole numbers for From and To (for example 350 and 390).");
  }
  if (from < 1 || to < 1) throw new Error("From and To must be at least 1.");
  if (from > to) throw new Error("From must be less than or equal to To.");
  if (from > total) throw new Error(`From ${from} is past the ${total} matching decisions.`);
  return { from, to: Math.min(to, total) };
}

async function fetchPage(
  filters: DecisionListFilters,
  limit: number,
  offset: number,
): Promise<{ items: DecisionListItem[]; total: number }> {
  const page = await getDecisions({
    ...filters,
    limit,
    offset,
  });
  return { items: page.items, total: page.total };
}

/**
 * Load trace ids for a 1-based inclusive slice of the filtered list.
 * Pages the API (max 200) so the UI never depends on the table page size.
 */
export async function fetchDecisionIdsInRange(
  filters: DecisionListFilters,
  from1: number,
  to1: number,
): Promise<{ traceIds: string[]; total: number; from: number; to: number }> {
  const probe = await fetchPage(filters, 1, 0);
  const { from, to } = resolveExportRange(String(from1), String(to1), probe.total);
  const start = from - 1;
  const endExclusive = to;
  const traceIds: string[] = [];
  let offset = start;
  while (offset < endExclusive) {
    const limit = Math.min(API_PAGE, endExclusive - offset);
    const page = await fetchPage(filters, limit, offset);
    for (const item of page.items) traceIds.push(item.trace_id);
    if (!page.items.length) break;
    offset += page.items.length;
  }
  return { traceIds, total: probe.total, from, to };
}

/** Every matching decision under the active filters. */
export async function fetchAllMatchingDecisionIds(
  filters: DecisionListFilters,
): Promise<{ traceIds: string[]; total: number }> {
  const first = await fetchPage(filters, API_PAGE, 0);
  const traceIds = first.items.map((item) => item.trace_id);
  let offset = first.items.length;
  while (offset < first.total) {
    const page = await fetchPage(filters, API_PAGE, offset);
    for (const item of page.items) traceIds.push(item.trace_id);
    if (!page.items.length) break;
    offset += page.items.length;
  }
  return { traceIds, total: first.total };
}
