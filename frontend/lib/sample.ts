// Placeholder data for the sample review page. Replace with typed API calls in lib/api.ts
// once the backend provides the aggregates (see the notes on each export).

import type { Kpi } from "@/components/KpiGrid";

export type Severity = "high" | "medium" | "low";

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
