"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { StatusBadge } from "@/components/Badges";
import SampleAudits from "@/components/SampleAudits";
import Shell, { useMe } from "@/components/Shell";
import { api, Dataset, Run } from "@/lib/api";

// Set to false to show the live audits page (upload, start run, run list) instead of the placeholder dashboard.
const SHOW_SAMPLE_DASHBOARD = true;

const TABLES = ["employees", "vendors", "purchase_orders", "invoices", "payments", "journal_entries"];

function Dashboard() {
  const me = useMe();
  const router = useRouter();
  const canWrite = me.role === "admin" || me.role === "auditor";
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [datasetId, setDatasetId] = useState("");
  const [scope, setScope] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const [d, r] = await Promise.all([api.datasets(), api.runs()]);
    setDatasets(d);
    setRuns(r);
    setDatasetId((cur) => cur || d[0]?.id || "");
  }, []);
  useEffect(() => { load().catch((e) => setError(e.message)); }, [load]);

  async function upload(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const form = e.currentTarget;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const created = await api.uploadDataset(new FormData(form));
      form.reset();
      await load();
      setDatasetId(created.id);
      setNotice(`Dataset "${created.name}" uploaded and selected.`);
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }

  async function start() {
    if (busy || !datasetId) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const run = await api.startRun(datasetId, scope.trim() || null);
      router.push(`/runs/${run.id}`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <div className="space-y-8">
      {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</p>}
      {notice && <p role="status" className="rounded-xl bg-sage-soft p-3 text-sm text-ink">{notice}</p>}

      {canWrite && (
        <section className="space-y-3 rounded-[2rem] border border-ink/15 bg-paper p-5">
          <h2 className="font-semibold">Upload dataset</h2>
          <form onSubmit={upload} className="grid gap-2 text-sm">
            <input name="name" placeholder="Dataset name" aria-label="Dataset name" required className="rounded-full border border-ink/25 bg-mist px-4 py-2" />
            {TABLES.map((t) => (
              <label key={t} className="flex items-center gap-3">
                <span className="w-36 text-muted">{t}.csv</span>
                <input type="file" name={t} accept=".csv" required aria-label={`${t}.csv file`} />
              </label>
            ))}
            <label className="flex items-center gap-3">
              <span className="w-36 text-muted">audit_logs.csv</span>
              <input type="file" name="audit_logs" accept=".csv" aria-label="audit_logs.csv file (optional)" />
            </label>
            <button disabled={busy} className="w-fit rounded-full bg-ink px-5 py-2 text-mist hover:bg-ink/85 disabled:opacity-40">
              {busy ? "Working…" : "Upload"}
            </button>
          </form>

          <h2 className="pt-2 font-semibold">Start audit</h2>
          <div className="flex flex-wrap gap-2 text-sm">
            <select value={datasetId} onChange={(e) => setDatasetId(e.target.value)} aria-label="Dataset" className="rounded-full border border-ink/25 bg-mist px-4 py-2">
              {datasets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
            <input value={scope} onChange={(e) => setScope(e.target.value)}
              placeholder="Scope (optional), e.g. approval controls" aria-label="Scope (optional)" className="min-w-0 flex-1 rounded-full border border-ink/25 bg-mist px-4 py-2 sm:min-w-64" />
            <button disabled={!datasetId || busy} onClick={start} className="rounded-full bg-ink px-5 py-2 text-mist hover:bg-ink/85 disabled:opacity-40">
              Run audit
            </button>
          </div>
        </section>
      )}

      <section>
        <h2 className="mb-2 font-semibold">Audit runs</h2>
        <div className="divide-y overflow-hidden rounded-[2rem] border border-ink/15 bg-paper">
          {runs.length === 0 && <p className="p-4 text-sm text-muted">No audits yet.</p>}
          {runs.map((r) => (
            <Link key={r.id} href={`/runs/${r.id}`} className="flex flex-wrap items-center gap-4 p-4 text-sm hover:bg-sage-soft">
              <StatusBadge status={r.status} />
              <span className="flex-1 truncate">{r.scope ?? "Full audit"}</span>
              <span className="text-muted">{new Date(r.created_at).toLocaleString()}</span>
            </Link>
          ))}
        </div>
      </section>
    </div>
  );
}

export default function Page() {
  return <Shell>{SHOW_SAMPLE_DASHBOARD ? <SampleAudits /> : <Dashboard />}</Shell>;
}
