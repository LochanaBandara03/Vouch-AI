import { supabase } from "./supabase";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Role = "admin" | "auditor" | "reviewer";
export type Me = { id: string; email: string | null; role: Role; org_id: string };
export type Dataset = { id: string; name: string; row_counts: Record<string, number>; created_at: string };
export type Step = { id: number; agent: string; action: string; detail: unknown; created_at: string };
export type Run = {
  id: string; dataset_id: string; status: string; current_step: string | null;
  scope: string | null; summary: Record<string, unknown> | null; created_at: string;
  plan?: { checks: string[]; reason: string } | null; report?: string | null; error?: string | null;
  steps?: Step[];
};
export type Finding = {
  id: string; run_id: string; rule_id: string; severity: "high" | "medium" | "low";
  record_type: string; record_id: string; evidence: Record<string, unknown>;
  explanation: string | null; confidence: number; requires_review: boolean;
  status: "open" | "pending_review" | "approved" | "rejected"; review_note: string | null;
};
export type User = { id: string; email: string | null; role: Role; created_at: string };

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const { data } = await supabase.auth.getSession();
  const headers = new Headers(init.headers);
  if (data.session) headers.set("Authorization", `Bearer ${data.session.access_token}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const res = await fetch(`${BASE}${path}`, { ...init, headers });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? `${res.status} ${res.statusText}`);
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
  findings: (runId: string) => request<Finding[]>(`/runs/${runId}/findings`),
  reviewQueue: () => request<Finding[]>("/findings/review-queue"),
  review: (id: string, decision: "approved" | "rejected", note: string) =>
    request<{ run_resumed: boolean }>(`/findings/${id}/review`, json("POST", { decision, note })),
  users: () => request<User[]>("/admin/users"),
  setRole: (id: string, role: Role) => request<User>(`/admin/users/${id}`, json("PATCH", { role })),
};
