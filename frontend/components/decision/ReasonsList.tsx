type Reason = {
  code?: string;
  text?: string;
  refs?: string[] | null;
};

export function ReasonsList({ reasons }: { reasons: Reason[] | null | undefined }) {
  if (!reasons?.length) return <p className="text-sm text-muted">No reasons recorded.</p>;
  return (
    <ul className="space-y-3">
      {reasons.map((reason, index) => (
        <li key={`${reason.code}-${index}`} className="rounded border border-border bg-background px-3 py-2">
          <p className="font-mono text-xs text-muted">{reason.code}</p>
          <p className="mt-1 text-sm">{reason.text}</p>
        </li>
      ))}
    </ul>
  );
}
