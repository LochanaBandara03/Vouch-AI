"""Deterministic validator for extracted bill fields and arithmetic."""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from app.bills.parse import CURRENCY_CODES


def _iban_valid(iban: str) -> bool:
    clean = re.sub(r"\s+", "", iban).upper()
    if not re.match(r"^[A-Z]{2}\d{2}[A-Z0-9]{10,30}$", clean):
        return False
    rearranged = clean[4:] + clean[:4]
    digits = "".join(str(ord(ch) - 55) if ch.isalpha() else ch for ch in rearranged)
    return int(digits) % 97 == 1


def validate_bill(
    fields: dict[str, Any],
    lines: list[dict[str, Any]],
    field_meta: dict[str, dict[str, Any]],
    *,
    date_ambiguous: bool = False,
    duplicate_match: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Run deterministic checks on bill fields. Returns (checks, updated_field_meta)."""
    checks: list[dict[str, Any]] = []
    failed_fields: set[str] = set()

    def add_check(code: str, severity: str, message: str, used_fields: list[str]) -> None:
        checks.append({"code": code, "severity": severity, "message": message, "fields": used_fields})
        failed_fields.update(used_fields)

    # 1. Required fields
    missing_req = [f for f in ("invoice_number", "invoice_date", "total", "currency") if not fields.get(f)]
    if missing_req:
        add_check("missing_required", "block", f"Missing required fields: {', '.join(missing_req)}", missing_req)

    # 2. Currency ISO 4217
    curr = fields.get("currency")
    if curr and str(curr).upper() not in CURRENCY_CODES:
        add_check("invalid_currency", "block", f"Unsupported currency code: {curr}", ["currency"])

    # 3. Date validity & ambiguity
    inv_date = fields.get("invoice_date")
    if inv_date:
        try:
            parsed_dt = date.fromisoformat(str(inv_date))
            if parsed_dt > date.today() + timedelta(days=1):
                add_check("future_date", "warn", f"Invoice date {inv_date} is in the future", ["invoice_date"])
        except ValueError:
            add_check("invalid_date", "block", f"Invalid invoice date: {inv_date}", ["invoice_date"])
    if date_ambiguous:
        add_check("ambiguous_date", "warn", "Date format DD/MM vs MM/DD is ambiguous", ["invoice_date"])

    # 4. Arithmetic: subtotal + tax_amount == total
    sub = fields.get("subtotal")
    tax = fields.get("tax_amount")
    tot = fields.get("total")
    if sub is not None and tax is not None and tot is not None:
        diff = abs((float(sub) + float(tax)) - float(tot))
        if diff > 0.01:
            add_check(
                "total_mismatch",
                "block",
                f"Subtotal ({sub}) + tax ({tax}) != total ({tot})",
                ["subtotal", "tax_amount", "total"],
            )

    # 5. Line items sum == subtotal
    if lines and sub is not None:
        line_sum = sum(float(l.get("amount") or 0) for l in lines)
        tol = 0.01 * max(1, len(lines))
        if abs(line_sum - float(sub)) > tol:
            add_check(
                "lines_subtotal_mismatch",
                "warn",
                f"Sum of line items ({line_sum:.2f}) differs from subtotal ({sub})",
                ["subtotal"],
            )

    # 6. IBAN mod-97 checksum
    iban = fields.get("bank_iban")
    if iban and not _iban_valid(str(iban)):
        add_check("invalid_iban", "warn", f"IBAN failed ISO 13616 mod-97 check: {iban}", ["bank_iban"])

    # 7. Duplicate bill warning
    if duplicate_match:
        add_check("possible_duplicate", "warn", "An existing bill matches this invoice number and total", ["invoice_number", "total"])

    # Apply check_factor = 0.5 to confidence for any field involved in a failed check
    updated_meta = {}
    for k, meta in field_meta.items():
        m = dict(meta)
        if k in failed_fields and m.get("confidence"):
            m["confidence"] = round(float(m["confidence"]) * 0.5, 3)
        updated_meta[k] = m

    return checks, updated_meta


# Below this, a value was guessed (line sum, "$", "Reference:", language model, poor scan).
CLEAN_CONFIDENCE = 0.8
# The vendor is usually the top-of-page guess (weight 0.7), so it gets its own, lower bar.
CLEAN_VENDOR_CONFIDENCE = 0.6


def is_clean(fields: dict[str, Any], field_meta: dict[str, dict[str, Any]], checks: list[dict[str, Any]]) -> bool:
    """True when a bill may be confirmed in bulk, without anyone opening it.

    Subtotal and tax are required so that the total has been checked by addition.
    Duplicates are checked separately, against the other bills, at the time of confirming.
    """
    required = ("vendor_name", "invoice_number", "invoice_date", "currency", "subtotal", "tax_amount", "total")
    if checks or any(fields.get(f) in (None, "") for f in required):
        return False

    def meta(name: str) -> dict[str, Any]:
        return field_meta.get(name) or {}

    if meta("vendor_name").get("source") == "llm_grounded":
        return False
    if float(meta("vendor_name").get("confidence") or 0) < CLEAN_VENDOR_CONFIDENCE:
        return False
    return all(
        float(meta(f).get("confidence") or 0) >= CLEAN_CONFIDENCE
        for f in (*required[1:], "po_reference")
        if fields.get(f) is not None
    )
