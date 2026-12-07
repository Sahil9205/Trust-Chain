import { describe, expect, it } from "vitest";

import type { DecisionDetail } from "@/lib/api";
import fixture from "@/lib/fixtures/decision_detail.json";
import { buildDecisionReport } from "@/lib/export/report";

describe("buildDecisionReport", () => {
  const detail = fixture as unknown as DecisionDetail;

  it("keeps identity and label from the trace", () => {
    const report = buildDecisionReport(detail);
    expect(report.application_id).toBe("ROHAN-1");
    expect(report.trace_id).toBe("trc_77ebe6a275bf4a47");
    const label = report.summary.find((row) => row.field === "label");
    expect(label?.value).toBe("REFER_TO_HUMAN");
  });

  it("copies evidence and conflict rows from stages (not invented counts)", () => {
    const report = buildDecisionReport(detail);
    expect(report.evidence).toHaveLength(detail.trace.stages.evidence.length);
    expect(report.conflicts).toHaveLength(1);
    expect(report.conflicts[0]?.attribute).toBe("tenure_months");
    expect(report.policy.some((row) => row.rule_id === "tenure_months" && row.status === "fail")).toBe(
      true,
    );
  });

  it("splits applicant claims from verified sources and explains the refer", () => {
    const report = buildDecisionReport(detail);
    expect(report.applicant_claims.every((row) => row.source_type === "SELF_DECLARED")).toBe(true);
    expect(report.verified_evidence.every((row) => row.source_type !== "SELF_DECLARED")).toBe(true);
    expect(report.applicant_claims.length + report.verified_evidence.length).toBe(report.evidence.length);
    const status = report.decision_why.find((row) => row.field === "outcome_status");
    expect(status?.value).toContain("Referred");
    const why = report.decision_why.find((row) => row.field === "why_in_one_line");
    expect(why?.value.toLowerCase()).toContain("tenure");
  });
});

