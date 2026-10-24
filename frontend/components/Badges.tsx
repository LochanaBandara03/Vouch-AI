const SEVERITY: Record<string, string> = {
  high: "bg-ink text-mist",
  medium: "bg-lime text-ink",
  low: "bg-sage text-ink",
};
const STATUS: Record<string, string> = {
  completed: "bg-ink text-mist",
  failed: "bg-red-100 text-red-900",
  awaiting_review: "bg-lime text-ink",
  approved: "bg-sage text-ink",
  rejected: "border border-ink/30 bg-paper text-muted",
  pending_review: "bg-lime text-ink",
  pending: "border border-ink/25 bg-paper text-ink",
};

const pill = "inline-block rounded-full px-2.5 py-0.5 text-xs font-medium";

export function SeverityBadge({ severity }: { severity: string }) {
  return <span className={`${pill} ${SEVERITY[severity] ?? SEVERITY.low}`}>{severity}</span>;
}

export function StatusBadge({ status }: { status: string }) {
  return (
    <span className={`${pill} ${STATUS[status] ?? "bg-sage-soft text-ink"}`}>
      {status.replace(/_/g, " ")}
    </span>
  );
}
