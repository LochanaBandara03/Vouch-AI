import { supabase } from "./supabase";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Role = "admin" | "auditor" | "reviewer";
export type UserStatus = "pending" | "active";
export type RequestedRole = "auditor" | "reviewer";
export type Me = {
  id: string; email: string | null; role: Role; status: UserStatus;
  requested_role: RequestedRole | null; org_id: string;
};

/** Start page after sign-in: reviewers work the queue, everyone else starts at audits. */
export const homeFor = (role: Role) => (role === "reviewer" ? "/review" : "/audits");
export type Dataset = { id: string; name: string; row_counts: Record<string, number>; created_at: string };
export type Step = { id: number; agent: string; action: string; detail: unknown; created_at: string };
export type RunStatus =
  | "queued" | "planning" | "detecting" | "awaiting_review" | "resuming" | "reporting" | "completed" | "failed";
export type Run = {
  id: string; dataset_id: string; dataset_name?: string | null; findings_count?: number;
  status: RunStatus; active: boolean; findings_counted: boolean; current_step: string | null;
  scope: string | null; summary: Record<string, unknown> | null; created_at: string;
  plan?: { checks: string[]; reason: string } | null; report?: string | null; error?: string | null;
  steps?: Step[];
};
export type Finding = {
  id: string; run_id: string; rule_id: string; severity: "high" | "medium" | "low";
  record_type: string; record_id: string; evidence: Record<string, unknown>;
  explanation: string | null; confidence: number; requires_review: boolean;
  status: "open" | "pending_review" | "approved" | "rejected" | "suppressed"; review_note: string | null;
  policy_refs: { clause: string; title: string; score: number | null }[];
  risk_score?: number; risk_reasons?: string[]; review_mode?: "single" | "bulk" | null;
};
export type AuditsSummary = {
  runs_this_month: number; runs_last_month: number; open_findings: number; datasets: number;
  awaiting_review: number; value_flagged: number;
  by_rule: { rule_id: string; severity: "high" | "medium" | "low"; count: number }[];
};
export type ReviewSummary = {
  pending_high: number; oldest_pending_days: number; confirmed_week: number;
  rejected_week: number; runs_awaiting: number;
};
export type User = {
  id: string; email: string | null; role: Role; status: UserStatus;
  requested_role: RequestedRole | null; created_at: string;
};

export type RiskModelReadiness = {
  ready: boolean; n_labels: number; n_approved: number; n_rejected: number;
  minority_class: string | null; n_minority: number; minority_rules: number;
  needed: { labels: number; minority: number; rules: number };
  excluded: { not_single: number; undecided: number; no_reviewed_at: number; no_features: number; duplicates: number };
  message: string;
};
export type RiskModel = {
  id: string; feature_set: string; train_until: string | null; n_labels: number; n_rejected: number;
  beats_baseline: boolean; is_active: boolean; metrics: Record<string, unknown> | null;
  created_at: string; created_by: string | null; activated_at: string | null; activated_by: string | null;
};
export type RiskModelState = {
  readiness: RiskModelReadiness; active: RiskModel | null; models: RiskModel[];
  labels_since_active: number; retrain_suggested: boolean;
};
export type RiskModelTrainResult = {
  trained: boolean; message: string; model: RiskModel | null; readiness: RiskModelReadiness;
};

export type ReviewResult = {
  id: string; status: string; run_resumed: boolean;
  suppression_created?: boolean; suppression_id?: string | null; suppression_reason?: string | null;
};
export type Suppression = {
  id: string; rule_id: string; match: Record<string, unknown>; reason: string | null;
  created_by: string | null; created_by_email: string | null; created_at: string; suppressed_count: number;
};
export type RuleHealthRow = {
  rule_id: string; description: string | null; severity: "high" | "medium" | "low";
  flagged: number; confirmed: number; rejected: number; pending: number; suppressed: number;
  excluded_bulk: number; precision: number | null;
};
export type RuleHealth = { days: number; excluded_bulk: number; note: string | null; rules: RuleHealthRow[] };

export type BillStatus = "uploaded" | "extracting" | "needs_review" | "confirmed" | "rejected" | "failed";
export type BillCheck = { code: string; severity: "block" | "warn"; message: string; fields: string[] };
export type BillFieldMeta = { value: unknown; confidence: number; source: string; page: number | null; bbox: unknown };
export type BillSummary = {
  document_id: string; bill_id: string | null; file_name: string; mime_type: string;
  page_count: number; status: BillStatus; error: string | null; created_at: string;
  vendor_name: string | null; invoice_number: string | null; invoice_date: string | null;
  currency: string | null; subtotal: number | null; tax_amount: number | null; total: number | null;
  po_reference: string | null; min_confidence: number | null;
  blocking_checks: number; warning_checks: number; clean: boolean;
  matched_dataset_id: string | null; promoted_invoice_id: string | null;
};
export type BillLine = {
  id?: string; line_no: number; description: string | null;
  quantity: number | null; unit_price: number | null; amount: number | null; tax_rate: number | null;
};
export type BillDetail = {
  document: {
    id: string; file_name: string; mime_type: string; size_bytes: number;
    page_count: number; status: BillStatus; error: string | null; created_at: string;
  };
  bill: {
    id: string; document_id: string; vendor_name: string | null; vendor_tax_id: string | null;
    invoice_number: string | null; invoice_date: string | null; due_date: string | null;
    currency: string | null; subtotal: number | null; tax_amount: number | null; total: number | null;
    po_reference: string | null; bank_iban: string | null; bank_account: string | null; bank_swift: string | null;
    field_meta: Record<string, BillFieldMeta>; checks: BillCheck[];
    matched_dataset_id: string | null; matched_vendor_id: string | null;
    matched_po_id: string | null; promoted_invoice_id: string | null;
  } | null;
  lines: BillLine[];
  edits: { id: string; field: string; old_value: unknown; new_value: unknown; edited_at: string }[];
  extraction: { id: string; extractor_version: string; method: string; llm_model: string | null; ms: number } | null;
};
export type PromoteResult = {
  dataset_id: string; dataset_name: string; promoted_count: number;
  promoted: { bill_id: string; invoice_id: string; vendor_id: string | null }[];
  row_counts: Record<string, number>;
};

export type InvoicePreview = {
  invoices: {
    bill_id: string; invoice_id: string; invoice_number: string | null; po_id: string | null;
    vendor_id: string; vendor_name: string | null; matched: boolean; skipped: boolean;
    amount: number | string | null; // text when the row comes from invoices.csv
    invoice_date: string | null;
  }[];
  warnings: { code: string; bill_id: string | null; invoice_number: string | null; message: string }[];
  currency: string | null; csv_count: number;
  vendors: { vendor_id: string; name: string | null }[];
};

function describeDetail(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const parts = detail
      .map((d) => (d && typeof d === "object" && "msg" in d ? String((d as { msg: unknown }).msg) : typeof d === "string" ? d : ""))
      .filter(Boolean);
    return parts.length ? parts.join("; ") : null;
  }
  if (detail && typeof detail === "object" && "msg" in detail) return String((detail as { msg: unknown }).msg);
  return null;
}

async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const { data } = await supabase.auth.getSession();
  const headers = new Headers(init.headers);
  if (data.session) headers.set("Authorization", `Bearer ${data.session.access_token}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const res = await fetch(`${BASE}${path}`, { ...init, headers });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(describeDetail(body.detail) ?? `${res.status} ${res.statusText}`);
  }
  return res;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (await send(path, init)).json();
}

const json = (method: string, body: unknown) => ({ method, body: JSON.stringify(body) });

export type Notification = {
  id: string; kind: "review_requested" | "review_nudged" | "review_done" | "run_completed";
  run_id: string | null; title: string; body: string | null; link: string | null;
  created_at: string; read_at: string | null;
};

export const api = {
  me: () => request<Me>("/me"),
  datasets: () => request<Dataset[]>("/datasets"),
  uploadDataset: (form: FormData) => request<Dataset>("/datasets", { method: "POST", body: form }),
  previewInvoices: (form: FormData) =>
    request<InvoicePreview>("/datasets/preview-invoices", { method: "POST", body: form }),
  runs: () => request<Run[]>("/runs"),
  run: (id: string) => request<Run>(`/runs/${id}`),
  startRun: (dataset_id: string, scope: string | null) =>
    request<{ id: string }>("/runs", json("POST", { dataset_id, scope })),
  auditsSummary: () => request<AuditsSummary>("/dashboard/audits"),
  reviewSummary: () => request<ReviewSummary>("/dashboard/review-summary"),
  findings: (runId: string, status?: string) =>
    request<Finding[]>(`/runs/${runId}/findings${status ? `?status=${encodeURIComponent(status)}` : ""}`),
  notifications: () => request<{ unread: number; items: Notification[] }>("/notifications"),
  markNotificationRead: (id: string) => request<{ id: string }>(`/notifications/${id}/read`, { method: "POST" }),
  markAllNotificationsRead: () => request<{ marked: number }>("/notifications/read-all", { method: "POST" }),
  nudgeReviewers: (runId: string) => request<{ notified: number }>(`/runs/${runId}/nudge`, { method: "POST" }),
  reviewQueue: () => request<Finding[]>("/findings/review-queue"),
  review: (id: string, decision: "approved" | "rejected", note: string, suppressSimilar = false) =>
    request<ReviewResult>(
      `/findings/${id}/review`,
      json("POST", suppressSimilar ? { decision, note, suppress_similar: true } : { decision, note }),
    ),
  suppressions: () => request<Suppression[]>("/suppressions"),
  deleteSuppression: async (id: string): Promise<void> => {
    const { data } = await supabase.auth.getSession();
    const headers = new Headers();
    if (data.session) headers.set("Authorization", `Bearer ${data.session.access_token}`);
    const res = await fetch(`${BASE}/suppressions/${id}`, { method: "DELETE", headers });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(describeDetail(body.detail) ?? `${res.status} ${res.statusText}`);
    }
  },
  ruleHealth: (days = 30) => request<RuleHealth>(`/rules/health?days=${days}`),
  reviewAll: (decision: "approved" | "rejected", finding_ids: string[]) =>
    request<{ reviewed: number; runs_resumed: number }>("/findings/review-all", json("POST", { decision, note: null, finding_ids })),
  users: () => request<User[]>("/admin/users"),
  approve: (id: string) => request<User>(`/admin/users/${id}/approve`, { method: "POST" }),
  setRole: (id: string, role: Role) => request<User>(`/admin/users/${id}`, json("PATCH", { role })),
  riskModel: () => request<RiskModelState>("/admin/risk-model"),
  trainRiskModel: () => request<RiskModelTrainResult>("/admin/risk-model/train", { method: "POST" }),
  activateRiskModel: (id: string) =>
    request<RiskModel & { rescored: number }>(`/admin/risk-model/${id}/activate`, { method: "POST" }),
  deactivateRiskModel: () => request<{ deactivated: boolean }>("/admin/risk-model/deactivate", { method: "POST" }),
  bills: (status?: string) =>
    request<BillSummary[]>(`/bills${status ? `?status=${encodeURIComponent(status)}` : ""}`),
  uploadBills: (form: FormData) =>
    request<{ documents: { id: string; file_name: string; status: string; duplicate: boolean }[] }>("/bills", {
      method: "POST",
      body: form,
    }),
  bill: (documentId: string) => request<BillDetail>(`/bills/${documentId}`),
  patchBill: (documentId: string, fields: Record<string, unknown>, lines?: BillLine[]) =>
    request<{ bill: BillDetail["bill"] }>(`/bills/${documentId}`, json("PATCH", lines ? { fields, lines } : { fields })),
  confirmBill: (documentId: string, override_note?: string) =>
    request<{ document_id: string; status: string }>(`/bills/${documentId}/confirm`, json("POST", { override_note: override_note || null })),
  confirmCleanBills: (document_ids: string[]) =>
    request<{ confirmed: string[] }>("/bills/confirm-clean", json("POST", { document_ids })),
  rejectBill: (documentId: string) =>
    request<{ document_id: string; status: string }>(`/bills/${documentId}/reject`, { method: "POST" }),
  reextractBill: (documentId: string) =>
    request<{ document_id: string; status: string }>(`/bills/${documentId}/reextract`, { method: "POST" }),
  exportBills: async (bill_ids: string[], kind: "audit" | "full", dataset_id?: string) =>
    (await send("/bills/export", json("POST", { bill_ids, kind, dataset_id: dataset_id || null }))).blob(),
  promoteBills: (bill_ids: string[], opts: { dataset_id?: string; dataset_name?: string }) =>
    request<PromoteResult>("/bills/promote", json("POST", { bill_ids, ...opts })),
};

export async function fetchBillBlob(path: string): Promise<string> {
  const { data } = await supabase.auth.getSession();
  const headers = new Headers();
  if (data.session) headers.set("Authorization", `Bearer ${data.session.access_token}`);
  const res = await fetch(`${BASE}${path}`, { headers });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}
