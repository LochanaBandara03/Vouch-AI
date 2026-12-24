"use client";

import { useEffect, useMemo, useState } from "react";
import { api, BillSummary, InvoicePreview } from "@/lib/api";

const MAX_BILLS = 900; // the most one upload accepts (MAX_BILLS in the datasets route)

type Request = { vendors: File; invoices?: File; ids: string[]; picks: Record<string, string> };

/**
 * The confirmed OCR invoices chosen for an audit upload, and the check of what the upload would do
 * with them. `ready` is false while the check is running or has failed.
 */
export function useConfirmedInvoices(vendors: File | undefined, invoices: File | undefined) {
  const [bills, setBills] = useState<BillSummary[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  // Vendor picks belong to one vendors.csv: a new file starts again.
  const [picked, setPicked] = useState<{ file?: File; map: Record<string, string> }>({ map: {} });
  const [result, setResult] = useState<{ request: Request; preview?: InvoicePreview; error?: string } | null>(null);

  // Counts up to read the list again after an import, or to repeat a failed check.
  const [imports, setImports] = useState(0);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    api.bills("confirmed")
      .then((b) => setBills(b.filter((x) => x.bill_id)))
      .catch((e) => setLoadError((e as Error).message));
  }, [imports]);

  const picks = useMemo(
    () => Object.fromEntries(Object.entries(picked.file === vendors ? picked.map : {}).filter(([id]) => selected.includes(id))),
    [picked, vendors, selected],
  );
  const request = useMemo(
    () => (vendors && selected.length ? { vendors, invoices, ids: selected, picks } : null),
    [vendors, invoices, selected, picks, attempt],
  );

  useEffect(() => {
    if (!request) return;
    let stale = false;
    const form = new FormData();
    appendInvoices(form, request.ids, request.picks);
    form.append("vendors", request.vendors);
    if (request.invoices) form.append("invoices", request.invoices);
    api.previewInvoices(form)
      .then((preview) => { if (!stale) setResult({ request, preview }); })
      .catch((e) => { if (!stale) setResult({ request, error: (e as Error).message }); });
    return () => { stale = true; };
  }, [request]);

  const checking = request !== null && result?.request !== request;

  const unused = bills.filter((b) => !b.promoted_invoice_id);
  const reset = () => { setSelected([]); setPicked({ map: {} }); setResult(null); };

  return {
    bills,
    unused,
    // Choosing vendors.csv again drops the picks made against the old one, so say it.
    picksDropped: !!vendors && !!picked.file && picked.file !== vendors && selected.some((id) => picked.map[id]),
    retry: () => setAttempt((n) => n + 1),
    loadError,
    selected,
    picks,
    checking,
    // The last answer stays on screen while a new check runs, unless it was for another vendors.csv:
    // its vendor list could then offer a pick the new file does not have.
    preview: request && result?.request.vendors === request.vendors ? result.preview : undefined,
    error: request && !checking ? result?.error : undefined,
    ready: selected.length === 0 || (!checking && !!result?.preview && !!request),
    // Unticking forgets the vendor picked for that invoice.
    toggle: (id: string) => {
      setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
      setPicked((prev) => ({ ...prev, map: Object.fromEntries(Object.entries(prev.map).filter(([key]) => key !== id)) }));
    },
    // Invoices already imported into a dataset are left out; they can still be ticked one by one.
    selectAll: () => setSelected(unused.map((b) => b.bill_id!).slice(0, MAX_BILLS)),
    pick: (billId: string, vendorId: string) =>
      setPicked((prev) => ({ file: vendors, map: { ...(prev.file === vendors ? prev.map : {}), [billId]: vendorId } })),
    reset,
    imported: () => { reset(); setImports((n) => n + 1); },
  };
}

/** Adds the chosen invoices and vendor picks to an upload or preview form. */
export function appendInvoices(form: FormData, ids: string[], picks: Record<string, string>) {
  ids.forEach((id) => form.append("bill_ids", id));
  form.append("vendor_overrides", JSON.stringify(picks));
}

/** The amount that gets imported: before tax, like net_amount in the backend. */
function netAmount(b: BillSummary) {
  if (b.subtotal != null) return b.subtotal;
  return b.total != null ? b.total - (b.tax_amount ?? 0) : null;
}

type Props = { state: ReturnType<typeof useConfirmedInvoices>; disabled: boolean };

export default function ConfirmedInvoices({ state, disabled }: Props) {
  const { bills, unused, loadError, selected, picks, checking, preview, error } = state;

  if (loadError) return <p role="alert" className="text-sm text-red-900">Confirmed invoices could not be loaded: {loadError}</p>;
  if (bills.length === 0) return null;

  const general = preview?.warnings.filter((w) => !w.bill_id) ?? [];

  return (
    <fieldset
      disabled={disabled}
      // Enter on a tick box or dropdown would otherwise submit the upload form around this.
      onKeyDown={(e) => {
        if (e.key === "Enter" && (e.target as HTMLElement).tagName !== "BUTTON") e.preventDefault();
      }}
      className="min-w-0 space-y-3 rounded-2xl border border-ink/15 p-4"
    >
      <legend className="px-1 text-sm font-medium">Confirmed invoices from OCR</legend>
      <p className="text-sm text-muted">
        Tick invoices to add them to this dataset. invoices.csv is then optional.
      </p>
      <div className="flex gap-4 text-sm">
        {unused.length > 0 && (
          <button type="button" onClick={state.selectAll} className="text-muted underline underline-offset-2 hover:text-ink">
            {unused.length > MAX_BILLS
              ? `Select first ${MAX_BILLS} of ${unused.length}`
              : `Select all${unused.length < bills.length ? " not yet imported" : ""} (${unused.length})`}
          </button>
        )}
        {selected.length > 0 && (
          <button type="button" onClick={state.reset} className="text-muted underline underline-offset-2 hover:text-ink">
            Untick all
          </button>
        )}
      </div>
      <ul className="max-h-48 space-y-1 overflow-y-auto text-sm">
        {bills.map((b) => (
          <li key={b.bill_id}>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={selected.includes(b.bill_id!)} onChange={() => state.toggle(b.bill_id!)} />
              <span>
                {b.vendor_name ?? "Unnamed vendor"} · {b.invoice_number ?? "no number"} · {b.currency ?? ""}{" "}
                {netAmount(b)?.toFixed(2) ?? "no amount"}
                {b.promoted_invoice_id && <span className="text-muted"> (already imported)</span>}
              </span>
            </label>
          </li>
        ))}
      </ul>

      {selected.length > 0 && !preview && !error && (
        <p role="status" className="text-sm text-muted">
          {checking ? "Checking the invoices…" : "Choose vendors.csv to check these invoices."}
        </p>
      )}
      {error && (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">
          <p>{error}</p>
          <button type="button" onClick={state.retry} className="underline underline-offset-2">Check again</button>
        </div>
      )}
      {state.picksDropped && (
        <p role="status" className="rounded-xl bg-sage-soft p-3 text-sm text-ink">
          vendors.csv was chosen again, so the vendors you picked were reset. Check them before importing.
        </p>
      )}

      {preview && !error && (
        <div className={`space-y-2 ${checking ? "opacity-50" : ""}`} aria-busy={checking}>
          {general.map((w) => (
            <p key={w.code} role="status" className="rounded-xl bg-sage-soft p-3 text-sm text-ink">{w.message}</p>
          ))}
          {preview.csv_count > 0 && <p className="text-muted text-sm">Plus {preview.csv_count} from invoices.csv.</p>}
          <div className="max-h-96 overflow-auto">
            <table className="w-full min-w-[36rem] text-left text-sm">
              <thead className="text-xs uppercase text-muted">
                <tr>
                  <th scope="col" className="py-2 pr-4 font-medium">Invoice</th>
                  <th scope="col" className="py-2 pr-4 font-medium">Name on invoice</th>
                  <th scope="col" className="py-2 pr-4 text-right font-medium">Amount {preview.currency}</th>
                  <th scope="col" className="py-2 font-medium">Vendor in vendors.csv</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink/10">
                {preview.invoices.map((inv) => {
                  const warnings = preview.warnings.filter((w) => w.bill_id === inv.bill_id);
                  const isPicked = !!picks[inv.bill_id];
                  return (
                    <tr key={inv.bill_id} className="align-top">
                      <td className="py-2 pr-4 font-mono text-xs">
                        {inv.invoice_number ?? "—"}
                        <div className="text-muted">{inv.invoice_id}</div>
                        <div className="text-muted">{inv.invoice_date ?? "no date"}{inv.po_id ? ` · ${inv.po_id}` : ""}</div>
                      </td>
                      <td className="py-2 pr-4">
                        {inv.vendor_name ?? "—"}
                        {warnings.map((w) => <div key={w.code} className="text-xs font-medium text-ink">Check: {w.message}</div>)}
                      </td>
                      <td className="py-2 pr-4 text-right font-mono text-xs">
                        {inv.amount == null ? "—" : Number.isFinite(Number(inv.amount)) ? Number(inv.amount).toFixed(2) : inv.amount}
                      </td>
                      <td className="py-2">
                        {inv.skipped ? (
                          <span className="font-mono text-xs">{inv.vendor_id}</span>
                        ) : (
                          <select
                            value={picks[inv.bill_id] ?? ""}
                            onChange={(e) => state.pick(inv.bill_id, e.target.value)}
                            aria-label={`Vendor for invoice ${inv.invoice_number ?? ""} ${inv.invoice_id}`}
                            className="max-w-56 rounded-full border border-ink/25 bg-mist px-3 py-1 text-xs"
                          >
                            <option value="">
                              {isPicked ? "Automatic match" : inv.matched ? `${inv.vendor_id} (matched)` : `New vendor ${inv.vendor_id}`}
                            </option>
                            {preview.vendors.map((v) => (
                              <option key={v.vendor_id} value={v.vendor_id}>{v.vendor_id} · {v.name}</option>
                            ))}
                          </select>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </fieldset>
  );
}
