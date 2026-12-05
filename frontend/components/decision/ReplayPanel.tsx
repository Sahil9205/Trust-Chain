"use client";

import { useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { JsonView } from "@/components/ui/JsonView";
import { getAuditVerify, postReplay, type ReplayResult, type VerifyResponse } from "@/lib/api";
import { shortenHash } from "@/lib/format";

export function ReplayPanel({
  traceId,
  integrity,
}: {
  traceId: string;
  integrity?: { seq?: number; prev_hash?: string; hash?: string } | null;
}) {
  const [busy, setBusy] = useState<"replay" | "verify" | null>(null);
  const [replay, setReplay] = useState<ReplayResult | null>(null);
  const [verify, setVerify] = useState<VerifyResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function runReplay() {
    setBusy("replay");
    setError(null);
    try {
      setReplay(await postReplay(traceId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Replay failed");
    } finally {
      setBusy(null);
    }
  }

  async function runVerify() {
    setBusy("verify");
    setError(null);
    try {
      setVerify(await getAuditVerify());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Verify failed");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-4">
      <dl className="grid gap-3 text-sm sm:grid-cols-3">
        <div>
          <dt className="text-xs text-muted">Event seq</dt>
          <dd className="tabular mt-1">{integrity?.seq ?? "—"}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted">Previous hash</dt>
          <dd className="font-mono mt-1">{shortenHash(integrity?.prev_hash)}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted">Hash</dt>
          <dd className="font-mono mt-1">{shortenHash(integrity?.hash)}</dd>
        </div>
      </dl>

      <div className="flex flex-wrap gap-2">
        <Button busy={busy === "replay"} onClick={runReplay}>
          Replay decision
        </Button>
        <Button busy={busy === "verify"} onClick={runVerify}>
          Verify chain
        </Button>
      </div>

      {error ? <p className="text-sm text-reject">{error}</p> : null}

      {replay ? (
        <div className="rounded border border-border bg-background p-3">
          <div className="flex items-center gap-2">
            <Badge tone={replay.match ? "approve" : "reject"}>
              {replay.match ? "match" : "mismatch"}
            </Badge>
            <span className="font-mono text-xs text-muted">
              stored {shortenHash(replay.stored_hash)} · replayed {shortenHash(replay.replayed_hash)}
            </span>
          </div>
          {!replay.match ? <div className="mt-3"><JsonView value={replay.diff} label="Diff" /></div> : null}
        </div>
      ) : null}

      {verify ? (
        <div className="rounded border border-border bg-background p-3 text-sm">
          <Badge tone={verify.ok ? "approve" : "reject"}>{verify.ok ? "chain ok" : "chain broken"}</Badge>
          <p className="tabular mt-2 text-muted">
            checked {verify.checked}
            {verify.first_broken_seq != null ? ` · first broken seq ${verify.first_broken_seq}` : ""}
          </p>
        </div>
      ) : null}
    </div>
  );
}
