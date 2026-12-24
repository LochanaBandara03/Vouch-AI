"""Add confirmed OCR invoices to the invoices of an audit upload, and say what to check."""
from __future__ import annotations

from collections import Counter
from typing import Any

from app.bills.export import AUDIT_COLUMNS, audit_row, match_vendor, require_one_currency
from app.rules.financial import invoice_key


def add_confirmed_invoices(
    csv_rows: list[list],
    bills: list[dict[str, Any]],
    vendors: list[dict[str, Any]],
    overrides: dict[str, str],
) -> tuple[list[list], list[dict[str, Any]], list[dict[str, Any]]]:
    """Returns (rows to load besides `csv_rows`, one preview entry per bill, warnings).

    `csv_rows` is the parsed invoices.csv, empty if none was uploaded. `overrides` maps a bill id
    to the vendor a person picked for it. Raises ValueError for mixed currencies or a bad pick.
    """
    require_one_currency([b.get("currency") for b in bills])
    known = {v["vendor_id"] for v in vendors}
    bill_ids = {str(b["id"]) for b in bills}
    for bill_id, vendor_id in overrides.items():
        if bill_id not in bill_ids:
            raise ValueError("A vendor was picked for an invoice that is not selected")
        if vendor_id not in known:
            raise ValueError(f"Vendor {vendor_id} is not in vendors.csv")

    id_at, number_at = AUDIT_COLUMNS.index("invoice_id"), AUDIT_COLUMNS.index("invoice_number")
    csv_by_id = {row[id_at]: row for row in csv_rows}
    rows: list[list] = []
    preview: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    def warn(code: str, entry: dict[str, Any], message: str) -> None:
        warnings.append({"code": code, "bill_id": entry["bill_id"],
                         "invoice_number": entry["invoice_number"], "message": message})

    for bill in bills:
        picked = overrides.get(str(bill["id"]))
        row = audit_row(bill, vendors, picked)
        # The same ID means the same bill, downloaded earlier: loading it twice would fake a duplicate.
        in_csv = csv_by_id.get(row["invoice_id"])
        row_vendor = in_csv[AUDIT_COLUMNS.index("vendor_id")] if in_csv else row["vendor_id"]
        entry = (dict(zip(AUDIT_COLUMNS, in_csv)) if in_csv else row) | {
            "bill_id": str(bill["id"]),
            "vendor_name": bill.get("vendor_name"),
            "matched": row_vendor in known if in_csv else bool(picked or match_vendor(bill, vendors)),
            "skipped": bool(in_csv),
        }
        preview.append(entry)
        if entry["skipped"]:
            ignored = f". The vendor you picked {picked} is not used: change it in invoices.csv" if picked else ""
            warn("already_in_invoices_csv", entry,
                 f"{entry['invoice_id']} is already in invoices.csv; that row is used and it is not added again{ignored}")
            continue
        rows.append([row[c] for c in AUDIT_COLUMNS])
        if not entry["matched"]:
            warn("unmatched_vendor", entry,
                 f"{entry['vendor_name'] or 'An unnamed vendor'} is not in vendors.csv and gets the ID {row['vendor_id']}")

    # Written differently but equal to the audit ("INV 001", "inv-1") counts, whichever the vendor.
    counts = Counter(invoice_key(row[number_at]) for row in [*csv_rows, *rows])
    for entry in preview:
        key = invoice_key(entry["invoice_number"])
        if key and not entry["skipped"] and counts[key] > 1:
            warn("repeated_invoice_number", entry,
                 f"Invoice number {entry['invoice_number']} appears {counts[key]} times; every copy is kept")
    if csv_rows and rows:
        currency = str(bills[0].get("currency") or "unknown").upper()
        warnings.append({"code": "currency_unchecked", "bill_id": None, "invoice_number": None,
                         "message": f"invoices.csv has no currency column: check its amounts are in {currency}"})
    return rows, preview, warnings
