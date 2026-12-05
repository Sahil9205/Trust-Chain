/** Display helpers. Every number shown in the UI goes through these. */

/** Indian digit grouping for INR amounts: 12,34,567.89 */
export function formatInr(value: number, fractionDigits = 0): string {
  if (!Number.isFinite(value)) return "—";
  const negative = value < 0;
  const absolute = Math.abs(value);
  const fixed = absolute.toFixed(fractionDigits);
  const [whole, fraction] = fixed.split(".");
  const withCommas = groupIndianDigits(whole);
  const body = fractionDigits > 0 ? `${withCommas}.${fraction}` : withCommas;
  return negative ? `−₹${body}` : `₹${body}`;
}

function groupIndianDigits(digits: string): string {
  if (digits.length <= 3) return digits;
  const lastThree = digits.slice(-3);
  const rest = digits.slice(0, -3);
  const grouped = rest.replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${grouped},${lastThree}`;
}

/** Share or rate in [0, 1] as a percentage string. */
export function formatPercent(value: number | null | undefined, digits = 1): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return `${(value * 100).toFixed(digits)}%`;
}

/** Probability in [0, 1] with fixed decimals (not percentage). */
export function formatProbability(value: number | null | undefined, digits = 3): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return value.toFixed(digits);
}

/** Shorten a SHA-256 hex hash for display. */
export function shortenHash(hash: string | null | undefined, chars = 12): string {
  if (!hash) return "—";
  if (hash.length <= chars) return hash;
  return hash.slice(0, chars);
}

export function formatLabel(label: string): string {
  switch (label) {
    case "APPROVE":
      return "Approve";
    case "REJECT":
      return "Reject";
    case "REFER_TO_HUMAN":
      return "Refer";
    default:
      return label;
  }
}

export function formatNumber(value: number | null | undefined, digits = 2): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return value.toLocaleString("en-IN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}
