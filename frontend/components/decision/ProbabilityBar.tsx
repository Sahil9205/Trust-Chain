import { formatProbability } from "@/lib/format";

type Calibration = {
  p_cal?: number | null;
  ci_lo?: number | null;
  ci_hi?: number | null;
  interval_lo?: number | null;
  interval_hi?: number | null;
  bin_n?: number | null;
};

export function ProbabilityBar({ calibration }: { calibration: Calibration | null | undefined }) {
  if (!calibration || calibration.p_cal == null) {
    return <p className="text-sm text-muted">No calibrated probability.</p>;
  }
  const p = calibration.p_cal;
  const lo = calibration.ci_lo ?? calibration.interval_lo ?? p;
  const hi = calibration.ci_hi ?? calibration.interval_hi ?? p;
  const uncalibrated = !calibration.bin_n;

  return (
    <div>
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <span className="tabular text-2xl font-semibold">{formatProbability(p)}</span>
        {uncalibrated ? (
          <span className="text-xs uppercase tracking-wide text-refer">uncalibrated</span>
        ) : (
          <span className="tabular text-xs text-muted">
            [{formatProbability(lo)}, {formatProbability(hi)}] · n={calibration.bin_n}
          </span>
        )}
      </div>
      <div className="relative h-3 overflow-hidden rounded-full bg-surface-2">
        <div
          className="absolute inset-y-0 bg-info/25"
          style={{ left: `${lo * 100}%`, width: `${Math.max((hi - lo) * 100, 0.5)}%` }}
        />
        <div
          className="absolute top-0 h-full w-0.5 bg-foreground"
          style={{ left: `${p * 100}%` }}
          title={formatProbability(p)}
        />
      </div>
    </div>
  );
}
