import { Badge } from "@/components/ui/Badge";
import { formatLabel } from "@/lib/format";

export function DecisionBadge({ label }: { label: string }) {
  const tone =
    label === "APPROVE" ? "approve" : label === "REJECT" ? "reject" : label === "REFER_TO_HUMAN" ? "refer" : "muted";
  return <Badge tone={tone}>{formatLabel(label)}</Badge>;
}
