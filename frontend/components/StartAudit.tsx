"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import ConfirmedInvoices, { appendInvoices, useConfirmedInvoices } from "@/components/ConfirmedInvoices";
import { api, Dataset } from "@/lib/api";

const REQUIRED = ["employees", "vendors", "purchase_orders", "invoices", "payments", "journal_entries"];
const OPTIONAL = ["audit_logs"];

/** Import the CSVs, pick a dataset, then run a full audit. */
export default function StartAudit({ datasets, onImported }: { datasets: Dataset[]; onImported: () => Promise<void> }) {
  const router = useRouter();
  const [name, setName] = useState(() => `Dataset ${new Date().toLocaleDateString()}`);
  const [files, setFiles] = useState<Record<string, File>>({});
  const [ignored, setIgnored] = useState<string[]>([]);
  const [datasetId, setDatasetId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const confirmed = useConfirmedInvoices(files.vendors, files.invoices);

  // Ticked invoices stand in for invoices.csv.
  const optional = confirmed.selected.length ? [...OPTIONAL, "invoices"] : OPTIONAL;
  const missing = REQUIRED.filter((t) => !files[t] && !optional.includes(t));
  const selected = datasetId || datasets[0]?.id || "";

  // The import button can be far below the message, so bring a new error into view.
  const errorRef = useRef<HTMLParagraphElement>(null);
  useEffect(() => { if (error) errorRef.current?.scrollIntoView({ block: "nearest" }); }, [error]);

  // Each pick adds to what is already chosen, so files can be added one at a time or in a batch.
  function pick(input: HTMLInputElement) {
    const found: Record<string, File> = {};
    const skipped: string[] = [];
    for (const f of Array.from(input.files ?? [])) {
      const table = f.name.toLowerCase().replace(/\.csv$/, "");
      if ([...REQUIRED, ...OPTIONAL].includes(table)) found[table] = f;
      else skipped.push(f.name);
    }
    setFiles((prev) => ({ ...prev, ...found }));
    setIgnored((prev) => [...new Set([...prev, ...skipped])]);
    input.value = ""; // lets the same file be picked again
  }

  function clearFiles() {
    setFiles({});
    setIgnored([]);
  }

  async function importData(e: React.FormEvent) {
    e.preventDefault();
    if (busy || missing.length || !confirmed.ready) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const form = new FormData();
      form.append("name", name.trim());
      for (const [table, file] of Object.entries(files)) form.append(table, file);
      if (confirmed.selected.length) appendInvoices(form, confirmed.selected, confirmed.picks);
      const created = await api.uploadDataset(form);
      await onImported();
      setDatasetId(created.id);
      setFiles({});
      setIgnored([]);
      confirmed.imported();
      setNotice(`"${created.name}" imported and selected. Run the audit below.`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function run() {
    if (busy || !selected) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const started = await api.startRun(selected, null);
      router.push(`/runs/${started.id}`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  const field = "rounded-full border border-ink/25 bg-mist px-4 py-2 text-sm";
  const button = "rounded-full bg-ink px-5 py-2 text-sm text-mist hover:bg-ink/85 disabled:opacity-40";

  return (
    <section aria-label="Start an audit" className="space-y-5 rounded-[2rem] border border-ink/15 bg-paper p-5">
      {error && <p ref={errorRef} role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</p>}
      {notice && <p role="status" className="rounded-xl bg-sage-soft p-3 text-sm text-ink">{notice}</p>}

      <form onSubmit={importData} className="space-y-3">
        <h2 className="text-2xl">1. Import data</h2>
        <p className="text-sm text-muted">
          Select all the CSV files at once. They are matched by file name, and other files such as
          labels.csv are ignored.
        </p>
        <div className="flex flex-wrap gap-2">
          <input value={name} onChange={(e) => setName(e.target.value)} required aria-label="Dataset name"
            placeholder="Dataset name" className={`${field} min-w-0 flex-1 sm:min-w-64`} />
          <label className="cursor-pointer rounded-full border border-ink/25 bg-mist px-4 py-2 text-sm hover:bg-sage-soft focus-within:ring-2 focus-within:ring-ink">
            Choose files
            <input type="file" multiple accept=".csv" aria-label="Choose CSV files" disabled={busy} onChange={(e) => pick(e.currentTarget)}
              className="sr-only" />
          </label>
          {Object.keys(files).length > 0 && (
            <button type="button" onClick={clearFiles} disabled={busy} className="px-2 text-sm text-muted underline underline-offset-2 hover:text-ink">
              Clear
            </button>
          )}
        </div>
        <ul className="flex flex-wrap gap-2 text-xs" aria-label="Files found">
          {[...REQUIRED, ...OPTIONAL].map((t) => (
            <li key={t} className={`rounded-full px-2.5 py-0.5 ${files[t] ? "bg-sage text-ink" : "border border-ink/25 text-muted"}`}>
              {t}.csv{optional.includes(t) ? " (optional)" : ""}{files[t] ? " ✓" : ""}
            </li>
          ))}
        </ul>
        {ignored.length > 0 && <p className="text-xs text-muted">Ignored: {ignored.join(", ")}</p>}
        <ConfirmedInvoices state={confirmed} disabled={busy} />
        <button disabled={busy || missing.length > 0 || !confirmed.ready || !name.trim()} className={button}>
          {busy ? "Working…" : missing.length ? `Missing ${missing.length} file${missing.length > 1 ? "s" : ""}` : "Import dataset"}
        </button>
      </form>

      <div className="space-y-3 border-t border-ink/10 pt-5">
        <h2 className="text-2xl">2. Run the audit</h2>
        {datasets.length === 0 ? (
          <p className="text-sm text-muted">Import a dataset first.</p>
        ) : (
          <div className="flex flex-wrap gap-2">
            <select value={selected} onChange={(e) => setDatasetId(e.target.value)} aria-label="Dataset" className={field}>
              {datasets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
            <button type="button" disabled={busy || !selected} onClick={run} className={button}>Run audit</button>
          </div>
        )}
      </div>
    </section>
  );
}
