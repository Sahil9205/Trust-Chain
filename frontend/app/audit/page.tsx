"use client";

import { useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { PageSkeleton } from "@/components/ui/Skeleton";
import { Table, Td, Th } from "@/components/ui/Table";
import { useAuditEvents, useAuditHead, useAuditVerify, useHealth } from "@/hooks/useApi";
import { getAuditVerify, postTamperDemo } from "@/lib/api";
import { shortenHash } from "@/lib/format";

export default function AuditPage() {
  const verify = useAuditVerify();
  const head = useAuditHead();
  const events = useAuditEvents({ limit: 50, offset: 0 });
  const health = useHealth();
  const [demo, setDemo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (verify.isLoading && events.isLoading) return <PageSkeleton />;
  if (verify.error) {
    return (
      <ErrorState
        message={verify.error instanceof Error ? verify.error.message : "Audit unavailable"}
        onRetry={() => verify.mutate()}
      />
    );
  }

  async function runTamperDemo() {
    setBusy(true);
    setDemo(null);
    try {
      const before = await getAuditVerify();
      const tampered = await postTamperDemo();
      const after = await getAuditVerify();
      setDemo(
        `Before ok=${before.ok}. Tampered seq=${tampered.seq}. After ok=${after.ok}, first_broken_seq=${after.first_broken_seq}.`,
      );
      await Promise.all([verify.mutate(), head.mutate(), events.mutate()]);
    } catch (error) {
      setDemo(error instanceof Error ? error.message : "Tamper demo failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="font-display text-3xl font-semibold tracking-tight">Audit</h1>
        <p className="mt-1 text-sm text-muted">Tamper-evident event log status and history.</p>
      </header>

      <div className="grid gap-4 md:grid-cols-3">
        <Card title="Chain status">
          <Badge tone={verify.data?.ok ? "approve" : "reject"}>
            {verify.data?.ok ? "ok" : "broken"}
          </Badge>
          <p className="tabular mt-3 text-sm text-muted">checked {verify.data?.checked ?? "—"}</p>
          {verify.data?.first_broken_seq != null ? (
            <p className="tabular mt-1 text-sm text-reject">
              first broken seq {verify.data.first_broken_seq}
            </p>
          ) : null}
        </Card>
        <Card title="Head">
          <p className="font-mono text-sm">{shortenHash(head.data?.hash, 16)}</p>
          <p className="tabular mt-2 text-sm text-muted">seq {head.data?.seq ?? "—"}</p>
        </Card>
        <Card title="Events">
          <p className="tabular text-2xl font-semibold">{events.data?.total ?? "—"}</p>
          <p className="mt-1 text-sm text-muted">in the append-only log</p>
        </Card>
      </div>

      {health.data?.env === "dev" ? (
        <Card title="Tamper demo">
          <p className="text-sm text-muted">
            Development only: corrupt one payload, then re-verify to see the broken seq.
          </p>
          <Button className="mt-3" busy={busy} variant="danger" onClick={runTamperDemo}>
            Verify → tamper → verify
          </Button>
          {demo ? <p className="mt-3 font-mono text-xs text-muted">{demo}</p> : null}
        </Card>
      ) : null}

      <Card title="Event history">
        {!events.data?.items?.length ? (
          <EmptyState title="No events yet">Submit an application or run decisions.</EmptyState>
        ) : (
          <Table>
            <thead>
              <tr>
                <Th>Seq</Th>
                <Th>Type</Th>
                <Th>Hash</Th>
                <Th>Created</Th>
              </tr>
            </thead>
            <tbody>
              {events.data.items.map((item) => (
                <tr key={item.seq}>
                  <Td className="tabular">{item.seq}</Td>
                  <Td className="font-mono text-xs">{item.type}</Td>
                  <Td className="font-mono text-xs">{item.hash_prefix}</Td>
                  <Td className="text-xs text-muted">{item.created_at}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </div>
  );
}
