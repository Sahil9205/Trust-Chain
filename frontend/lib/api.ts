/**
 * Typed access to the TrustChain API.
 * Response types are written by hand for now; from Phase 7 they are generated from docs/openapi.json.
 */

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");

export class ApiError extends Error {
  /** HTTP status, or null when the API could not be reached at all. */
  readonly status: number | null;

  constructor(message: string, status: number | null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export async function apiGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, { signal, cache: "no-store" });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ApiError(`Cannot reach the API at ${API_URL}. Is the backend running?`, null);
  }
  if (!response.ok) {
    throw new ApiError(`The API returned ${response.status} for ${path}.`, response.status);
  }
  return (await response.json()) as T;
}

export type Health = {
  status: "ok";
  version: string;
  env: "dev" | "prod";
  llm_provider: "mock" | "anthropic";
};

export const getHealth = (signal?: AbortSignal) => apiGet<Health>("/api/health", signal);
