// Placeholder data for the sample dashboards. Replace with typed API calls in lib/api.ts
// once the backend provides the aggregates (see the notes on each export).

export type Severity = "high" | "medium" | "low";

export type Kpi = { id: string; label: string; value: string; hint: string };

// Needs: GET /dashboard/audits (aggregate counts for the organisation).
export const AUDIT_KPIS: Kpi[] = [
  { id: "runs_month", label: "Audits run this month", value: "12", hint: "3 more than last month" },
  { id: "open_findings", label: "Open findings", value: "84", hint: "across 5 datasets" },
  { id: "awaiting_review", label: "Awaiting review", value: "9", hint: "high severity only" },
  { id: "value_flagged", label: "Estimated value flagged", value: "$1.42M", hint: "sum of flagged amounts" },
];

export type RuleCount = { rule_id: string; severity: Severity; count: number };

// Needs: GET /dashboard/findings-by-rule.
export const FINDINGS_BY_RULE: RuleCount[] = [
  { rule_id: "duplicate_payment", severity: "high", count: 18 },
  { rule_id: "segregation_of_duties", severity: "high", count: 11 },
  { rule_id: "approval_limit_breach", severity: "high", count: 14 },
  { rule_id: "ghost_vendor", severity: "high", count: 6 },
  { rule_id: "invoice_po_mismatch", severity: "medium", count: 22 },
  { rule_id: "unrecorded_payment", severity: "medium", count: 9 },
  { rule_id: "off_hours_posting", severity: "low", count: 4 },
];

export type SampleRun = {
  id: string;
  name: string;
  dataset: string;
  status: string;
  findings: number;
  started: string;
};

// Needs: GET /runs extended with dataset name, findings count and a run name.
export const SAMPLE_RUNS: SampleRun[] = [
  { id: "sample-1", name: "Full audit", dataset: "FY25 Q3 ledger", status: "awaiting_review", findings: 23, started: "Today, 09:14" },
  { id: "sample-2", name: "Approval controls", dataset: "FY25 Q3 ledger", status: "detecting", findings: 8, started: "Today, 08:40" },
  { id: "sample-3", name: "Full audit", dataset: "FY25 Q2 ledger", status: "completed", findings: 31, started: "Yesterday, 16:02" },
  { id: "sample-4", name: "Vendor review", dataset: "Vendors 2025", status: "reporting", findings: 6, started: "Yesterday, 11:25" },
  { id: "sample-5", name: "Full audit", dataset: "FY25 Q1 ledger", status: "failed", findings: 0, started: "Mon, 14:48" },
  { id: "sample-6", name: "Payments scan", dataset: "FY25 Q2 ledger", status: "queued", findings: 0, started: "Mon, 10:05" },
  { id: "sample-7", name: "Full audit", dataset: "FY24 Q4 ledger", status: "completed", findings: 27, started: "Last week" },
];

export type ReviewKpi = Kpi;

// Needs: GET /dashboard/review-summary.
export const REVIEW_KPIS: ReviewKpi[] = [
  { id: "pending_high", label: "Pending high-risk findings", value: "9", hint: "oldest waiting 2 days" },
  { id: "confirmed_week", label: "Confirmed this week", value: "14", hint: "of 19 reviewed" },
  { id: "rejected_week", label: "Rejected this week", value: "5", hint: "26% of reviewed" },
  { id: "median_time", label: "Median review time", value: "6 min", hint: "per finding" },
];

export type SampleFinding = {
  id: string;
  rule_id: string;
  severity: Severity;
  record_id: string;
  explanation: string;
  evidence: Record<string, string | number>;
};

// Needs: GET /findings/review-queue (already exists; the live Queue uses it).
export const REVIEW_QUEUE: SampleFinding[] = [
  {
    id: "s1",
    rule_id: "duplicate_payment",
    severity: "high",
    record_id: "PAY-10482",
    explanation: "Vendor V-0231 was paid 12,400.00 twice within 3 days (PAY-10482 and PAY-10479).",
    evidence: { vendor_id: "V-0231", amount: 12400, days_apart: 3 },
  },
  {
    id: "s2",
    rule_id: "segregation_of_duties",
    severity: "high",
    record_id: "PAY-10517",
    explanation: "Payment PAY-10517 was created and approved by the same employee (E-044).",
    evidence: { created_by: "E-044", approved_by: "E-044", amount: 8750 },
  },
  {
    id: "s3",
    rule_id: "approval_limit_breach",
    severity: "high",
    record_id: "PAY-10533",
    explanation: "Amount 52,000.00 is above the approver's limit of 25,000.00.",
    evidence: { approver: "E-017", approval_limit: 25000, amount: 52000 },
  },
  {
    id: "s4",
    rule_id: "ghost_vendor",
    severity: "high",
    record_id: "PAY-10561",
    explanation: "Vendor V-0390 received a payment but has no purchase orders on record.",
    evidence: { vendor_id: "V-0390", purchase_orders: 0, amount: 4300 },
  },
];
