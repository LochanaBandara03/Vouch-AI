"use client";

import { useCallback, useEffect, useState } from "react";
import { SeverityBadge } from "@/components/Badges";
import ConfirmDialog from "@/components/ConfirmDialog";
import { Kpi, KpiGrid } from "@/components/KpiGrid";
import PolicyRefs from "@/components/PolicyRefs";
import ReviewReport from "@/components/ReviewReport";
import RuleHealthPanel from "@/components/RuleHealthPanel";
import Shell from "@/components/Shell";
import { api, Finding, ReviewSummary } from "@/lib/api";

function kpis(s: ReviewSummary): Kpi[] {
  const reviewed = s.confirmed_week + s.rejected_week;
  const rejectedPct = reviewed ? Math.round((s.rejected_week / reviewed) * 100) : 0;
  const days = s.oldest_pending_days;
  return [
    {
      id: "pending_high", label: "Pending high-risk findings", value: String(s.pending_high),
      hint: s.pending_high ? `oldest waiting ${days} day${days === 1 ? "" : "s"}` : "nothing waiting",
    },
    { id: "confirmed_week", label: "Confirmed this week", value: String(s.confirmed_week), hint: `of ${reviewed} reviewed` },
    { id: "rejected_week", label: "Rejected this week", value: String(s.rejected_week), hint: `${rejectedPct}% of reviewed` },
    { id: "runs_awaiting", label: "Audits paused", value: String(s.runs_awaiting), hint: "until their findings are decided" },
  ];
}

/** Only a duplicate_payment same_amount finding can be suppressed; returns the plain-words match or null. */
function suppressibleMatch(f: Finding): string | null {
  if (f.rule_id !== "duplicate_payment" || f.evidence?.match !== "same_amount") return null;
  const vendor = f.evidence.vendor_id;
  const amount = Number(f.evidence.amount);
  if (vendor == null || vendor === "" || !Number.isFinite(amount)) return null;
  return `payments to vendor ${String(vendor)} of ${amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function Queue() {
  const [suppress, setSuppress] = useState<Record<string, boolean>>({});
  const [items, setItems] = useState<Finding[] | null>(null);
  const [summary, setSummary] = useState<ReviewSummary | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [bulk, setBulk] = useState<{ decision: "approved" | "rejected"; ids: string[] } | null>(null);

  const load = useCallback(async () => {
    const [queue, s] = await Promise.all([api.reviewQueue(), api.reviewSummary()]);
    setItems(queue);
    setSummary(s);
    setRefreshKey((k) => k + 1);
  }, []);
  useEffect(() => { load().catch((e) => setError(e.message)); }, [load]);

  async function decide(id: string, decision: "approved" | "rejected") {
    setError(null);
    setNotice(null);
    try {
      const wantSuppress = decision === "rejected" && !!suppress[id];
      const res = await api.review(id, decision, notes[id] ?? "", wantSuppress);
      const parts: string[] = [];
      if (res.run_resumed) parts.push("The audit resumed and the report is being written.");
      if (wantSuppress) {
        if (res.suppression_created) parts.push("Similar findings will be suppressed in future runs. They are still saved and shown on the run page.");
        else if (res.suppression_reason) parts.push(`No suppression was created: ${res.suppression_reason}`);
      }
      if (parts.length) setNotice(parts.join(" "));
      await load();
    } catch (e) { setError((e as Error).message); }
  }

  async function decideAll(decision: "approved" | "rejected", ids: string[]) {
    setBulk(null);
    setError(null);
    setNotice(null);
    try {
      const res = await api.reviewAll(decision, ids);
      setNotice(`${res.reviewed} finding${res.reviewed === 1 ? "" : "s"} ${decision === "approved" ? "confirmed" : "rejected"}.${res.runs_resumed ? " The audit resumed and the report is being written." : ""}`);
      await load();
    } catch (e) { setError((e as Error).message); }
  }

  const none = !items?.length;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-4xl">Review queue</h1>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => setBulk({ decision: "approved", ids: items?.map((f) => f.id) ?? [] })} disabled={none}
            className="rounded-full bg-ink px-5 py-2 text-sm text-mist hover:bg-ink/85 disabled:opacity-40">Confirm all</button>
          <button type="button" onClick={() => setBulk({ decision: "rejected", ids: items?.map((f) => f.id) ?? [] })} disabled={none}
            className="rounded-full border border-ink/25 px-5 py-2 text-sm text-ink hover:bg-sage-soft disabled:opacity-40">Reject all</button>
        </div>
      </div>
      <ConfirmDialog
        open={bulk !== null}
        title={bulk?.decision === "approved" ? "Confirm all findings?" : "Reject all findings?"}
        message={`This will ${bulk?.decision === "approved" ? "confirm" : "reject"} the ${bulk?.ids.length ?? 0} pending findings shown in the queue.`}
        confirmLabel={bulk?.decision === "approved" ? "Confirm all" : "Reject all"}
        onConfirm={() => { if (bulk) decideAll(bulk.decision, bulk.ids); }}
        onCancel={() => setBulk(null)}
      />
      {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</p>}
      {notice && <p role="status" className="rounded-xl bg-sage-soft p-3 text-sm text-ink">{notice}</p>}

      {summary && <KpiGrid items={kpis(summary)} label="Review summary" />}

      <section aria-labelledby="pending" className="space-y-4">
        <h2 id="pending" className="text-2xl">Waiting for review</h2>
        {items === null && !error && <p className="text-sm text-muted">Loading…</p>}
        {items?.length === 0 && <p className="text-sm text-muted">Nothing waiting for review.</p>}
        {items?.map((f) => (
          <div key={f.id} className="space-y-2 rounded-[2rem] border border-ink/15 bg-paper p-5 text-sm">
            <div className="flex flex-wrap items-center gap-3">
              <SeverityBadge severity={f.severity} />
              <span className="font-medium">{f.rule_id}</span>
              <span className="text-muted">{f.record_id}</span>
              {!!f.risk_score && (
                <span className="ml-auto text-xs text-muted" title="Risk score, 0 to 100">
                  Risk <span className="font-medium tabular-nums text-ink">{Math.round(f.risk_score)}</span>
                </span>
              )}
            </div>
            <p>{f.explanation}</p>
            {!!f.risk_reasons?.length && (
              <div>
                <p className="text-xs font-medium text-muted">Ranked here because</p>
                <ul className="list-disc pl-5">
                  {f.risk_reasons.slice(0, 3).map((r, i) => <li key={i}>{r}</li>)}
                </ul>
              </div>
            )}
            <PolicyRefs refs={f.policy_refs} />
            <pre className="overflow-x-auto rounded-xl bg-mist p-2 text-xs">{JSON.stringify(f.evidence, null, 2)}</pre>
            <div className="flex flex-wrap gap-2">
              <input placeholder="Note (optional)" aria-label={`Review note for ${f.rule_id} ${f.record_id}`} value={notes[f.id] ?? ""}
                onChange={(e) => setNotes({ ...notes, [f.id]: e.target.value })}
                className="min-w-0 flex-1 rounded-full border border-ink/25 bg-mist px-4 py-1.5" />
              <button type="button" onClick={() => decide(f.id, "approved")}
                className="rounded-full bg-ink px-5 py-1.5 text-mist hover:bg-ink/85">Confirm</button>
              <button type="button" onClick={() => decide(f.id, "rejected")}
                className="rounded-full border border-ink/25 px-5 py-1.5 text-ink hover:bg-sage-soft">Reject</button>
            </div>
            {(() => {
              const match = suppressibleMatch(f);
              if (!match) return null;
              return (
                <div className="rounded-xl bg-mist p-3 text-xs">
                  <label className="flex items-center gap-2 text-sm">
                    <input type="checkbox" checked={!!suppress[f.id]}
                      onChange={(e) => setSuppress({ ...suppress, [f.id]: e.target.checked })} />
                    Also suppress similar findings in future runs
                  </label>
                  <p className="mt-1 text-muted">
                    Applies only when you choose Reject. It will match future repeat-order look-alike {match}.
                    Suppressed findings are still saved, shown on the run page and counted in the report.
                  </p>
                </div>
              );
            })()}
          </div>
        ))}
      </section>

      <RuleHealthPanel refreshKey={refreshKey} />
      <ReviewReport refreshKey={refreshKey} />
    </div>
  );
}

export default function Page() {
  return <Shell><Queue /></Shell>;
}
