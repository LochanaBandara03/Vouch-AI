const SEVERITY: Record<string, string> = {
  high: "bg-red-100 text-red-800",
  medium: "bg-amber-100 text-amber-800",
  low: "bg-slate-100 text-slate-700",
};
const STATUS: Record<string, string> = {
  completed: "bg-green-100 text-green-800",
  failed: "bg-red-100 text-red-800",
  awaiting_review: "bg-amber-100 text-amber-800",
  approved: "bg-green-100 text-green-800",
  rejected: "bg-slate-200 text-slate-600",
  pending_review: "bg-amber-100 text-amber-800",
};

const pill = "rounded-full px-2 py-0.5 text-xs font-medium";

export function SeverityBadge({ severity }: { severity: string }) {
  return <span className={`${pill} ${SEVERITY[severity] ?? SEVERITY.low}`}>{severity}</span>;
}

export function StatusBadge({ status }: { status: string }) {
  return (
    <span className={`${pill} ${STATUS[status] ?? "bg-blue-100 text-blue-800"}`}>
      {status.replace("_", " ")}
    </span>
  );
}
