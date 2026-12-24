"""Deterministic rule-based invoice/bill field parser."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

# Currency symbol and ISO 4217 code mapping. '$' is treated as USD unless overridden.
CURRENCY_CODES = {"USD", "EUR", "GBP", "INR", "SGD", "AED", "CAD", "AUD", "JPY", "CHF"}
CURRENCY_SYMBOLS = {"€": "EUR", "£": "GBP", "₹": "INR", "S$": "SGD", "$": "USD"}

_NON_VENDOR_HINTS = re.compile(
    r"^(tax\s*invoice|invoice|bill|receipt|statement|page\s+\d|date|po\s*#|purchase\s*order"
    r"|(?:original|duplicate)(?:\s+(?:for\s+recipient|copy))?\s*$|copy\s*$|(?:ship|sold)\s*to\s*:)",
    re.IGNORECASE,
)

# Amounts written as "USD1250" must not pass for an ID after a bare "VAT:".
_CURRENCY_ALT = "|".join(sorted(CURRENCY_CODES | {"LKR"}))

# A tax ID label (OCR often glues it to the words around it), then 5+ characters including a digit.
# A bare "VAT" needs a colon, # or a country-coded value, so VAT rates and amounts are skipped.
_TAX_ID = re.compile(
    r"(?:"
    r"(?:tax\s*id(?:entification)?|gstin)(?:\s*(?:no\.?|number))?"
    r"|(?:\b|_|(?<=[a-z])(?=(?-i:TIN)\s*[:#]))tin(?:\s*(?:no\.?|number)|(?=[\s:#])|(?=[.-]?\d[\d-]{7,}))"
    r"|(?:(?<![a-z])|(?<=supplier)|(?<=vendor)|(?<=company))s?vat(?:[\s-]*(?:reg(?:istration)?\.?(?:\s*(?:no\.?|number))?|no\.?|number|code"
    r"|id(?:entification)?(?:\s*(?:no\.?|number))?)|(?=\s*[:#](?!\s*(?:" + _CURRENCY_ALT + r")\s*\d))|(?=\s+[a-z]{2}[a-z0-9]{0,2}\d{7}))"
    r")"
    r"[:.\s#-]*((?=[A-Za-z-]*\d)[A-Za-z0-9-]{5,})(?![A-Za-z0-9-]|%|[.,]\d)",
    re.IGNORECASE,
)


# A line that names the seller outright wins over the top-of-page guess.
_VENDOR_LABEL = re.compile(r"^\s*(?:supplier|vendor|seller)(?:\s*name)?\s*:\s*(.*[A-Za-z]{2}.*)$", re.IGNORECASE)

_NUMBER = r"[A-Za-z0-9-]+(?:/(?!(?:date|ref|dt)\b)[A-Za-z0-9-]+)*"

# Where a second column starts on the same text line as the seller's name.
_NEXT_LABEL = re.compile(
    r"\s+(?=(?:invoice(?:\s*(?:no|number|date))?\.?|date|due\s*date|buyer|bill\s*to|tin|vat(?:\s*(?:no|reg))?\.?"
    r"|tax\s*id|po(?:\s*(?:ref|number|no))?\.?|tel|phone|email)\s*[:#])",
    re.IGNORECASE,
)


def parse_amount(raw: str | None) -> float | None:
    """Parse monetary strings in either 1,234.56 or 1.234,56 format."""
    if not raw:
        return None
    s = re.sub(r"[^\d.,-]", "", raw.strip())
    if not s or s in {"-", ".", ","}:
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if len(parts[-1]) == 2:
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def parse_date_str(raw: str | None) -> tuple[str | None, bool]:
    """Parse a date string into ISO YYYY-MM-DD. Returns (iso_date, is_ambiguous)."""
    if not raw:
        return None, False
    s = raw.strip()
    m_iso = re.search(r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b", s)
    if m_iso:
        try:
            dt = datetime(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
            return dt.strftime("%Y-%m-%d"), False
        except ValueError:
            pass

    for fmt in ("%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%d-%b-%Y"):
        m_txt = re.search(r"\b(\d{1,2}[-\s][A-Za-z]{3,9}[-\s,]*\d{4}|[A-Za-z]{3,9}\s+\d{1,2},\s*\d{4})\b", s)
        if m_txt:
            try:
                dt = datetime.strptime(m_txt.group(1).replace(",", ""), fmt.replace(",", ""))
                return dt.strftime("%Y-%m-%d"), False
            except ValueError:
                continue

    m_slash = re.search(r"\b(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})\b", s)
    if m_slash:
        p1, p2, yr = int(m_slash.group(1)), int(m_slash.group(2)), int(m_slash.group(3))
        if yr < 100:
            yr += 2000
        ambiguous = p1 <= 12 and p2 <= 12 and p1 != p2
        # Default to DD/MM/YYYY when p1 > 12 or both <= 12; MM/DD/YYYY if p2 > 12.
        if p2 > 12:
            month, day = p1, p2
        else:
            day, month = p1, p2
        try:
            dt = datetime(yr, month, day)
            return dt.strftime("%Y-%m-%d"), ambiguous
        except ValueError:
            return None, False
    return None, False


def _token_holds(value: Any, text: str) -> bool:
    """Whether a token shows this value, however it was written ("7,250.00", "25 Mar 2026")."""
    if isinstance(value, float):
        return value in _extract_amounts_on_line(text)
    needle = re.sub(r"\s+", "", str(value)).lower()
    if needle in re.sub(r"\s+", "", text).lower():
        return True
    return re.fullmatch(r"\d{4}-\d{2}-\d{2}", needle) is not None and parse_date_str(text)[0] == needle


def _token_score_for_text(value: Any, tokens: list[dict[str, Any]]) -> tuple[float, str, int | None, Any]:
    """Find the token holding a parsed value, to derive its OCR score and source."""
    for tok in tokens:
        if _token_holds(value, str(tok.get("text", ""))):
            return float(tok.get("score", 1.0)), str(tok.get("source", "ocr")), tok.get("page"), tok.get("bbox")
    if not tokens:
        return 0.85, "ocr", None, None
    # Not found (a currency from its symbol, a value split over tokens): assume the worst reading.
    worst = min(tokens, key=lambda t: float(t.get("score", 1.0)))
    return float(worst.get("score", 1.0)), str(worst.get("source", "ocr")), None, None


def _make_meta(value: Any, method_weight: float, tokens: list[dict[str, Any]]) -> dict[str, Any]:
    if value is None or value == "":
        return {"value": None, "confidence": 0.0, "source": "missing", "page": None, "bbox": None}
    ocr_score, source, page, bbox = _token_score_for_text(value, tokens)
    if source == "text_layer":
        conf = round(min(1.0, ocr_score * (1.0 if method_weight >= 0.9 else method_weight)), 3)
    else:
        conf = round(min(1.0, ocr_score * method_weight), 3)
    return {"value": value, "confidence": conf, "source": source, "page": page, "bbox": bbox}


def _extract_amounts_on_line(line: str) -> list[float]:
    matches = re.findall(
        r"(?<!\d)(\d{1,3}(?:[ '’\u00a0\u202f]\d{3})+[.,]\d{2}"  # 1 200,00 and 2'450.00
        r"|\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{2})|\d+[.,]\d{2})(?!\d)",
        line,
    )
    out = []
    for m in matches:
        val = parse_amount(m)
        if val is not None:
            out.append(val)
    return out


def parse_bill(lines: list[str], tokens: list[dict[str, Any]]) -> dict[str, Any]:
    """Parse header fields and line items from OCR/text-layer lines."""
    fields: dict[str, Any] = {
        "vendor_name": None,
        "vendor_tax_id": None,
        "invoice_number": None,
        "invoice_date": None,
        "due_date": None,
        "currency": None,
        "subtotal": None,
        "tax_amount": None,
        "total": None,
        "po_reference": None,
        "bank_iban": None,
        "bank_account": None,
        "bank_swift": None,
    }
    weights: dict[str, float] = {}
    date_ambiguous = False

    # 1. Vendor name: a labelled line, else the first non-label, non-empty line at the top
    for line in lines:
        if m_vendor := _VENDOR_LABEL.match(line):
            fields["vendor_name"] = _NEXT_LABEL.split(m_vendor.group(1))[0].strip()
            weights["vendor_name"] = 0.95
            break
    if not fields["vendor_name"]:
        for line in lines[:8]:
            clean = line.strip()
            if len(clean) >= 3 and not _NON_VENDOR_HINTS.match(clean) and not re.match(r"^[\d\W]+$", clean):
                fields["vendor_name"] = clean
                weights["vendor_name"] = 0.7
                break

    full_text = "\n".join(lines)

    # 2. Currency
    for code in CURRENCY_CODES:
        if re.search(rf"\b{code}\b", full_text):
            fields["currency"] = code
            weights["currency"] = 0.95
            break
    if not fields["currency"]:
        for sym, code in CURRENCY_SYMBOLS.items():
            if sym in full_text:
                fields["currency"] = code
                weights["currency"] = 0.75 if sym == "$" else 0.9
                break

    # 3. Line-by-line label-anchored extraction (tolerant of dropped spaces from OCR)
    amount_payable = None  # used only when the invoice has no "Total" line
    for line in lines:
        compact = re.sub(r"\s+", "", line).lower()

        # Invoice number
        if not fields["invoice_number"]:
            m = re.search(r"(?:invoiceno|invoice#|invno|inv#|billno|invoicenumber)[:.\s#-]*(" + _NUMBER + r")", compact, re.I)
            if m:
                # Re-extract preserving original case from line
                m_orig = re.search(r"(?:invoice\s*no\.?|invoice\s*#|inv\s*no\.?|inv\s*#|bill\s*no\.?|invoice\s*number)[:.\s#-]*(" + _NUMBER + r")", line, re.I)
                fields["invoice_number"] = (m_orig.group(1) if m_orig else m.group(1)).strip()
                weights["invoice_number"] = 0.95

        # PO Reference
        if not fields["po_reference"]:
            m_po = re.search(r"(?:po\s*ref(?:erence)?|purchase\s*order|po\s*#|po\s*no\.?)[:.\s#-]*([A-Za-z0-9-]+)", line, re.I)
            if m_po:
                fields["po_reference"] = m_po.group(1).strip()
                weights["po_reference"] = 0.95
            else:
                m_po_id = re.search(r"\b(PO[-_]?\d{3,})\b", line, re.I)
                if m_po_id:
                    fields["po_reference"] = m_po_id.group(1).upper()
                    weights["po_reference"] = 0.85

        # Dates
        if "duedate" in compact or "paymentdue" in compact:
            dt, _ = parse_date_str(line)
            if dt and not fields["due_date"]:
                fields["due_date"] = dt
                weights["due_date"] = 0.95
        elif ("date" in compact or "issued" in compact) and not fields["invoice_date"]:
            dt, amb = parse_date_str(line)
            if dt:
                fields["invoice_date"] = dt
                weights["invoice_date"] = 0.95
                date_ambiguous = amb

        # Tax ID / VAT No
        if not fields["vendor_tax_id"]:
            m_taxid = _TAX_ID.search(line)
            if m_taxid:
                fields["vendor_tax_id"] = m_taxid.group(1).strip()
                weights["vendor_tax_id"] = 0.95

        # Subtotal / Tax / Total
        amts = _extract_amounts_on_line(line)
        if amts:
            # "1 200.00" may be one amount or two columns, so a person has to look.
            certain = 0.7 if re.search(r"\d[ \u00a0\u202f]\d{3}[.,]\d{2}(?!\d)", line) else 0.95
            # "Total (incl. VAT)" is the total; "Total includes VAT of" states the tax.
            total_with_tax = re.match(r"(grand)?total(amount)?(due|payable)?[(\[]?incl(?!ude)", compact)
            # A smaller "total incl. tax" after the total is the tax it includes.
            if total_with_tax and fields["total"] is not None and amts[-1] < fields["total"]:
                fields["tax_amount"] = amts[-1]
                weights["tax_amount"] = certain
            elif any(k in compact for k in ("subtotal", "netamount", "totalbeforetax", "totalexcl")):
                fields["subtotal"] = amts[-1]
                weights["subtotal"] = certain
            elif any(k in compact for k in ("vat", "gst", "tax")) and "taxid" not in compact and not total_with_tax:
                if fields["tax_amount"] is None:
                    fields["tax_amount"] = amts[-1]
                    weights["tax_amount"] = certain
            elif any(k in compact for k in ("grandtotal", "totaldue", "amountdue", "total")):
                fields["total"] = amts[-1]
                weights["total"] = certain
            elif any(k in compact for k in ("amountpayable", "balancedue")) and "previous" not in compact:
                amount_payable = amts[-1]

        # Bank IBAN / SWIFT / Account
        if not fields["bank_iban"]:
            m_iban = re.search(r"\b([A-Z]{2}\d{2}[A-Z0-9\s]{10,30})\b", line.upper())
            if m_iban and ("IBAN" in compact.upper() or len(re.sub(r"\s+", "", m_iban.group(1))) >= 15):
                fields["bank_iban"] = re.sub(r"\s+", "", m_iban.group(1))
                weights["bank_iban"] = 0.95

        if not fields["bank_swift"]:
            m_swift = re.search(r"(?:swift|bic)[:.\s#-]*([A-Z0-9]{8,11})\b", line, re.I)
            if m_swift:
                fields["bank_swift"] = m_swift.group(1).upper()
                weights["bank_swift"] = 0.95

        if not fields["bank_account"] and ("account" in compact or "acct" in compact):
            m_acc = re.search(r"(?:(?:bank\s*)?account(?:\s*(?:no\.?|number))?|acct\s*#?)[:.\s#-]*((?=[A-Za-z-]*\d)[A-Za-z0-9-]{6,24})", line, re.I)
            if m_acc:
                fields["bank_account"] = m_acc.group(1).strip()
                weights["bank_account"] = 0.9

    if fields["total"] is None and amount_payable is not None:
        fields["total"] = amount_payable
        weights["total"] = 0.95

    # A bare "Reference:" is the invoice number only when nothing is labelled as one
    if not fields["invoice_number"]:
        for line in lines:
            if m_ref := re.match(r"\s*reference(?:\s*(?:no\.?|number))?\s*[:#]\s*(?!PO[-_]?\d)([A-Za-z0-9/-]*\d[A-Za-z0-9/-]*)",
                                 line, re.I):
                fields["invoice_number"] = m_ref.group(1)
                weights["invoice_number"] = 0.75
                break

    # Fallback date anywhere in text
    if not fields["invoice_date"]:
        for line in lines:
            dt, amb = parse_date_str(line)
            if dt:
                fields["invoice_date"] = dt
                weights["invoice_date"] = 0.7
                date_ambiguous = amb
                break

    # 4. Line items heuristic: description + 2..3 numbers where qty * unit_price ~= amount (rate columns are ignored)
    parsed_lines: list[dict[str, Any]] = []
    for line in lines:
        if any(k in line.lower() for k in ("subtotal", "total", "tax", "vat", "gst", "balance", "amount due")):
            continue
        no_rates = re.sub(r"\d+(?:[.,]\d+)?\s*%", "", line)
        raw_nums = re.findall(r"(?<!\d)(?:\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{2})|\d+[.,]\d{2}|\d+)(?!\d)", no_rates)
        nums = [v for m in raw_nums if (v := parse_amount(m)) is not None]
        if len(nums) >= 3:
            qty, unit_p, amt = nums[-3], nums[-2], nums[-1]
            if qty > 0 and abs(qty * unit_p - amt) <= 0.02:
                desc = re.sub(r"[\d.,\s]+$", "", line).strip()
                # Strip trailing numbers from description cleanly
                desc = re.split(r"\s+\d+(?:[.,]\d+)?\s+", line)[0].strip() or desc
                parsed_lines.append({
                    "line_no": len(parsed_lines) + 1,
                    "description": desc or f"Item {len(parsed_lines) + 1}",
                    "quantity": qty,
                    "unit_price": unit_p,
                    "amount": amt,
                    "tax_rate": None,
                })

    # If subtotal missing but lines + tax exist or total == subtotal
    if fields["subtotal"] is None and parsed_lines:
        fields["subtotal"] = round(sum(l["amount"] for l in parsed_lines), 2)
        weights["subtotal"] = 0.7

    field_meta = {k: _make_meta(v, weights.get(k, 0.7), tokens) for k, v in fields.items()}

    return {
        "fields": fields,
        "lines": parsed_lines,
        "field_meta": field_meta,
        "date_ambiguous": date_ambiguous,
    }
