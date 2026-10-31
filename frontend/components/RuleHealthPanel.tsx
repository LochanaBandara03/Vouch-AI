"use client";

import { useEffect, useState } from "react";
import { api, RuleHealth } from "@/lib/api";

const DAYS = 30;

export default function RuleHealthPanel({ refreshKey = 0 }: { refreshKey?: number }) {
  const [open, setOpen] = useState(false);
  const [health, setHealth] = useState<RuleHealth | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    api.ruleHealth(DAYS).then((h) => { setHealth(h); setError(null); }).catch((e) => setError((e as Error).message));
  }, [open, refreshKey]);

  const rules = health?.rules ?? [];

  return (
    <details open={open} onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)}
      className="rounded-[2rem] border border-ink/15 bg-paper p-5 text-sm">
      <summary className="cursor-pointer font-medium">Rule health, last {DAYS} days</summary>
      <div className="mt-3 space-y-3">
        {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</p>}
        {health === null && !error && <p className="text-muted">Loading…</p>}
        {health && (
          <>
            {health.note && <p className="text-muted">{health.note}</p>}
            <p className="text-muted">
              Bulk decisions (Confirm all, Reject all) are not counted in the decided totals or precision
              {health.excluded_bulk ? `; ${health.excluded_bulk} were left out in this period` : ""}.
            </p>
            {rules.length === 0 ? (
              <p className="text-muted">No findings or reviews in this period yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left">
                  <thead>
                    <tr className="text-xs text-muted">
                      <th className="py-1 pr-4 font-medium">Rule</th>
                      <th className="px-2 py-1 text-right font-medium">Flagged</th>
                      <th className="px-2 py-1 text-right font-medium">Confirmed</th>
                      <th className="px-2 py-1 text-right font-medium">Rejected</th>
                      <th className="px-2 py-1 text-right font-medium">Pending</th>
                      <th className="px-2 py-1 text-right font-medium">Suppressed</th>
                      <th className="py-1 pl-4 text-right font-medium">Precision</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ink/10">
                    {rules.map((r) => (
                      <tr key={r.rule_id} title={r.description ?? undefined}>
                        <td className="py-1.5 pr-4 font-medium">{r.rule_id}</td>
                        <td className="px-2 py-1.5 text-right tabular-nums">{r.flagged ?? 0}</td>
                        <td className="px-2 py-1.5 text-right tabular-nums">{r.confirmed ?? 0}</td>
                        <td className="px-2 py-1.5 text-right tabular-nums">{r.rejected ?? 0}</td>
                        <td className="px-2 py-1.5 text-right tabular-nums">{r.pending ?? 0}</td>
                        <td className="px-2 py-1.5 text-right tabular-nums">{r.suppressed ?? 0}</td>
                        <td className="py-1.5 pl-4 text-right tabular-nums">
                          {typeof r.precision === "number" ? `${Math.round(r.precision * 100)}%` : <span className="text-muted">no decisions yet</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </div>
    </details>
  );
}
