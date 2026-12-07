/**
 * Typed access to the TrustChain API.
 * When NEXT_PUBLIC_USE_FIXTURES=1, responses are served from lib/fixtures/.
 */

import type { components } from "@/types/api";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(
  /\/+$/,
  "",
);

export class ApiError extends Error {
  /** HTTP status, or null when the API could not be reached at all. */
  readonly status: number | null;
  readonly code: string | null;

  constructor(message: string, status: number | null, code: string | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

function isLoopbackHost(hostname: string): boolean {
  return hostname === "localhost" || hostname === "127.0.0.1" || hostname === "[::1]";
}

function isLoopbackApiUrl(url: string): boolean {
  try {
    return isLoopbackHost(new URL(url).hostname);
  } catch {
    return false;
  }
}

/**
 * Browser-facing API base. A deployed UI must not call the visitor's localhost —
 * that fails and triggers “allow access to other apps on this device” prompts.
 */
export function browserApiUrl(): string {
  if (typeof window !== "undefined" && isLoopbackApiUrl(API_URL) && !isLoopbackHost(window.location.hostname)) {
    throw new ApiError(
      "This deployed UI still points at http://localhost:8000. In Vercel → Project → Settings → Environment Variables set NEXT_PUBLIC_API_URL to your Railway HTTPS URL (no trailing slash), then Redeploy.",
      null,
      "api_url_misconfigured",
    );
  }
  return API_URL;
}

export function fixturesEnabled(): boolean {
  return process.env.NEXT_PUBLIC_USE_FIXTURES === "1";
}

export const USE_FIXTURES = process.env.NEXT_PUBLIC_USE_FIXTURES === "1";

type Json = Record<string, unknown> | unknown[] | string | number | boolean | null;

const FIXTURE_MAP: Record<string, string> = {
  "GET /api/health": "health",
  "GET /api/decisions": "decision_list",
  "GET /api/params": "params",
  "GET /api/sources/reliability": "sources_reliability",
  "GET /api/metrics/calibration": "metrics_calibration",
  "GET /api/metrics/summary": "metrics_summary",
  "GET /api/metrics/learning-curve": "metrics_learning_curve",
  "GET /api/metrics/attribution": "metrics_attribution",
  "GET /api/audit/verify": "audit_verify",
  "GET /api/audit/head": "audit_head",
  "GET /api/audit/events": "audit_events",
  "POST /api/applications": "application_created",
  "POST /api/simulate/cohort": "cohort_summary",
  "POST /api/decisions/run-cohort": "cohort_run",
  "POST /api/outcomes/ingest": "ingest",
  "POST /api/learn": "learn",
};

function fixtureKey(method: string, path: string): string | null {
  const bare = path.split("?")[0];
  const direct = FIXTURE_MAP[`${method} ${bare}`];
  if (direct) return direct;

  if (method === "GET" && /^\/api\/decisions\/[^/]+$/.test(bare)) return "decision_detail";
  if (method === "GET" && /^\/api\/decisions\/[^/]+\/counterfactuals$/.test(bare)) {
    return "counterfactuals";
  }
  if (method === "POST" && /^\/api\/decisions\/[^/]+\/run$/.test(bare)) return "decision_trace";
  if (method === "POST" && /^\/api\/decisions\/[^/]+\/replay$/.test(bare)) return "replay";
  if (method === "POST" && bare === "/api/audit/tamper-demo") {
    return "audit_head"; // seq only needed for demo flow; live API required for real tamper
  }
  return null;
}

async function loadFixture<T>(name: string): Promise<T> {
  const mod = await import(`@/lib/fixtures/${name}.json`);
  return (mod.default ?? mod) as T;
}

export async function apiRequest<T>(
  method: "GET" | "POST",
  path: string,
  body?: Json,
  signal?: AbortSignal,
): Promise<T> {
  if (fixturesEnabled()) {
    const name = fixtureKey(method, path);
    if (!name) {
      throw new ApiError(`No fixture mapped for ${method} ${path}`, 404, "fixture_missing");
    }
    return loadFixture<T>(name);
  }

  let base: string;
  try {
    base = browserApiUrl();
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw error;
  }

  let response: Response;
  try {
    response = await fetch(`${base}${path}`, {
      method,
      signal,
      cache: "no-store",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ApiError(`Cannot reach the API at ${base}. Is the backend running?`, null);
  }

  if (!response.ok) {
    let code: string | null = null;
    let message = `The API returned ${response.status} for ${path}.`;
    try {
      const payload = (await response.json()) as {
        error?: { code?: string; message?: string };
      };
      if (payload.error?.message) message = payload.error.message;
      if (payload.error?.code) code = payload.error.code;
    } catch {
      // keep the status message
    }
    throw new ApiError(message, response.status, code);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const apiGet = <T>(path: string, signal?: AbortSignal) =>
  apiRequest<T>("GET", path, undefined, signal);

export const apiPost = <T>(path: string, body?: Json, signal?: AbortSignal) =>
  apiRequest<T>("POST", path, body, signal);

// --- Response aliases from the generated OpenAPI types ---------------------

export type Health = components["schemas"]["HealthResponse"];
export type DecisionListPage = components["schemas"]["DecisionListPage"];
export type DecisionListItem = components["schemas"]["DecisionListItem"];
export type DecisionDetail = components["schemas"]["DecisionDetail"];
export type DecisionTrace = components["schemas"]["DecisionTrace"];
export type ReplayResult = components["schemas"]["ReplayResult"];
export type CounterfactualsResponse = components["schemas"]["CounterfactualsResponse"];
export type ApplicationCreated = components["schemas"]["ApplicationCreated"];
export type CohortSummary = components["schemas"]["CohortSummary"];
export type CohortRunResult = components["schemas"]["CohortRunResult"];
export type IngestResponse = components["schemas"]["IngestResponse"];
export type LearnResponse = components["schemas"]["LearnResponse"];
export type VerifyResponse = components["schemas"]["VerifyResponse"];
export type HeadResponse = components["schemas"]["HeadResponse"];
export type EventsPage = components["schemas"]["EventsPage"];

export type DecisionLabel = "APPROVE" | "REJECT" | "REFER_TO_HUMAN";

export const getHealth = (signal?: AbortSignal) => apiGet<Health>("/api/health", signal);

export const getDecisions = (
  query: Record<string, string | number | boolean | undefined | null> = {},
  signal?: AbortSignal,
) => {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    params.set(key, String(value));
  }
  const qs = params.toString();
  return apiGet<DecisionListPage>(`/api/decisions${qs ? `?${qs}` : ""}`, signal);
};

export const getDecision = (traceId: string, signal?: AbortSignal) =>
  apiGet<DecisionDetail>(`/api/decisions/${encodeURIComponent(traceId)}`, signal);

export const getCounterfactuals = (traceId: string, signal?: AbortSignal) =>
  apiGet<CounterfactualsResponse>(
    `/api/decisions/${encodeURIComponent(traceId)}/counterfactuals`,
    signal,
  );

export const postReplay = (traceId: string, signal?: AbortSignal) =>
  apiPost<ReplayResult>(`/api/decisions/${encodeURIComponent(traceId)}/replay`, {}, signal);

export const getMetricsSummary = (signal?: AbortSignal) =>
  apiGet<Record<string, unknown>>("/api/metrics/summary", signal);

export const getMetricsCalibration = (version = "v0", signal?: AbortSignal) =>
  apiGet<Record<string, unknown>>(`/api/metrics/calibration?version=${version}`, signal);

export const getLearningCurve = (signal?: AbortSignal) =>
  apiGet<Record<string, unknown>>("/api/metrics/learning-curve", signal);

export const getAttribution = (signal?: AbortSignal) =>
  apiGet<Record<string, unknown>>("/api/metrics/attribution", signal);

export const getParams = (signal?: AbortSignal) =>
  apiGet<unknown[]>("/api/params", signal);

export const getSourcesReliability = (signal?: AbortSignal) =>
  apiGet<unknown[]>("/api/sources/reliability", signal);

export const getAuditVerify = (signal?: AbortSignal) =>
  apiGet<VerifyResponse>("/api/audit/verify", signal);

export const getAuditHead = (signal?: AbortSignal) =>
  apiGet<HeadResponse>("/api/audit/head", signal);

export const getAuditEvents = (
  query: { limit?: number; offset?: number; type?: string } = {},
  signal?: AbortSignal,
) => {
  const params = new URLSearchParams();
  if (query.limit != null) params.set("limit", String(query.limit));
  if (query.offset != null) params.set("offset", String(query.offset));
  if (query.type) params.set("type", query.type);
  const qs = params.toString();
  return apiGet<EventsPage>(`/api/audit/events${qs ? `?${qs}` : ""}`, signal);
};

export const postSimulateCohort = (
  body: { name: "S" | "L" | "H"; n: number; seed: number },
  signal?: AbortSignal,
) => apiPost<CohortSummary>("/api/simulate/cohort", body, signal);

export const postRunCohort = (
  body: { cohort: "S" | "L" | "H"; params_version?: string },
  signal?: AbortSignal,
) => apiPost<CohortRunResult>("/api/decisions/run-cohort", body, signal);

export const postIngest = (body: { cohort: "L" } = { cohort: "L" }, signal?: AbortSignal) =>
  apiPost<IngestResponse>("/api/outcomes/ingest", body, signal);

export const postLearn = (signal?: AbortSignal) => apiPost<LearnResponse>("/api/learn", {}, signal);

export const postTamperDemo = (seq?: number, signal?: AbortSignal) =>
  apiPost<{ seq: number; message: string }>(
    "/api/audit/tamper-demo",
    seq == null ? {} : { seq },
    signal,
  );
