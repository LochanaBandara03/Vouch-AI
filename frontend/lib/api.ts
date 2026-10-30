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
  status: "open" | "pending_review" | "approved" | "rejected"; review_note: string | null;
  policy_refs: { clause: string; title: string; score: number | null }[];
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

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const { data } = await supabase.auth.getSession();
  const headers = new Headers(init.headers);
  if (data.session) headers.set("Authorization", `Bearer ${data.session.access_token}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const res = await fetch(`${BASE}${path}`, { ...init, headers });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(describeDetail(body.detail) ?? `${res.status} ${res.statusText}`);
  }
  return res.json();
}

const json = (method: string, body: unknown) => ({ method, body: JSON.stringify(body) });

export const api = {
  me: () => request<Me>("/me"),
  datasets: () => request<Dataset[]>("/datasets"),
  uploadDataset: (form: FormData) => request<Dataset>("/datasets", { method: "POST", body: form }),
  runs: () => request<Run[]>("/runs"),
  run: (id: string) => request<Run>(`/runs/${id}`),
  startRun: (dataset_id: string, scope: string | null) =>
    request<{ id: string }>("/runs", json("POST", { dataset_id, scope })),
  auditsSummary: () => request<AuditsSummary>("/dashboard/audits"),
  reviewSummary: () => request<ReviewSummary>("/dashboard/review-summary"),
  findings: (runId: string) => request<Finding[]>(`/runs/${runId}/findings`),
  reviewQueue: () => request<Finding[]>("/findings/review-queue"),
  review: (id: string, decision: "approved" | "rejected", note: string) =>
    request<{ run_resumed: boolean }>(`/findings/${id}/review`, json("POST", { decision, note })),
  reviewAll: (decision: "approved" | "rejected") =>
    request<{ reviewed: number; runs_resumed: number }>("/findings/review-all", json("POST", { decision, note: null })),
  users: () => request<User[]>("/admin/users"),
  approve: (id: string) => request<User>(`/admin/users/${id}/approve`, { method: "POST" }),
  setRole: (id: string, role: Role) => request<User>(`/admin/users/${id}`, json("PATCH", { role })),
};
