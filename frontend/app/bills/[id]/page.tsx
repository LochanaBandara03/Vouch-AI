"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import Shell from "@/components/Shell";
import { api, BillDetail, fetchBillBlob } from "@/lib/api";

const EDITABLE_FIELDS: { key: string; label: string; type?: string }[] = [
  { key: "vendor_name", label: "Vendor name" },
  { key: "vendor_tax_id", label: "Vendor tax ID" },
  { key: "invoice_number", label: "Invoice number" },
  { key: "invoice_date", label: "Invoice date", type: "date" },
  { key: "due_date", label: "Due date", type: "date" },
  { key: "currency", label: "Currency (ISO 4217)" },
  { key: "subtotal", label: "Subtotal (net)", type: "number" },
  { key: "tax_amount", label: "Tax amount", type: "number" },
  { key: "total", label: "Total", type: "number" },
  { key: "po_reference", label: "PO reference" },
  { key: "bank_iban", label: "Bank IBAN" },
  { key: "bank_account", label: "Bank account" },
  { key: "bank_swift", label: "Bank SWIFT/BIC" },
];

function BillReviewDetail({ documentId }: { documentId: string }) {
  const [detail, setDetail] = useState<BillDetail | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [pageNum, setPageNum] = useState(1);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [overrideNote, setOverrideNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const d = await api.bill(documentId);
      setErr(null);
      setDetail(d);
      if (d.bill) {
        const next: Record<string, string> = {};
        for (const f of EDITABLE_FIELDS) {
          const val = (d.bill as Record<string, unknown>)[f.key];
          next[f.key] = val != null ? String(val) : "";
        }
        setForm(next);
      }
    } catch (e) {
      setErr((e as Error).message);
    }
  }, [documentId]);

  useEffect(() => {
    load();
  }, [load]);

  const status = detail?.document.status;
  useEffect(() => {
    if (status !== "uploaded" && status !== "extracting") return;
    const timer = setInterval(load, 2500);
    return () => clearInterval(timer);
  }, [status, load]);

  useEffect(() => {
    let revoked = false;
    let url: string | null = null;
    fetchBillBlob(`/bills/${documentId}/pages/${pageNum}`)
      .then((u) => {
        if (revoked) return URL.revokeObjectURL(u);
        url = u;
        setPreviewUrl(u);
      })
      .catch(() => setPreviewUrl(null));
    return () => {
      revoked = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [documentId, pageNum]);

  async function saveEdits(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const payload: Record<string, unknown> = {};
      for (const f of EDITABLE_FIELDS) {
        const raw = form[f.key]?.trim() ?? "";
        if (raw === "") {
          payload[f.key] = null;
        } else if (f.type === "number") {
          payload[f.key] = Number(raw);
        } else {
          payload[f.key] = raw;
        }
      }
      await api.patchBill(documentId, payload);
      setMsg("Saved corrections and re-ran validation checks.");
      await load();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function onConfirm() {
    setBusy(true);
    setErr(null);
    try {
      await api.confirmBill(documentId, overrideNote);
      setMsg("Bill confirmed. You can now promote it into a dataset from the Bills page.");
      await load();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function onReject() {
    setBusy(true);
    setErr(null);
    try {
      await api.rejectBill(documentId);
      setMsg("Bill marked as rejected.");
      await load();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function onReextract() {
    setBusy(true);
    setErr(null);
    try {
      await api.reextractBill(documentId);
      setMsg("Re-extraction queued.");
      // The background task sets the status after this response, so reloading now would show the old one.
      setDetail((d) => (d ? { ...d, document: { ...d.document, status: "extracting" } } : d));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!detail) {
    if (!err) return <p className="text-sm text-muted">Loading bill…</p>;
    return (
      <div className="space-y-3">
        <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{err}</p>
        <Link href="/bills" className="text-xs text-muted underline underline-offset-2 hover:text-ink">
          ← Back to Bills
        </Link>
      </div>
    );
  }

  const { document: doc, bill, lines, extraction } = detail;
  const checks = bill?.checks ?? [];
  const hasBlocking = checks.some((c) => c.severity === "block");
  // Confirm sends the saved bill, not the form, so unsaved corrections would be lost for good.
  const unsaved = !!bill && EDITABLE_FIELDS.some(
    (f) => (form[f.key] ?? "") !== String((bill as Record<string, unknown>)[f.key] ?? ""));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <Link href="/bills" className="text-xs text-muted underline underline-offset-2 hover:text-ink">
            ← Back to Bills
          </Link>
          <h1 className="mt-1 font-serif text-2xl">{doc.file_name}</h1>
          <p className="text-xs text-muted">
            Status: <strong>{doc.status}</strong>
            {extraction ? ` · Method: ${extraction.method} (${extraction.ms} ms)` : ""}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={busy || doc.status === "confirmed" || doc.status === "rejected"}
            onClick={onReextract}
            className="rounded-full border border-ink/20 px-4 py-1.5 text-sm hover:bg-ink/5 disabled:opacity-40"
          >
            Re-extract
          </button>
          <button
            type="button"
            disabled={busy || doc.status !== "needs_review"}
            onClick={onReject}
            className="rounded-full border border-red-300 px-4 py-1.5 text-sm text-red-800 hover:bg-red-50 disabled:opacity-40"
          >
            Reject
          </button>
          <button
            type="button"
            disabled={busy || doc.status !== "needs_review" || unsaved}
            title={unsaved ? "Save your corrections first" : undefined}
            onClick={onConfirm}
            className="rounded-full bg-ink px-5 py-1.5 text-sm font-medium text-mist hover:bg-ink/85 disabled:opacity-40"
          >
            Confirm Bill
          </button>
        </div>
      </div>

      {unsaved && doc.status === "needs_review" && (
        <p role="status" className="rounded-xl bg-sage-soft p-3 text-sm text-ink">
          Save your corrections before confirming.
        </p>
      )}
      {err && <p className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{err}</p>}
      {msg && <p className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900">{msg}</p>}

      <div className="grid gap-6 lg:grid-cols-2">
        <div className="space-y-3 rounded-2xl border border-ink/15 bg-paper p-4">
          <div className="flex items-center justify-between text-xs text-muted">
            <span>Page {pageNum} of {doc.page_count}</span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={pageNum <= 1}
                onClick={() => setPageNum((p) => p - 1)}
                className="rounded border px-2 py-0.5 disabled:opacity-40"
              >
                Prev
              </button>
              <button
                type="button"
                disabled={pageNum >= doc.page_count}
                onClick={() => setPageNum((p) => p + 1)}
                className="rounded border px-2 py-0.5 disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
          {previewUrl ? (
            <img src={previewUrl} alt={`Page ${pageNum}`} className="w-full rounded-lg border border-ink/10 bg-white" />
          ) : (
            <div className="flex h-96 items-center justify-center text-sm text-muted">Preview unavailable</div>
          )}
        </div>

        <div className="space-y-6">
          {checks.length > 0 && (
            <div className="space-y-2 rounded-2xl border border-ink/15 bg-paper p-4">
              <h2 className="text-sm font-medium">Validation Checks</h2>
              {checks.map((c, idx) => (
                <div
                  key={idx}
                  className={`rounded-lg px-3 py-2 text-xs ${
                    c.severity === "block" ? "bg-red-50 text-red-900" : "bg-amber-50 text-amber-900"
                  }`}
                >
                  <strong className="uppercase">{c.severity}:</strong> {c.message}
                </div>
              ))}
              {hasBlocking && doc.status === "needs_review" && (
                <input
                  type="text"
                  placeholder="Override note (required to confirm with blocking checks)"
                  value={overrideNote}
                  onChange={(e) => setOverrideNote(e.target.value)}
                  className="mt-2 w-full rounded-lg border border-ink/20 bg-white px-3 py-1.5 text-xs"
                />
              )}
            </div>
          )}

          <form onSubmit={saveEdits} className="rounded-2xl border border-ink/15 bg-paper p-4">
            {/* Locked while extracting: each poll refills the form and would wipe what is being typed. */}
            <fieldset disabled={doc.status === "uploaded" || doc.status === "extracting"} className="space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-medium">Extracted Fields</h2>
              <button
                type="submit"
                disabled={busy || !bill || doc.status === "confirmed"}
                title={doc.status === "confirmed" ? "A confirmed invoice can no longer be changed" : undefined}
                className="rounded-full bg-ink px-4 py-1 text-xs font-medium text-mist hover:bg-ink/85 disabled:opacity-40"
              >
                Save Edits
              </button>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              {EDITABLE_FIELDS.map((f) => {
                const meta = bill?.field_meta?.[f.key];
                const conf = meta?.confidence ?? 0;
                const low = conf > 0 && conf < 0.8;
                return (
                  <label key={f.key} className="block space-y-1 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="text-muted">{f.label}</span>
                      {meta && (
                        <span className={`rounded px-1.5 py-0.5 text-[10px] ${low ? "bg-amber-100 text-amber-800" : "bg-slate-100 text-slate-600"}`}>
                          {meta.source} · {Math.round(conf * 100)}%
                        </span>
                      )}
                    </div>
                    <input
                      type={f.type ?? "text"}
                      step={f.type === "number" ? "0.01" : undefined}
                      value={form[f.key] ?? ""}
                      onChange={(e) => setForm((prev) => ({ ...prev, [f.key]: e.target.value }))}
                      className={`w-full rounded-lg border px-2.5 py-1.5 text-sm bg-white ${
                        low ? "border-amber-400" : "border-ink/20"
                      }`}
                    />
                  </label>
                );
              })}
            </div>
            </fieldset>
          </form>

          {lines.length > 0 && (
            <div className="rounded-2xl border border-ink/15 bg-paper p-4">
              <h2 className="mb-2 text-sm font-medium">Extracted Line Items ({lines.length})</h2>
              <table className="w-full text-left text-xs">
                <thead className="border-b border-ink/10 text-muted">
                  <tr>
                    <th className="py-1.5">#</th>
                    <th className="py-1.5">Description</th>
                    <th className="py-1.5 text-right">Qty</th>
                    <th className="py-1.5 text-right">Unit</th>
                    <th className="py-1.5 text-right">Amount</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ink/10">
                  {lines.map((ln) => (
                    <tr key={ln.line_no}>
                      <td className="py-1.5">{ln.line_no}</td>
                      <td className="py-1.5">{ln.description}</td>
                      <td className="py-1.5 text-right font-mono">{ln.quantity}</td>
                      <td className="py-1.5 text-right font-mono">{ln.unit_price}</td>
                      <td className="py-1.5 text-right font-mono">{ln.amount}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export default function BillDetailPage() {
  const params = useParams<{ id: string }>();
  return (
    <Shell>
      <BillReviewDetail documentId={params.id} />
    </Shell>
  );
}
