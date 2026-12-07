import { getDecision } from "@/lib/api";
import { buildDecisionReport, type DecisionReport } from "@/lib/export/report";

const DETAIL_BATCH = 20;

/** Load full traces for the selected ids and flatten into export reports. */
export async function fetchDecisionReports(traceIds: string[]): Promise<DecisionReport[]> {
  const unique = [...new Set(traceIds.filter(Boolean))];
  const reports: DecisionReport[] = [];
  for (let i = 0; i < unique.length; i += DETAIL_BATCH) {
    const chunk = unique.slice(i, i + DETAIL_BATCH);
    const details = await Promise.all(chunk.map((id) => getDecision(id)));
    for (const detail of details) reports.push(buildDecisionReport(detail));
  }
  return reports;
}
