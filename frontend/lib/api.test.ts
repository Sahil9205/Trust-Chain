import { afterEach, describe, expect, it, vi } from "vitest";

describe("apiRequest", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
    vi.resetModules();
  });

  it("maps unreachable fetch to status null", async () => {
    vi.stubEnv("NEXT_PUBLIC_USE_FIXTURES", "0");
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.reject(new TypeError("Failed to fetch"))),
    );
    const { apiGet } = await import("./api");
    await expect(apiGet("/api/health")).rejects.toMatchObject({
      name: "ApiError",
      status: null,
    });
  });

  it("maps non-2xx responses to ApiError with status and code", async () => {
    vi.stubEnv("NEXT_PUBLIC_USE_FIXTURES", "0");
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve(
          new Response(JSON.stringify({ error: { code: "not_found", message: "gone" } }), {
            status: 404,
            headers: { "Content-Type": "application/json" },
          }),
        ),
      ),
    );
    const { apiGet } = await import("./api");
    await expect(apiGet("/api/decisions/missing")).rejects.toMatchObject({
      status: 404,
      code: "not_found",
      message: "gone",
    });
  });

  it("serves fixtures when NEXT_PUBLIC_USE_FIXTURES=1", async () => {
    vi.stubEnv("NEXT_PUBLIC_USE_FIXTURES", "1");
    const { apiGet } = await import("./api");
    const health = await apiGet<{ status: string }>("/api/health");
    expect(health.status).toBe("ok");
  });
});
