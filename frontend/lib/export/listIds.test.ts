import { describe, expect, it } from "vitest";

import { resolveExportRange } from "@/lib/export/listIds";

describe("resolveExportRange", () => {
  it("accepts an inclusive 1-based window inside the total", () => {
    expect(resolveExportRange("350", "390", 500)).toEqual({ from: 350, to: 390 });
  });

  it("clamps To when it overshoots the filtered total", () => {
    expect(resolveExportRange("480", "600", 500)).toEqual({ from: 480, to: 500 });
  });

  it("rejects From past the end and inverted ranges", () => {
    expect(() => resolveExportRange("501", "510", 500)).toThrow(/past the 500/);
    expect(() => resolveExportRange("40", "10", 500)).toThrow(/less than or equal/);
    expect(() => resolveExportRange("", "10", 500)).toThrow(/whole numbers/);
  });
});
