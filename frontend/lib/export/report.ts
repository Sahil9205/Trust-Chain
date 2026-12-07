/**
 * Flatten a DecisionDetail into plain tables for Excel / PDF export.
 * Values are taken from the API trace only — never invented.
 */

import type { DecisionDetail } from "@/lib/api";

export type ReportKv = { field: string; value: string };

export type DecisionReport = {
  application_id: string;
  trace_id: string;
  summary: ReportKv[];
  evidence: Record<string, string>[];
  conflicts: Record<string, string>[];
  resolution: Record<string, string>[];
  missing: Record<string, string>[];
  policy: Record<string, string>[];
  reasons: Record<string, string>[];
};

function str(value: unknown): string {
  if (value == null) return "";
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map(str).join(", ");
  return JSON.stringify(value);
}

function num(value: unknown): string {
  if (typeof value === "number" && Number.isFinite(value)) return value.toFixed(6).replace(/\.?0+$/, "");
  return str(value);
}

/** Build one full decision report from a detail payload. */
export function buildDecisionReport(detail: DecisionDetail): DecisionReport {
  const { trace, outcome, attribution, verification } = detail;
  const stages = trace.stages;
  const decision = stages.decision;
  const calibration = stages.calibration;
  const confidence = stages.evidence_confidence;
  const risk = stages.risk;
  const intake = stages.intake;
  const explanation = stages.explanation;

  const summary: ReportKv[] = [
    { field: "application_id", value: trace.application_id },
    { field: "trace_id", value: trace.trace_id },
    { field: "params_version", value: trace.params_version },
    { field: "label", value: str(decision.label) },
    { field: "p_raw", value: num(risk.p_raw) },
    { field: "p_cal", value: num(calibration.p_cal) },
    { field: "p_cal_ci_lo", value: num(calibration.ci_lo) },
    { field: "p_cal_ci_hi", value: num(calibration.ci_hi) },
    { field: "calibration_bin_n", value: str(calibration.bin_n) },
    { field: "evidence_confidence", value: num(confidence.score) },
    { field: "requested_amount", value: num(intake.requested_amount) },
    { field: "tenor_months", value: str(intake.tenor_months) },
    { field: "annual_rate", value: num(intake.annual_rate) },
    { field: "new_emi", value: num(intake.new_emi) },
    { field: "as_of", value: str(intake.as_of) },
    { field: "decision_hash", value: trace.decision_hash },
    { field: "audit_seq", value: str(trace.integrity?.seq) },
    { field: "audit_hash", value: str(trace.integrity?.hash) },
    { field: "explanation", value: str(explanation.text) },
    { field: "explanation_validated", value: str(explanation.validated) },
    { field: "outcome", value: outcome == null ? "" : str(outcome) },
    { field: "verification", value: verification == null ? "" : str(verification) },
    { field: "attribution", value: attribution == null ? "" : str(attribution) },
  ];

  const evidence = stages.evidence.map((claim) => ({
    claim_id: claim.id,
    attribute: str(claim.attribute),
    value: claim.value != null ? num(claim.value) : str(claim.text_value),
    unit: claim.unit,
    source_id: claim.source_id,
    source_type: str(claim.source_type),
    observed_at: claim.observed_at,
    raw_ref: claim.raw_ref,
  }));

  const conflicts = stages.conflicts.map((c) => ({
    attribute: str(c.attribute),
    claim_ids: str(c.claim_ids),
    detector: str(c.detector),
    difference: num(c.difference),
    difference_kind: str(c.difference_kind),
    tolerance: num(c.tolerance),
    resolved_to: str(c.resolved_to),
    margin: num(c.margin),
    ambiguous: str(c.ambiguous),
  }));

  const resolution = stages.resolution.map((r) => ({
    attribute: str(r.attribute),
    value: num(r.value),
    resolved_from_claim_id: str(r.resolved_from_claim_id),
    source_type: str(r.source_type),
    effective_reliability: num(r.effective_reliability),
    method: str(r.method),
    margin: num(r.margin),
  }));

  const missing = stages.missing.map((m) => ({
    id: m.id,
    attribute: str(m.attribute),
    expected_sources: str(m.expected_sources),
    why_it_matters: m.why_it_matters,
    confidence_penalty: num(m.confidence_penalty),
  }));

  const policy = stages.policy.map((rule) => ({
    rule_id: str(rule.rule_id),
    status: str(rule.status),
    hard: str(rule.hard),
    feature: str(rule.feature),
    op: str(rule.op),
    threshold: num(rule.threshold),
    value: num(rule.value),
    description: str(rule.description),
  }));

  const reasons = decision.reasons.map((reason) => ({
    code: str(reason.code),
    text: str(reason.text),
    refs: str(reason.refs),
  }));

  return {
    application_id: trace.application_id,
    trace_id: trace.trace_id,
    summary,
    evidence,
    conflicts,
    resolution,
    missing,
    policy,
    reasons,
  };
}

export function reportFileStamp(date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return (
    `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}` +
    `-${pad(date.getHours())}${pad(date.getMinutes())}${pad(date.getSeconds())}`
  );
}
