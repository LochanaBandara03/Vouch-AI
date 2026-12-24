"""Turn confirmed bills into the CSV files an audit upload reads, plus a full-detail CSV."""
from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from decimal import Decimal
from typing import Any

from app.services.tables import TABLES

AUDIT_COLUMNS = list(TABLES["invoices"])
INVOICE_COLUMNS = (
    "file_name", "vendor_name", "vendor_tax_id", "invoice_number", "invoice_date", "due_date",
    "po_reference", "currency", "subtotal", "tax_amount", "total", "bank_iban", "bank_account", "bank_swift",
)
# The line's amount is renamed so it is not read as the invoice's amount.
LINE_COLUMNS = {
    "line_no": "line_no", "description": "description", "quantity": "quantity",
    "unit_price": "unit_price", "line_amount": "amount", "tax_rate": "tax_rate",
}
FULL_COLUMNS = ["invoice_id", "vendor_id", *INVOICE_COLUMNS, *LINE_COLUMNS]

# A spreadsheet runs a cell that starts with one of these as a formula.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r", "\n")


def norm_name(name: str | None) -> str:
    """A vendor name without case, spacing or punctuation. Vowel signs in any script are kept."""
    folded = unicodedata.normalize("NFKC", name or "").casefold()
    return "".join(ch for ch in folded if unicodedata.category(ch)[0] in "LMN")


def _norm_account(account: Any) -> str:
    return re.sub(r"[\W_]", "", str(account or "")).upper()


def match_vendor(bill: dict[str, Any], vendors: list[dict[str, Any]]) -> str | None:
    """The vendor this bill belongs to, by bank account first and then by name."""
    name = norm_name(bill.get("vendor_name"))
    for account in (_norm_account(bill.get("bank_iban")), _norm_account(bill.get("bank_account"))):
        holders = [v for v in vendors if account and _norm_account(v.get("bank_account")) == account]
        if holders:
            same_name = [v for v in holders if name and norm_name(v.get("name")) == name]
            return (same_name or holders)[0]["vendor_id"]
    return next((v["vendor_id"] for v in vendors if name and norm_name(v.get("name")) == name), None)


def temporary_vendor_id(bill: dict[str, Any]) -> str:
    """A placeholder ID for a vendor on no list. The same supplier gets the same one every time."""
    key = (
        norm_name(bill.get("vendor_name"))
        or _norm_account(bill.get("bank_iban") or bill.get("bank_account"))
        or str(bill["id"])
    )
    return f"NEW-{hashlib.sha1(key.encode()).hexdigest()[:8].upper()}"


def invoice_id(bill: dict[str, Any]) -> str:
    return f"INV-{str(bill['id'])[:8].upper()}"


def net_amount(bill: dict[str, Any]) -> Decimal | None:
    """The before-tax amount, which is what the audit compares with purchase orders."""
    if bill.get("subtotal") is not None:
        return bill["subtotal"]
    if bill.get("total") is not None and bill.get("tax_amount") is not None:
        return bill["total"] - bill["tax_amount"]
    return bill.get("total")


def require_one_currency(currencies: list[str | None]) -> None:
    """Audit amounts carry no currency, so one file or dataset may hold only one."""
    found = {(c or "").strip().upper() or "unknown" for c in currencies}
    if len(found) > 1:
        raise ValueError(
            f"These invoices use different currencies ({', '.join(sorted(found, key=str.lower))}). "
            "Choose invoices in one currency."
        )


def _cell(value: Any) -> Any:
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return f"'{value}"
    return "" if value is None else value


def _write(columns: list[str], rows: list[dict[str, Any]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows([_cell(row.get(c)) for c in columns] for row in rows)
    return out.getvalue()


def audit_row(bill: dict[str, Any], vendors: list[dict[str, Any]], vendor_id: str | None = None) -> dict[str, Any]:
    """One bill as an `invoices` record. `vendor_id` is a person's pick and beats the match."""
    return {
        "invoice_id": invoice_id(bill),
        "invoice_number": bill.get("invoice_number"),
        "po_id": bill.get("po_reference"),
        "vendor_id": vendor_id or match_vendor(bill, vendors) or temporary_vendor_id(bill),
        "amount": net_amount(bill),
        "invoice_date": bill.get("invoice_date"),
    }


def audit_csv(bills: list[dict[str, Any]], vendors: list[dict[str, Any]]) -> str:
    """invoices.csv in the columns the audit upload expects."""
    require_one_currency([b.get("currency") for b in bills])
    return _write(AUDIT_COLUMNS, [audit_row(b, vendors) for b in bills])


def full_csv(
    bills: list[dict[str, Any]],
    lines_by_bill: dict[str, list[dict[str, Any]]],
    vendors: list[dict[str, Any]],
) -> str:
    """Everything extracted, one row per line item. For people, so it starts with a byte order mark."""
    rows = []
    for bill in bills:
        header = {c: bill.get(c) for c in INVOICE_COLUMNS}
        header["invoice_id"] = invoice_id(bill)
        header["vendor_id"] = match_vendor(bill, vendors) or temporary_vendor_id(bill)
        for line in lines_by_bill.get(str(bill["id"])) or [{}]:
            rows.append(header | {column: line.get(source) for column, source in LINE_COLUMNS.items()})
    return "\ufeff" + _write(FULL_COLUMNS, rows)
