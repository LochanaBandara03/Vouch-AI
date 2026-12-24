"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import ConfirmDialog from "@/components/ConfirmDialog";
import Shell from "@/components/Shell";
import { api, BillSummary, Dataset } from "@/lib/api";

const STATUS_STYLE: Record<string, string> = {
  uploaded: "bg-slate-100 text-slate-700",
  extracting: "bg-amber-100 text-amber-800",
  needs_review: "bg-blue-100 text-blue-800",
  confirmed: "bg-emerald-100 text-emerald-800",
  rejected: "bg-red-100 text-red-800",
  failed: "bg-red-100 text-red-900",
};

function BillsWorkspace() {
  const [bills, setBills] = useState<BillSummary[]>([]);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [targetMode, setTargetMode] = useState<"new" | "existing">("new");
  const [datasetName, setDatasetName] = useState("");
  const [datasetId, setDatasetId] = useState("");
  const [uploading, setUploading] = useState(false);
  const [promoting, setPromoting] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [vendorSource, setVendorSource] = useState("");
  const [askConfirm, setAskConfirm] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [b, ds] = await Promise.all([api.bills(), api.datasets()]);
      setBills(b);
      // A selected bill may have been deleted or changed since it was ticked.
      const usable = new Set(b.filter((x) => x.status === "confirmed").map((x) => x.bill_id));
      setSelected((prev) => prev.filter((id) => usable.has(id)));
      setDatasets(ds);
      if (ds.length && !datasetId) setDatasetId(ds[0].id);
    } catch (e) {
      setErr((e as Error).message);
    }
  }, [datasetId]);

  useEffect(() => {
    load();
  }, [load]);

  // Poll while any document is still extracting
  useEffect(() => {
    const active = bills.some((b) => b.status === "uploaded" || b.status === "extracting");
    if (!active) return;
    const t = setInterval(load, 2500);
    return () => clearInterval(t);
  }, [bills, load]);

  async function onUploadFiles(fileList: FileList | null) {
    if (!fileList || fileList.length === 0) return;
    setErr(null);
    setMsg(null);
    setUploading(true);
    try {
      const form = new FormData();
      Array.from(fileList).forEach((f) => form.append("files", f));
      const res = await api.uploadBills(form);
      const dupCount = res.documents.filter((d) => d.duplicate).length;
      setMsg(
        `Queued ${res.documents.length} file(s) for OCR extraction` +
          (dupCount ? ` (${dupCount} duplicate file(s) matched existing records)` : "")
      );
      await load();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setUploading(false);
    }
  }

  async function onConfirmClean() {
    setAskConfirm(false);
    setErr(null);
    setMsg(null);
    setConfirming(true);
    try {
      const res = await api.confirmCleanBills(cleanIds);
      const skipped = cleanIds.length - res.confirmed.length;
      setMsg(
        `Confirmed ${res.confirmed.length} invoice(s).` +
          (skipped ? ` ${skipped} changed in the meantime and still need review.` : "")
      );
      await load();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setConfirming(false);
    }
  }

  function toggleSelect(billId: string) {
    setSelected((prev) => (prev.includes(billId) ? prev.filter((x) => x !== billId) : [...prev, billId]));
  }

  function selectAllConfirmed() {
    const ids = bills.filter((b) => b.status === "confirmed" && b.bill_id).map((b) => b.bill_id!);
    setSelected(ids.slice(0, 1000)); // the most one download accepts
  }

  async function onDownload(kind: "audit" | "full") {
    setErr(null);
    setMsg(null);
    setDownloading(true);
    try {
      const blob = await api.exportBills(selected, kind, vendorSource);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = kind === "audit" ? "invoices.csv" : "invoices_full.csv";
      link.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setDownloading(false);
    }
  }

  async function onPromote(e: React.FormEvent) {
    e.preventDefault();
    if (!selected.length) return setErr("Select at least one confirmed bill to promote.");
    if (targetMode === "new" && !datasetName.trim()) return setErr("Enter a name for the new dataset.");
    if (targetMode === "existing" && !datasetId) return setErr("Select a target dataset.");

    setErr(null);
    setMsg(null);
    setPromoting(true);
    try {
      const res = await api.promoteBills(
        selected,
        targetMode === "new" ? { dataset_name: datasetName.trim() } : { dataset_id: datasetId }
      );
      setMsg(
        `Promoted ${res.promoted_count} confirmed invoice(s) into dataset "${res.dataset_name}" (invoices: ${res.row_counts.invoices ?? res.promoted_count}).`
      );
      setSelected([]);
      setDatasetName("");
      await load();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setPromoting(false);
    }
  }

  const confirmedCount = bills.filter((b) => b.status === "confirmed").length;
  const clean = bills.filter((b) => b.clean).slice(0, 1000);
  const cleanIds = clean.map((b) => b.document_id);
  const cleanList = clean
    .map((b) => `${b.vendor_name} · ${b.invoice_number} · ${b.currency} ${b.total?.toFixed(2)}`)
    .join("\n");
  const toReview = bills.filter((b) => b.status === "needs_review").length;

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-3xl">Bulk Invoice &amp; Bill OCR Import</h1>
          <p className="mt-1 text-sm text-muted">
            Upload PDF or image invoices in bulk, extract fields via local text-layer + RapidOCR, review, and promote into an audit dataset.
          </p>
        </div>
        <label className="cursor-pointer rounded-full bg-ink px-5 py-2.5 text-sm font-medium text-mist hover:bg-ink/85">
          {uploading ? "Uploading…" : "Upload PDFs / Images (up to 20)"}
          <input
            type="file"
            multiple
            accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
            className="hidden"
            disabled={uploading}
            onChange={(e) => onUploadFiles(e.target.files)}
          />
        </label>
      </div>

      {err && <p className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{err}</p>}
      {msg && <p className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900">{msg}</p>}

      {cleanIds.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-ink/15 bg-paper p-5">
          <p className="text-sm text-muted">
            {cleanIds.length} of {toReview} invoice(s) waiting for review have no warnings and no doubtful fields.
          </p>
          <button
            type="button"
            onClick={() => setAskConfirm(true)}
            disabled={confirming}
            className="rounded-full bg-ink px-5 py-2 text-sm font-medium text-mist hover:bg-ink/85 disabled:opacity-40"
          >
            Confirm {cleanIds.length} with no warnings
          </button>
        </div>
      )}
      <ConfirmDialog
        open={askConfirm}
        title="Confirm without opening?"
        message={`These ${clean.length} will be marked confirmed using the extracted values:\n\n${cleanList}`}
        confirmLabel="Confirm"
        onConfirm={onConfirmClean}
        onCancel={() => setAskConfirm(false)}
      />

      {confirmedCount > 0 && (
        <form onSubmit={onPromote} className="rounded-2xl border border-ink/15 bg-paper p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="font-medium text-ink">Use Confirmed Bills</h2>
              <p className="text-xs text-muted">
                Selected {selected.length} of {confirmedCount} confirmed bill(s). Uses subtotal (net) as invoice amount.
              </p>
            </div>
            <button
              type="button"
              onClick={selectAllConfirmed}
              className="text-xs font-medium text-ink underline underline-offset-2"
            >
              Select all confirmed ({confirmedCount})
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-3 text-sm">
            <label className="flex items-center gap-2">
              Vendor IDs from
              <select
                value={vendorSource}
                onChange={(e) => setVendorSource(e.target.value)}
                className="rounded-lg border border-ink/20 bg-white px-3 py-1.5 text-sm"
              >
                <option value="">no vendor list (temporary IDs)</option>
                {datasets.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              onClick={() => onDownload("audit")}
              disabled={downloading || selected.length === 0}
              className="ml-auto rounded-full border border-ink/30 px-5 py-2 text-sm font-medium text-ink hover:bg-ink/5 disabled:opacity-40"
            >
              Download invoices.csv
            </button>
            <button
              type="button"
              onClick={() => onDownload("full")}
              disabled={downloading || selected.length === 0}
              className="rounded-full border border-ink/30 px-5 py-2 text-sm font-medium text-ink hover:bg-ink/5 disabled:opacity-40"
            >
              Download all details
            </button>
          </div>
          <p className="text-xs text-muted">
            invoices.csv goes into the audit upload form with your other files and must be in one currency. Amounts are
            before tax; if no subtotal or tax was found, the total is used. A vendor not found in the chosen dataset gets
            a temporary ID starting NEW-. The audit does not flag an invoice for that alone.
          </p>

          <div className="flex flex-wrap items-center gap-4 border-t border-ink/10 pt-4 text-sm">
            <label className="flex items-center gap-2">
              <input type="radio" checked={targetMode === "new"} onChange={() => setTargetMode("new")} />
              Create new dataset
            </label>
            <label className="flex items-center gap-2">
              <input type="radio" checked={targetMode === "existing"} onChange={() => setTargetMode("existing")} />
              Add to existing dataset
            </label>

            {targetMode === "new" ? (
              <input
                type="text"
                placeholder="e.g. Q4 OCR Invoices"
                value={datasetName}
                onChange={(e) => setDatasetName(e.target.value)}
                className="rounded-lg border border-ink/20 bg-white px-3 py-1.5 text-sm"
              />
            ) : (
              <select
                value={datasetId}
                onChange={(e) => setDatasetId(e.target.value)}
                className="rounded-lg border border-ink/20 bg-white px-3 py-1.5 text-sm"
              >
                {datasets.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} ({d.row_counts?.invoices ?? 0} invoices)
                  </option>
                ))}
              </select>
            )}

            <button
              type="submit"
              disabled={promoting || selected.length === 0}
              className="ml-auto rounded-full bg-ink px-5 py-2 text-sm font-medium text-mist hover:bg-ink/85 disabled:opacity-40"
            >
              {promoting ? "Promoting…" : `Promote ${selected.length} to Dataset`}
            </button>
          </div>
        </form>
      )}

      <div className="overflow-x-auto rounded-2xl border border-ink/15 bg-paper">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-ink/10 text-xs uppercase text-muted">
            <tr>
              <th className="p-3 w-8"></th>
              <th className="p-3">File</th>
              <th className="p-3">Status</th>
              <th className="p-3">Vendor</th>
              <th className="p-3">Invoice #</th>
              <th className="p-3">Date</th>
              <th className="p-3 text-right">Subtotal / Total</th>
              <th className="p-3">Checks</th>
              <th className="p-3">Dataset</th>
              <th className="p-3"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ink/10">
            {bills.length === 0 ? (
              <tr>
                <td colSpan={10} className="p-8 text-center text-muted">
                  No invoices uploaded yet. Upload PDFs or images above to begin OCR extraction.
                </td>
              </tr>
            ) : (
              bills.map((b) => (
                <tr key={b.document_id} className="hover:bg-ink/[0.02]">
                  <td className="p-3">
                    {b.status === "confirmed" && b.bill_id && (
                      <input
                        type="checkbox"
                        checked={selected.includes(b.bill_id)}
                        onChange={() => toggleSelect(b.bill_id!)}
                      />
                    )}
                  </td>
                  <td className="p-3 font-medium">
                    <Link href={`/bills/${b.document_id}`} className="underline underline-offset-2 hover:text-ink">
                      {b.file_name}
                    </Link>
                    <div className="text-xs text-muted">{b.page_count} page(s)</div>
                  </td>
                  <td className="p-3">
                    <span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-medium ${STATUS_STYLE[b.status] ?? "bg-slate-100"}`}>
                      {b.status}
                    </span>
                    {b.error && <div className="mt-1 text-xs text-red-700">{b.error}</div>}
                  </td>
                  <td className="p-3">{b.vendor_name ?? <span className="text-muted">—</span>}</td>
                  <td className="p-3 font-mono text-xs">{b.invoice_number ?? "—"}</td>
                  <td className="p-3 text-xs">{b.invoice_date ?? "—"}</td>
                  <td className="p-3 text-right font-mono text-xs">
                    {b.subtotal != null ? `${b.currency ?? ""} ${b.subtotal.toFixed(2)}` : "—"}
                    {b.total != null && (
                      <div className="text-[11px] text-muted">Total: {b.total.toFixed(2)}</div>
                    )}
                  </td>
                  <td className="p-3 text-xs">
                    {b.blocking_checks > 0 && <span className="mr-2 font-medium text-red-700">{b.blocking_checks} block</span>}
                    {b.warning_checks > 0 && <span className="text-amber-700">{b.warning_checks} warn</span>}
                    {b.blocking_checks === 0 && b.warning_checks === 0 && <span className="text-emerald-700">OK</span>}
                  </td>
                  <td className="p-3 text-xs">
                    {b.promoted_invoice_id ? (
                      <span className="rounded bg-emerald-50 px-2 py-0.5 text-emerald-800">{b.promoted_invoice_id}</span>
                    ) : (
                      <span className="text-muted">—</span>
                    )}
                  </td>
                  <td className="p-3 text-right">
                    <Link href={`/bills/${b.document_id}`} className="text-xs font-medium text-ink underline underline-offset-2">
                      Review
                    </Link>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function BillsPage() {
  return (
    <Shell>
      <BillsWorkspace />
    </Shell>
  );
}
