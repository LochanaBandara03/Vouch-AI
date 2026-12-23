"""Optional grounded LLM fill for missing or low-confidence OCR bill fields."""
from __future__ import annotations

import json
import re
from typing import Any

from app.bills.parse import parse_amount

FILLABLE_FIELDS = (
    "vendor_name",
    "vendor_tax_id",
    "invoice_number",
    "invoice_date",
    "due_date",
    "currency",
    "subtotal",
    "tax_amount",
    "total",
    "po_reference",
    "bank_iban",
    "bank_account",
    "bank_swift",
)
NUMERIC_FIELDS = frozenset({"subtotal", "tax_amount", "total"})


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def _extract_numeric_tokens(lines: list[str]) -> set[float]:
    vals: set[float] = set()
    for line in lines:
        for m in re.findall(r"\d[\d.,]*\d|\d+", line):
            v = parse_amount(m)
            if v is not None:
                vals.add(round(v, 2))
    return vals


def is_grounded(field: str, value: Any, lines: list[str], numeric_tokens: set[float]) -> bool:
    """Verify a proposed LLM value literally appears in the OCR text."""
    if value is None or value == "":
        return False
    if field in NUMERIC_FIELDS:
        try:
            return round(float(value), 2) in numeric_tokens
        except (TypeError, ValueError):
            return False
    needle = _norm(str(value))
    if not needle:
        return False
    haystack = _norm("\n".join(lines))
    return needle in haystack


def fill_missing_with_llm(
    llm: Any,
    lines: list[str],
    fields: dict[str, Any],
    field_meta: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], dict[str, Any]]:
    """Ask LLM only for empty or <0.8 confidence fields, applying the grounding guard."""
    if llm is None or not lines:
        return fields, field_meta, {"used": False, "accepted": [], "rejected": []}

    targets = [
        f for f in FILLABLE_FIELDS
        if fields.get(f) is None or float(field_meta.get(f, {}).get("confidence", 0.0)) < 0.8
    ]
    if not targets:
        return fields, field_meta, {"used": False, "accepted": [], "rejected": []}

    prompt = (
        "Extract ONLY the requested invoice fields from the OCR text below. "
        "Return a valid JSON object with keys from this list: "
        f"{json.dumps(targets)}. Use null if not present. Dates must be YYYY-MM-DD. "
        "Amounts must be numbers. Do not invent values.\n\nOCR TEXT:\n" + "\n".join(lines[:120])
    )

    try:
        resp = llm.invoke(prompt)
        raw_content = getattr(resp, "content", resp)
        text = str(raw_content).strip()
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if not m:
            return fields, field_meta, {"used": True, "accepted": [], "rejected": [], "error": "no_json"}
        proposed = json.loads(m.group(0))
    except Exception as exc:
        return fields, field_meta, {"used": True, "accepted": [], "rejected": [], "error": str(exc)}

    if not isinstance(proposed, dict):
        return fields, field_meta, {"used": True, "accepted": [], "rejected": [], "error": "not_dict"}

    numeric_tokens = _extract_numeric_tokens(lines)
    out_fields = dict(fields)
    out_meta = {k: dict(v) for k, v in field_meta.items()}
    accepted: list[str] = []
    rejected: list[str] = []

    for f in targets:
        if f not in proposed or proposed[f] is None:
            continue
        val = proposed[f]
        if f in NUMERIC_FIELDS:
            try:
                val = round(float(val), 2)
            except (TypeError, ValueError):
                rejected.append(f)
                continue
        if is_grounded(f, val, lines, numeric_tokens):
            out_fields[f] = val
            out_meta[f] = {
                "value": val,
                "confidence": 0.6,
                "source": "llm_grounded",
                "page": None,
                "bbox": None,
            }
            accepted.append(f)
        else:
            rejected.append(f)

    return out_fields, out_meta, {"used": True, "accepted": accepted, "rejected": rejected}
