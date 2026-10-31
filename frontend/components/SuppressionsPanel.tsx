"use client";

import { useCallback, useEffect, useState } from "react";
import { useMe } from "@/components/Shell";
import { api, Suppression } from "@/lib/api";

const fmtDate = (s: string | null | undefined) => (s ? new Date(s).toLocaleString() : "unknown");

function describeMatch(s: Suppression): string {
  const m = s.match ?? {};
  const vendor = m.vendor_id != null ? String(m.vendor_id) : null;
  const amount = typeof m.amount === "number" ? m.amount : m.amount != null ? Number(m.amount) : NaN;
  if (s.rule_id === "duplicate_payment" && vendor && Number.isFinite(amount)) {
    return `Repeat-order look-alike payments to vendor ${vendor} of ${amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }
  const parts = Object.entries(m).map(([k, v]) => `${k.replace(/_/g, " ")} ${String(v)}`);
  return parts.length ? parts.join(", ") : "No match details";
}

export default function SuppressionsPanel() {
  const me = useMe();
  const isAdmin = me.role === "admin";
  const [items, setItems] = useState<Suppression[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => setItems(await api.suppressions()), []);
  useEffect(() => { load().catch((e) => setError(e.message)); }, [load]);

  async function remove(id: string) {
    setBusy(true); setError(null); setNotice(null);
    try {
      await api.deleteSuppression(id);
      setConfirmId(null);
      setNotice("Suppression deleted. Findings suppressed in the past keep their status.");
      await load();
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }

  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold">Suppressions</h2>
      <p className="text-sm text-muted">
        A suppression stops a matching finding from being queued for review in future runs. Suppressed findings
        are still saved, shown on the run page and counted in the report.
        {isAdmin ? " Deleting a suppression does not change past findings." : ""}
      </p>
      {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</p>}
      {notice && <p role="status" className="rounded-xl border border-ink/15 bg-sage-soft p-3 text-sm">{notice}</p>}
      {items === null && !error && <p className="text-sm text-muted">Loading…</p>}
      {items && items.length === 0 && (
        <p className="rounded-[2rem] border border-ink/15 bg-paper p-5 text-sm text-muted">No suppressions</p>
      )}
      {items && items.length > 0 && (
        <div className="divide-y overflow-hidden rounded-[2rem] border border-ink/15 bg-paper">
          {items.map((s) => (
            <div key={s.id} className="space-y-1 p-4 text-sm">
              <div className="flex flex-wrap items-center gap-3">
                <span className="font-medium">{s.rule_id}</span>
                <span className="text-muted">
                  suppressed {s.suppressed_count ?? 0} finding{s.suppressed_count === 1 ? "" : "s"}
                </span>
                <span className="flex-1" />
                {isAdmin && confirmId !== s.id && (
                  <button type="button" disabled={busy} onClick={() => setConfirmId(s.id)}
                    className="rounded-full border border-ink/25 px-4 py-1 disabled:opacity-50">Delete</button>
                )}
              </div>
              <p>{describeMatch(s)}</p>
              <p className="text-muted">
                Created by {s.created_by_email ?? s.created_by ?? "unknown"} on {fmtDate(s.created_at)}
              </p>
              {isAdmin && confirmId === s.id && (
                <div role="alertdialog" className="space-y-2 rounded-xl border border-ink/25 bg-sage-soft p-3">
                  <p>Delete this suppression? Matching findings in future runs will be queued again. Past findings do not change.</p>
                  <div className="flex gap-3">
                    <button type="button" disabled={busy} onClick={() => remove(s.id)}
                      className="rounded-full bg-ink px-5 py-1.5 text-mist disabled:opacity-50">Confirm delete</button>
                    <button type="button" disabled={busy} onClick={() => setConfirmId(null)}
                      className="rounded-full border border-ink/25 px-5 py-1.5">Cancel</button>
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
