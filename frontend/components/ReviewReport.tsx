"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Kpi, KpiGrid } from "@/components/KpiGrid";
import ReportText from "@/components/ReportText";
import { api, Run } from "@/lib/api";

const BUSY = ["resuming", "reporting"];
const POLL_MS = 4000;

type Counts = {
  records: number; flagged: number; confirmed: number; rejected: number; open: number; value_flagged: number;
};

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

function kpis(c: Counts): Kpi[] {
  return [
    { id: "records", label: "Records checked", value: c.records.toLocaleString("en-US"), hint: "across all tables" },
    { id: "flagged", label: "Findings flagged", value: String(c.flagged), hint: `worth ${usd.format(c.value_flagged)}` },
    { id: "confirmed", label: "Confirmed", value: String(c.confirmed), hint: "by a reviewer" },
    { id: "rejected", label: "Rejected", value: String(c.rejected), hint: `false positives · ${c.open} open, no review needed` },
  ];
}

export default function ReviewReport({ refreshKey }: { refreshKey: number }) {
  const [run, setRun] = useState<Run | null>(null);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const runs = await api.runs();
    setBusy(runs.some((r) => BUSY.includes(r.status)));
    const latest = runs.find((r) => r.status === "completed");
    setRun(latest ? await api.run(latest.id) : null);
    setLoaded(true);
  }, []);

  useEffect(() => { load().catch((e) => setError((e as Error).message)); }, [load, refreshKey]);

  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(() => { load().catch(() => {}); }, POLL_MS);
    return () => clearInterval(timer);
  }, [busy, load]);

  const counts = run?.summary && typeof run.summary.flagged === "number" ? (run.summary as unknown as Counts) : null;

  return (
    <section aria-labelledby="report" className="space-y-4">
      <h2 id="report" className="text-2xl">Latest report</h2>
      {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</p>}
      {!loaded && !error && <p className="text-sm text-muted">Loading…</p>}
      {busy && <p className="text-sm text-muted">An audit is writing its report…</p>}
      {loaded && !run && !busy && <p className="text-sm text-muted">No completed audit yet.</p>}
      {run && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="text-lg font-medium">{run.scope ?? "Full audit"}</h3>
            <span className="text-sm text-muted">
              {run.dataset_name ?? "Dataset"} · started {new Date(run.created_at).toLocaleString()}
            </span>
          </div>
          {counts && <KpiGrid items={kpis(counts)} label="Report figures" />}
          {run.report && (
            <div className="rounded-[2rem] border border-ink/15 bg-paper p-6">
              <ReportText text={run.report} />
            </div>
          )}
          <Link href={`/runs/${run.id}`} className="inline-block text-sm font-medium underline underline-offset-2">
            Open run details
          </Link>
        </div>
      )}
    </section>
  );
}
