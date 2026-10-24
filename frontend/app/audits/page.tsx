"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { StatusBadge } from "@/components/Badges";
import Shell, { useMe } from "@/components/Shell";
import { api, Dataset, Run } from "@/lib/api";

const TABLES = ["employees", "vendors", "purchase_orders", "invoices", "payments", "journal_entries"];

function Dashboard() {
  const me = useMe();
  const canWrite = me.role === "admin" || me.role === "auditor";
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [datasetId, setDatasetId] = useState("");
  const [scope, setScope] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [d, r] = await Promise.all([api.datasets(), api.runs()]);
    setDatasets(d);
    setRuns(r);
    setDatasetId((cur) => cur || d[0]?.id || "");
  }, []);
  useEffect(() => { load().catch((e) => setError(e.message)); }, [load]);

  async function upload(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    setError(null);
    try {
      await api.uploadDataset(new FormData(form));
      form.reset();
      await load();
    } catch (err) { setError((err as Error).message); }
  }

  async function start() {
    setError(null);
    try {
      await api.startRun(datasetId, scope.trim() || null);
      await load();
    } catch (err) { setError((err as Error).message); }
  }

  return (
    <div className="space-y-8">
      {error && <p className="rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}

      {canWrite && (
        <section className="space-y-3 rounded-lg border bg-white p-5">
          <h2 className="font-semibold">Upload dataset</h2>
          <form onSubmit={upload} className="grid gap-2 text-sm">
            <input name="name" placeholder="Dataset name" required className="rounded border px-3 py-2" />
            {TABLES.map((t) => (
              <label key={t} className="flex items-center gap-3">
                <span className="w-36 text-slate-500">{t}.csv</span>
                <input type="file" name={t} accept=".csv" required />
              </label>
            ))}
            <label className="flex items-center gap-3">
              <span className="w-36 text-slate-500">audit_logs.csv</span>
              <input type="file" name="audit_logs" accept=".csv" />
            </label>
            <button className="w-fit rounded bg-slate-900 px-4 py-2 text-white">Upload</button>
          </form>

          <h2 className="pt-2 font-semibold">Start audit</h2>
          <div className="flex flex-wrap gap-2 text-sm">
            <select value={datasetId} onChange={(e) => setDatasetId(e.target.value)} className="rounded border px-3 py-2">
              {datasets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
            <input value={scope} onChange={(e) => setScope(e.target.value)}
              placeholder="Scope (optional), e.g. approval controls" className="min-w-64 flex-1 rounded border px-3 py-2" />
            <button disabled={!datasetId} onClick={start} className="rounded bg-slate-900 px-4 py-2 text-white disabled:opacity-40">
              Run audit
            </button>
          </div>
        </section>
      )}

      <section>
        <h2 className="mb-2 font-semibold">Audit runs</h2>
        <div className="divide-y rounded-lg border bg-white">
          {runs.length === 0 && <p className="p-4 text-sm text-slate-500">No audits yet.</p>}
          {runs.map((r) => (
            <Link key={r.id} href={`/runs/${r.id}`} className="flex items-center gap-4 p-4 text-sm hover:bg-slate-50">
              <StatusBadge status={r.status} />
              <span className="flex-1 truncate">{r.scope ?? "Full audit"}</span>
              <span className="text-slate-500">{new Date(r.created_at).toLocaleString()}</span>
            </Link>
          ))}
        </div>
      </section>
    </div>
  );
}

export default function Page() {
  return <Shell><Dashboard /></Shell>;
}
