"use client";

import useSWR, { type SWRConfiguration } from "swr";

import {
  getAttribution,
  getAuditEvents,
  getAuditHead,
  getAuditVerify,
  getCounterfactuals,
  getDecision,
  getDecisions,
  getHealth,
  getLearningCurve,
  getMetricsCalibration,
  getMetricsSummary,
  getParams,
  getSourcesReliability,
} from "@/lib/api";

const defaults: SWRConfiguration = {
  revalidateOnFocus: false,
  shouldRetryOnError: false,
};

export function useHealth() {
  return useSWR("health", () => getHealth(), defaults);
}

export function useDecisions(query: Record<string, string | number | boolean | undefined | null> = {}) {
  const key = ["decisions", query] as const;
  return useSWR(key, () => getDecisions(query), defaults);
}

export function useDecision(traceId: string | null) {
  return useSWR(traceId ? ["decision", traceId] : null, () => getDecision(traceId!), defaults);
}

export function useCounterfactuals(traceId: string | null) {
  return useSWR(
    traceId ? ["counterfactuals", traceId] : null,
    () => getCounterfactuals(traceId!),
    defaults,
  );
}

export function useMetricsSummary() {
  return useSWR("metrics-summary", () => getMetricsSummary(), defaults);
}

export function useMetricsCalibration(version = "v0") {
  return useSWR(["metrics-calibration", version], () => getMetricsCalibration(version), defaults);
}

export function useLearningCurve() {
  return useSWR("learning-curve", () => getLearningCurve(), defaults);
}

export function useAttribution() {
  return useSWR("attribution", () => getAttribution(), defaults);
}

export function useParams() {
  return useSWR("params", () => getParams(), defaults);
}

export function useSourcesReliability() {
  return useSWR("sources-reliability", () => getSourcesReliability(), defaults);
}

export function useAuditVerify() {
  return useSWR("audit-verify", () => getAuditVerify(), defaults);
}

export function useAuditHead() {
  return useSWR("audit-head", () => getAuditHead(), defaults);
}

export function useAuditEvents(query: { limit?: number; offset?: number; type?: string } = {}) {
  return useSWR(["audit-events", query], () => getAuditEvents(query), defaults);
}
