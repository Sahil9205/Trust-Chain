import { formatProbability } from "@/lib/format";

type Provenance = {
  claim_id?: string;
  source_type?: string;
  reliability?: number;
  age_days?: number;
  interval?: [number, number] | number[] | null;
  raw_ref?: string | null;
};

export function NodeInspector({
  node,
  provenance,
  conflicts,
  onClose,
}: {
  node: { id: string; kind: string; attribute?: string | null; label?: string } | null;
  provenance?: Provenance[] | null;
  conflicts?: { attribute?: string; claim_ids?: string[]; resolved_to?: string }[] | null;
  onClose: () => void;
}) {
  if (!node) return null;
  const prov = provenance?.find((item) => item.claim_id === node.id);
  const related = (conflicts ?? []).filter((c) => c.claim_ids?.includes(node.id));

  return (
    <aside className="w-full max-w-sm rounded-lg border border-border bg-surface p-4 text-sm">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="font-mono text-xs text-muted">{node.kind}</p>
          <p className="mt-1 font-medium">{node.label ?? node.id}</p>
        </div>
        <button type="button" className="text-xs text-muted hover:text-foreground" onClick={onClose}>
          Close
        </button>
      </div>
      <dl className="mt-4 space-y-2">
        <Row label="Attribute" value={node.attribute ?? "—"} />
        <Row label="Source" value={prov?.source_type ?? "—"} />
        <Row
          label="Reliability"
          value={prov?.reliability != null ? formatProbability(prov.reliability) : "—"}
        />
        <Row
          label="Interval"
          value={
            Array.isArray(prov?.interval)
              ? `[${formatProbability(Number(prov?.interval[0]))}, ${formatProbability(Number(prov?.interval[1]))}]`
              : "—"
          }
        />
        <Row label="Age (days)" value={prov?.age_days != null ? String(prov.age_days) : "—"} />
        <Row label="raw_ref" value={prov?.raw_ref ?? "—"} mono />
      </dl>
      {related.length > 0 ? (
        <div className="mt-4">
          <p className="text-xs uppercase tracking-wide text-muted">Conflicts</p>
          <ul className="mt-2 space-y-1 text-xs text-muted">
            {related.map((c) => (
              <li key={`${c.attribute}-${c.resolved_to}`}>
                {c.attribute}: resolved to {c.resolved_to}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </aside>
  );
}

function Row({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="text-muted">{label}</dt>
      <dd className={`text-right ${mono ? "font-mono text-xs" : "tabular"}`}>{value}</dd>
    </div>
  );
}
