import { describe, expect, it } from "vitest";

import {
  formatInr,
  formatPercent,
  formatProbability,
  shortenHash,
} from "./format";

describe("formatInr", () => {
  it("groups with the Indian system", () => {
    expect(formatInr(1_234_567)).toBe("₹12,34,567");
    expect(formatInr(500)).toBe("₹500");
    expect(formatInr(12_345.67, 2)).toBe("₹12,345.67");
  });

  it("handles non-finite values", () => {
    expect(formatInr(Number.NaN)).toBe("—");
  });
});

describe("formatPercent", () => {
  it("scales a unit share", () => {
    expect(formatPercent(0.125, 1)).toBe("12.5%");
    expect(formatPercent(1, 0)).toBe("100%");
  });

  it("shows an em dash for missing values", () => {
    expect(formatPercent(null)).toBe("—");
    expect(formatPercent(undefined)).toBe("—");
  });
});

describe("formatProbability", () => {
  it("keeps three decimals by default", () => {
    expect(formatProbability(0.846117)).toBe("0.846");
  });
});

describe("shortenHash", () => {
  it("keeps the leading characters", () => {
    const hash = "a".repeat(64);
    expect(shortenHash(hash, 12)).toBe("aaaaaaaaaaaa");
    expect(shortenHash("abc", 12)).toBe("abc");
  });
});
