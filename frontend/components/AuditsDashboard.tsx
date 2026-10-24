"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { SeverityBadge, StatusBadge } from "@/components/Badges";
import { Kpi, KpiGrid } from "@/components/KpiGrid";
import StartAudit from "@/components/StartAudit";
import { api, AuditsSummary, Dataset, Run } from "@/lib/api";

const ACTIVE = ["queued", "planning", "detecting", "reporting", "resuming"];
const NO_COUNT = ["queued", "planning", "detecting", "failed"];
const POLL_MS = 4000;

const money = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2,
});

function started(iso: string): string {
  const d = new Date(iso);
  const time = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 86_400_000);
  if (days === 0) return `Today, ${time}`;
  if (days === 1) return `Yesterday, ${time}`;
  if (days < 7) return `${d.toLocaleDateString([], { weekday: "short" })}, ${time}`;
  return d.toLocaleDateString([], { day: "numeric", month: "short" });
}

function kpis(s: AuditsSummary): Kpi[] {
  const diff = s.runs_this_month - s.runs_last_month;
  return [
    {
      id: "runs_month", label: "Audits run this month", value: String(s.runs_this_month),
      hint: diff === 0 ? "same as last month" : `${Math.abs(diff)} ${diff > 0 ? "more" : "fewer"} than last month`,
    },
    {
      id: "open_findings", label: "Open findings", value: String(s.open_findings),
      hint: `across ${s.datasets} dataset${s.datasets === 1 ? "" : "s"}`,
    },
    { id: "awaiting_review", label: "Awaiting review", value: String(s.awaiting_review), hint: "high severity only" },
    { id: "value_flagged", label: "Estimated value flagged", value: money.format(s.value_flagged), hint: "sum of flagged amounts" },
  ];
}

export default function AuditsDashboard() {
  const [summary, setSummary] = useState<AuditsSummary | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  const load = useCallback(async () => {
    const [s, r, d] = await Promise.all([api.auditsSummary(), api.runs(), api.datasets()]);
    setSummary(s);
    setRuns(r);
    setDatasets(d);
  }, []);

  useEffect(() => { load().catch((e) => setError(e.message)); }, [load]);

  // Keep the numbers current while an audit is running.
  const active = runs.some((r) => ACTIVE.includes(r.status));
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => { load().catch(() => {}); }, POLL_MS);
    return () => clearInterval(timer);
  }, [active, load]);

  const rules = summary?.by_rule ?? [];
  const max = Math.max(...rules.map((r) => r.count), 1);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-4xl">Audits</h1>
        <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open}
          className="rounded-full bg-ink px-5 py-2 text-sm text-mist hover:bg-ink/85">
          {open ? "Close" : "Start audit"}
        </button>
      </div>

      {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</p>}

      {open && <StartAudit datasets={datasets} onImported={load} />}

      {summary && <KpiGrid items={kpis(summary)} label="Audit key figures" />}

      <section aria-labelledby="by-rule" className="rounded-[2rem] border border-ink/15 bg-paper p-5">
        <h2 id="by-rule" className="mb-4 text-2xl">Findings by rule</h2>
        {rules.length === 0 ? (
          <p className="text-sm text-muted">
            {summary ? "No findings yet. Start an audit to see results here." : "Loading…"}
          </p>
        ) : (
          <ul className="space-y-3">
            {rules.map((r) => (
              <li key={r.rule_id} className="grid grid-cols-1 items-center gap-1 text-sm sm:grid-cols-[13rem_1fr_auto] sm:gap-4">
                <span className="truncate font-medium">{r.rule_id}</span>
                <div className="h-3 overflow-hidden rounded-full bg-sage-soft" role="img"
                  aria-label={`${r.rule_id}: ${r.count} findings`}>
                  <div className="h-full rounded-full bg-ink" style={{ width: `${(r.count / max) * 100}%` }} />
                </div>
                <span className="flex items-center gap-2">
                  <span className="w-6 text-right tabular-nums">{r.count}</span>
                  <SeverityBadge severity={r.severity} />
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="recent-runs" className="rounded-[2rem] border border-ink/15 bg-paper p-5">
        <h2 id="recent-runs" className="mb-3 text-2xl">Recent runs</h2>
        {runs.length === 0 ? (
          <p className="text-sm text-muted">{summary ? "No audits yet." : "Loading…"}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[36rem] text-left text-sm">
              <thead className="text-muted">
                <tr>
                  <th scope="col" className="py-2 pr-4 font-medium">Run</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Dataset</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Status</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Findings</th>
                  <th scope="col" className="py-2 font-medium">Started</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {runs.slice(0, 7).map((r) => (
                  <tr key={r.id}>
                    <td className="py-2.5 pr-4 font-medium">
                      <Link href={`/runs/${r.id}`} className="underline-offset-2 hover:underline">{r.scope ?? "Full audit"}</Link>
                    </td>
                    <td className="py-2.5 pr-4 text-muted">{r.dataset_name ?? "—"}</td>
                    <td className="py-2.5 pr-4"><StatusBadge status={r.status} /></td>
                    <td className="py-2.5 pr-4 text-right tabular-nums">
                      {NO_COUNT.includes(r.status) ? "—" : r.findings_count ?? 0}
                    </td>
                    <td className="py-2.5 whitespace-nowrap text-muted">{started(r.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
