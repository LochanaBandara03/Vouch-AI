"use client";

import { useCallback, useEffect, useState } from "react";
import { api, RiskModel, RiskModelState } from "@/lib/api";

const NEED = { labels: 200, minority: 30, rules: 2 };

const fmtDate = (s: string | null | undefined) => (s ? new Date(s).toLocaleString() : "unknown");

function fmtMetric(v: unknown): string {
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toFixed(3);
  if (typeof v === "string" || typeof v === "boolean") return String(v);
  if (v === null || v === undefined) return "n/a";
  try { return JSON.stringify(v); } catch { return "n/a"; }
}

function Progress({ label, have, target, remaining }: { label: string; have: number; target: number; remaining?: number }) {
  const pct = Math.max(0, Math.min(100, Math.round((have / target) * 100)));
  return (
    <div className="space-y-1">
      <div className="flex justify-between text-sm">
        <span>{label}</span>
        <span className="text-muted">
          {have} of {target}{remaining ? ` (${remaining} more needed)` : ""}
        </span>
      </div>
      <div className="h-2 overflow-hidden rounded-full bg-sage-soft">
        <div className="h-full rounded-full bg-ink" style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

function ModelRow({ m, busy, onActivate, onDeactivate }: {
  m: RiskModel; busy: boolean; onActivate: (m: RiskModel) => void; onDeactivate: () => void;
}) {
  const metrics = m.metrics ?? {};
  const reason = typeof metrics.beats_baseline_reason === "string" ? metrics.beats_baseline_reason : null;
  const entries = Object.entries(metrics).filter(([k]) => k !== "beats_baseline_reason");
  return (
    <div className="space-y-2 p-4 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <span className="font-medium">Model {m.id.slice(0, 8)}</span>
        <span className="text-muted">trained {fmtDate(m.created_at)}</span>
        {m.is_active && <span className="rounded-full border border-ink/25 bg-sage-soft px-2 py-0.5 text-xs">Active</span>}
        <span className="flex-1" />
        {m.is_active ? (
          <button disabled={busy} onClick={onDeactivate}
            className="rounded-full border border-ink/25 px-4 py-1 disabled:opacity-50">Deactivate</button>
        ) : (
          <button disabled={busy} onClick={() => onActivate(m)}
            className="rounded-full border border-ink/25 px-4 py-1 disabled:opacity-50">Activate</button>
        )}
      </div>
      <p className="text-muted">
        {m.n_labels} labels ({m.n_rejected} rejected) · data up to {fmtDate(m.train_until)} · feature set {m.feature_set}
      </p>
      <p>
        {m.beats_baseline
          ? "Passed the check against the fixed score"
          : `Did not pass${reason ? `: ${reason}` : " the check against the fixed score"}`}
        {m.beats_baseline && reason ? ` (${reason})` : ""}
      </p>
      {entries.length > 0 && (
        <dl className="flex flex-wrap gap-x-6 gap-y-1 text-muted">
          {entries.map(([k, v]) => (
            <div key={k} className="flex gap-1">
              <dt>{k.replace(/_/g, " ")}:</dt>
              <dd className="text-ink">{fmtMetric(v)}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}

export default function TriageModelPanel() {
  const [state, setState] = useState<RiskModelState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<{ model: RiskModel; pending: number | null } | null>(null);

  const load = useCallback(async () => setState(await api.riskModel()), []);
  useEffect(() => { load().catch((e) => setError(e.message)); }, [load]);

  async function run(fn: () => Promise<void>) {
    setBusy(true); setError(null); setNotice(null);
    try { await fn(); } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }

  const train = () => run(async () => {
    const r = await api.trainRiskModel();
    if (!r.trained) setNotice(r.message);
    else setNotice(r.message || "New model trained. It is inactive until you activate it.");
    await load();
  });

  async function askActivate(m: RiskModel) {
    setError(null); setNotice(null);
    let pending: number | null = null;
    try { pending = (await api.reviewQueue()).length; } catch { /* count unknown, wording falls back */ }
    setConfirm({ model: m, pending });
  }

  const activate = () => confirm && run(async () => {
    const r = await api.activateRiskModel(confirm.model.id);
    setConfirm(null);
    setNotice(`Model activated. ${r.rescored} pending findings were re-ranked.`);
    await load();
  });

  const deactivate = () => run(async () => {
    await api.deactivateRiskModel();
    setNotice("Model deactivated. The queue uses the fixed risk score.");
    await load();
  });

  const r = state?.readiness;
  const ex = r?.excluded;
  const excludedItems = ex ? [
    { n: ex.not_single, t: "bulk or older reviews" },
    { n: ex.undecided, t: "undecided" },
    { n: ex.duplicates, t: "duplicates" },
    { n: ex.no_reviewed_at, t: "missing review time" },
    { n: ex.no_features, t: "missing features" },
  ].filter((x) => x.n > 0) : [];

  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold">Triage model</h2>
      <p className="text-sm text-muted">
        The model only orders the review queue and gives reasons. It does not decide anything, and findings,
        severities and statuses never change.
      </p>

      {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</p>}
      {notice && <p role="status" className="rounded-xl border border-ink/15 bg-sage-soft p-3 text-sm">{notice}</p>}
      {state === null && !error && <p className="text-sm text-muted">Loading…</p>}

      {state && r && (
        <div className="space-y-4">
          <div className="space-y-3 rounded-[2rem] border border-ink/15 bg-paper p-5">
            <h3 className="text-base">Label progress</h3>
            <Progress label="Single-review labels" have={r.n_labels} target={NEED.labels} remaining={r.needed?.labels} />
            <Progress label="Labels in the smaller class" have={r.n_minority} target={NEED.minority} remaining={r.needed?.minority} />
            <Progress label="Rules covered by the smaller class" have={r.minority_rules} target={NEED.rules} remaining={r.needed?.rules} />
            <p className="text-sm">{r.message}</p>
            <p className="text-sm text-muted">
              {r.n_labels === 0 ? "No usable labels yet. " : ""}
              {excludedItems.length > 0
                ? `Not counted: ${excludedItems.map((x) => `${x.n} ${x.t}`).join(", ")}.`
                : "No reviews were excluded."}
            </p>
          </div>

          <div className="space-y-2 rounded-[2rem] border border-ink/15 bg-paper p-5 text-sm">
            <h3 className="text-base">Current ranking</h3>
            {state.active ? (
              <p>
                Active model {state.active.id.slice(0, 8)}, created {fmtDate(state.active.created_at)}. Trained on data
                up to {fmtDate(state.active.train_until)} using {state.active.n_labels} labels. Activated{" "}
                {fmtDate(state.active.activated_at)}.
              </p>
            ) : (
              <p>No model is active. The queue uses the fixed risk score.</p>
            )}
            {state.retrain_suggested && (
              <p className="text-muted">50 or more new reviews since the active model was trained.</p>
            )}
            <button disabled={busy} onClick={train}
              className="rounded-full bg-ink px-5 py-2 text-mist disabled:opacity-50">
              {busy ? "Working…" : "Train now"}
            </button>
          </div>

          {confirm && (
            <div role="alertdialog" className="space-y-3 rounded-[2rem] border border-ink/25 bg-sage-soft p-5 text-sm">
              <p>
                {confirm.pending !== null
                  ? `Activating re-ranks ${confirm.pending} pending findings.`
                  : "Activating re-ranks all pending findings."}{" "}
                Findings, severities and statuses do not change.
              </p>
              <div className="flex gap-3">
                <button disabled={busy} onClick={activate} className="rounded-full bg-ink px-5 py-2 text-mist disabled:opacity-50">
                  Confirm activate
                </button>
                <button disabled={busy} onClick={() => setConfirm(null)} className="rounded-full border border-ink/25 px-5 py-2">
                  Cancel
                </button>
              </div>
            </div>
          )}

          <div className="space-y-2">
            <h3 className="text-base">Trained models</h3>
            <p className="text-sm text-muted">
              Results are measured on held-out reviews. Whether to activate a model is the admin's decision.
            </p>
            {state.models.length === 0 ? (
              <p className="rounded-[2rem] border border-ink/15 bg-paper p-5 text-sm text-muted">No models trained yet.</p>
            ) : (
              <div className="divide-y overflow-hidden rounded-[2rem] border border-ink/15 bg-paper">
                {state.models.map((m) => (
                  <ModelRow key={m.id} m={m} busy={busy} onActivate={askActivate} onDeactivate={deactivate} />
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
