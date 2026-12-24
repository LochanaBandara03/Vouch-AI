"""Unit tests for bulk invoice PDF/image OCR extraction, parsing, validation, storage, and LLM guard."""
from __future__ import annotations

import io
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from reportlab.pdfgen import canvas

from app.bills.lifecycle import IllegalBillTransition, check_transition
from app.bills.llm_extract import fill_missing_with_llm
from app.bills.ocr import extract_tokens, group_lines, sniff_mime
from app.bills.service import plain_value
from app.bills.parse import parse_amount, parse_bill, parse_date_str
from app.bills.storage import LocalFileStore
from app.bills.validate import is_clean, validate_bill


def _make_pdf_bytes(lines: list[str]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 780
    for line in lines:
        c.drawString(50, y, line)
        y -= 20
    c.save()
    return buf.getvalue()


def _make_png_bytes(lines: list[str]) -> bytes:
    img = Image.new("RGB", (900, 400), color="white")
    draw = ImageDraw.Draw(img)
    y = 30
    for line in lines:
        draw.text((30, y), line, fill="black")
        y += 35
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_sniff_mime_and_local_store(tmp_path):
    pdf = _make_pdf_bytes(["Hello Invoice"])
    png = _make_png_bytes(["Hello"])
    assert sniff_mime(pdf) == "application/pdf"
    assert sniff_mime(png) == "image/png"
    assert sniff_mime(b"not-a-valid-file") is None

    store = LocalFileStore(tmp_path)
    rel = store.save("org-1", "doc-1", "pdf", pdf)
    assert store.read(rel) == pdf
    store.delete(rel)
    with pytest.raises(FileNotFoundError):
        store.read(rel)
    with pytest.raises(ValueError):
        store.read("../escape.pdf")


def test_extract_text_layer_pdf_and_parse():
    pdf = _make_pdf_bytes([
        "Acme Supplies Ltd",
        "Invoice No: INV-000535",
        "Date: 2026-10-15",
        "PO Ref: PO00811",
        "Currency: USD",
        "Office Chairs 2 150.00 300.00",
        "Subtotal: 300.00",
        "VAT 15%: 45.00",
        "Total: 345.00",
        "IBAN: DE89370400440532013000",
    ])
    tokens, method, page_count = extract_tokens(pdf, "application/pdf")
    assert method == "text_layer"
    assert page_count == 1

    lines = group_lines(tokens)
    parsed = parse_bill(lines, tokens)
    f = parsed["fields"]
    assert f["vendor_name"] == "Acme Supplies Ltd"
    assert f["invoice_number"] == "INV-000535"
    assert f["invoice_date"] == "2026-10-15"
    assert f["po_reference"] == "PO00811"
    assert f["currency"] == "USD"
    assert f["subtotal"] == 300.0
    assert f["tax_amount"] == 45.0
    assert f["total"] == 345.0
    assert f["bank_iban"] == "DE89370400440532013000"
    assert len(parsed["lines"]) == 1

    checks, _ = validate_bill(f, parsed["lines"], parsed["field_meta"])
    assert not any(c["severity"] == "block" for c in checks)


def test_parse_dropped_spaces_and_european_amounts():
    assert parse_amount("1,234.56") == 1234.56
    assert parse_amount("1.234,56") == 1234.56

    dt, amb = parse_date_str("07/12/2026")
    assert dt == "2026-12-07"
    assert amb is True

    lines = [
        "Vendor 7 Ltd",
        "InvoiceNo:000535",
        "Date: 2026-09-01",
        "PORef:PO00811",
        "Subtotal: 1.000,00",
        "VAT15%: 150,00",
        "Total: 1.150,00 EUR",
    ]
    tokens = [{"page": 1, "text": l, "score": 0.96, "bbox": None, "source": "ocr"} for l in lines]
    parsed = parse_bill(lines, tokens)
    f = parsed["fields"]
    assert f["invoice_number"] == "000535"
    assert f["po_reference"] == "PO00811"
    assert f["subtotal"] == 1000.0
    assert f["tax_amount"] == 150.0
    assert f["total"] == 1150.0
    assert f["currency"] == "EUR"


def test_validator_catches_arithmetic_and_missing_required():
    fields = {
        "invoice_number": None,
        "invoice_date": "2026-10-01",
        "currency": "USD",
        "subtotal": 100.0,
        "tax_amount": 10.0,
        "total": 125.0,
        "bank_iban": "DE89370400440532013001",  # bad checksum
    }
    meta = {k: {"value": v, "confidence": 0.9, "source": "ocr"} for k, v in fields.items()}
    checks, updated_meta = validate_bill(fields, [], meta)
    codes = {c["code"] for c in checks}
    assert "missing_required" in codes
    assert "total_mismatch" in codes
    assert "invalid_iban" in codes
    assert updated_meta["total"]["confidence"] == 0.45


def test_llm_grounding_guard_rejects_hallucinations():
    class FakeResp:
        def __init__(self, content: str):
            self.content = content

    class FakeLLM:
        def invoke(self, _prompt: str):
            # po_reference is in OCR text; vendor_tax_id is hallucinated; subtotal is hallucinated
            return FakeResp('{"po_reference": "PO-9912", "vendor_tax_id": "FAKE-999", "subtotal": 9999.99}')

    lines = ["Acme Corp", "Invoice # 101", "PO-9912", "Total 500.00 USD"]
    fields = {"po_reference": None, "vendor_tax_id": None, "subtotal": None, "total": 500.0}
    meta = {
        "po_reference": {"value": None, "confidence": 0.0, "source": "missing"},
        "vendor_tax_id": {"value": None, "confidence": 0.0, "source": "missing"},
        "subtotal": {"value": None, "confidence": 0.0, "source": "missing"},
        "total": {"value": 500.0, "confidence": 0.95, "source": "ocr"},
    }
    out_fields, out_meta, info = fill_missing_with_llm(FakeLLM(), lines, fields, meta)
    assert info["used"] is True
    assert "po_reference" in info["accepted"]
    assert "vendor_tax_id" in info["rejected"]
    assert "subtotal" in info["rejected"]
    assert out_fields["po_reference"] == "PO-9912"
    assert out_meta["po_reference"]["source"] == "llm_grounded"
    assert out_fields["vendor_tax_id"] is None


def test_rapidocr_on_png_image():
    png = _make_png_bytes([
        "GLOBAL LOGISTICS INC",
        "Invoice No: INV-4421",
        "Date: 2026-11-01",
        "Total: 250.00 USD",
    ])
    tokens, method, pages = extract_tokens(png, "image/png")
    assert method == "ocr"
    assert pages == 1
    assert len(tokens) >= 1


def test_bill_lifecycle_transitions():
    check_transition("uploaded", "extracting")
    check_transition("extracting", "needs_review")
    check_transition("needs_review", "confirmed")
    with pytest.raises(IllegalBillTransition):
        check_transition("confirmed", "needs_review")


@pytest.mark.parametrize("line,expected", [
    ("Summit Security Consulting", None),
    ("Penetration Testing Engagement 1 500.00 500.00", None),
    ("VAT 10% 90.00", None),
    ("VAT: 12500.00", None),
    ("Tax ID: US-94-3312098", "US-94-3312098"),
    ("VAT Reg: DE298374651", "DE298374651"),
    ("VATReg:DE298374651", "DE298374651"),
    ("VAT No. GB123456789", "GB123456789"),
    ("VAT: GB123456789", "GB123456789"),
    ("VAT Registration Number: GB123456789", "GB123456789"),
    ("GSTIN 29ABCDE1234F1Z5", "29ABCDE1234F1Z5"),
    ("TIN: 123-456-789", "123-456-789"),
    ("VATNoGB123456789", "GB123456789"),
    ("VATIDDE298374651", "DE298374651"),
    ("VAT DE298374651", "DE298374651"),
    ("TaxIDUS-94-3312098", "US-94-3312098"),
    ("GSTIN29ABCDE1234F1Z5", "29ABCDE1234F1Z5"),
    ("TINNO:123456789", "123456789"),
    ("Tax ID Number: 94-3312098", "94-3312098"),
    ("VAT-ID: ATU12345678", "ATU12345678"),
    ("SVAT No: 12345", "12345"),
    ("Total incl. VAT 100000", None),
    ("VAT 12500 USD", None),
    ("VAT USD1250", None),
    ("VAT 18PCT 90.00", None),
    ("VAT INV-2024-001", None),
    ("Tinted Glass Panel 40000", None),
    ("VendorTaxID:US-94-3312098", "US-94-3312098"),
    ("SupplierVATNo:GB123456789", "GB123456789"),
    ("CompanyTIN:123456789", "123456789"),
    ("Vendor_TIN: 123456789", "123456789"),
    ("TIN123456789", "123456789"),
    ("TIN.123456789", "123456789"),
    ("TIN-123-456-789", "123-456-789"),
    ("VAT ATU12345678", "ATU12345678"),
    ("VAT ESB12345678", "ESB12345678"),
    ("VAT FRXX123456789", "FRXX123456789"),
    ("VAT: USD1250", None),
    ("VAT: LKR12500", None),
])
def test_vendor_tax_id_needs_a_real_label_and_value(line, expected):
    assert parse_bill([line], [])["fields"]["vendor_tax_id"] == expected


SAMPLES = Path(__file__).resolve().parents[2] / "data_gen" / "ocr"

# (file, vendor, invoice number, date, currency, subtotal, tax, total, PO, number of line items)
EXPECTED = [
    ("01_text_layer_clean", "Apex Cloud Services Ltd", "INV-2026-0101", "2026-10-12", "USD", 1500, 150, 1650, "PO00101", 2),
    ("02_scanned_image", "Nordic Freight & Logistics", "INV-2026-0204", "2026-10-18", "USD", 900, 90, 990, "PO00204", 1),
    ("03_european_eur", "Bavaria Precision GmbH", "RE-2026-0309", "2026-10-22", "EUR", 1250, 250, 1500, "PO00309", 1),
    ("04_scanned_skewed", "Meridian Office Equipment", "INV-2026-0415", "2026-10-28", "GBP", 800, 160, 960, "PO00415", 1),
    ("05_math_mismatch", "Summit Security Consulting", "INV-2026-0520", "2026-11-02", "USD", 500, 50, 600, "PO00520", 1),
    ("06_vendor_not_at_top", "Lanka Office Supplies (Pvt) Ltd", "LOS/2026/0611", "2026-11-05", "USD", 630, 113.4, 743.4, "PO00611", 2),
    ("07_other_labels", "Harbourline Marine Services", "HMS-7734", "2026-11-14", "SGD", 3600, 324, 3924, "PO00714", 2),
    ("08_extra_columns", "Castlegate Electrical Ltd", "CE-90881", "2026-11-09", "GBP", 435, 87, 522, "PO00808", 2),
    ("09_two_pages", "Orion Data Centres Inc", "ODC-2026-0917", "2026-11-12", "USD", 4300, 430, 4730, "PO00917", 3),
    ("10_compact_header", "Greenfield Catering Co", "GC-5521", "2026-11-03", "USD", 1080, 86.4, 1166.4, "PO01021", 2),
]


@pytest.mark.parametrize("name,vendor,number,day,currency,subtotal,tax,total,po,n_lines", EXPECTED,
                         ids=[row[0] for row in EXPECTED])
def test_sample_invoice_is_read_correctly(name, vendor, number, day, currency, subtotal, tax, total, po, n_lines):
    tokens, _, _ = extract_tokens((SAMPLES / f"invoice_{name}.pdf").read_bytes(), "application/pdf")
    parsed = parse_bill(group_lines(tokens), tokens)
    fields = parsed["fields"]
    got = [fields[k] for k in ("vendor_name", "invoice_number", "invoice_date", "currency",
                               "subtotal", "tax_amount", "total", "po_reference")]
    assert got == [vendor, number, day, currency, subtotal, tax, total, po]
    assert len(parsed["lines"]) == n_lines
    assert sum(line["amount"] for line in parsed["lines"]) == pytest.approx(subtotal)


@pytest.mark.parametrize("line,expected", [
    ("Account Number: 0098213455", "0098213455"),
    ("Bank Account Number: 0098213455", "0098213455"),
    ("Bank Account: ACCT-88412099", "ACCT-88412099"),
    ("Account Holder: Harbourline", None),
])
def test_bank_account_is_the_number_not_the_label(line, expected):
    assert parse_bill([line], [])["fields"]["bank_account"] == expected


@pytest.mark.parametrize("lines,expected", [
    (["Total 1,180.00", "Total includes VAT of 180.00"], {"total": 1180, "tax_amount": 180}),
    (["Total 1,180.00", "Total VAT included 180.00"], {"total": 1180, "tax_amount": 180}),
    (["VAT (18%) incl. 180.00"], {"tax_amount": 180}),
    (["Includes GST of 180.00"], {"tax_amount": 180}),
    (["Total (incl. VAT) 1,180.00"], {"total": 1180, "tax_amount": None}),
    (["Tax (on amount before tax) 180.00"], {"tax_amount": 180, "subtotal": None}),
    (["Total 1,180.00", "Amount Paid 1,180.00", "Balance Due 0.00"], {"total": 1180}),
    (["Total 1,180.00", "Previous balance due 300.00"], {"total": 1180}),
    (["Apex Ltd", "From: 2026-10-01 To: 2026-10-31"], {"vendor_name": "Apex Ltd"}),
    (["Apex Ltd", "From: Colombo Warehouse"], {"vendor_name": "Apex Ltd"}),
    (["Copy Centre Ltd", "12 Main St"], {"vendor_name": "Copy Centre Ltd"}),
    (["Original Foods (Pvt) Ltd", "12 Main St"], {"vendor_name": "Original Foods (Pvt) Ltd"}),
    (["Sold To Solutions Ltd", "12 Main St"], {"vendor_name": "Sold To Solutions Ltd"}),
    (["Original for recipient", "Apex Ltd"], {"vendor_name": "Apex Ltd"}),
    (["Invoice No/Date: 4567 / 2026-10-01"], {"invoice_number": None}),
    (["Invoice#/Ref: 889"], {"invoice_number": None}),
    (["Invoice No: 45/Date: 12/10/2026"], {"invoice_number": "45"}),
    (["Invoice No: INV/A/12"], {"invoice_number": "INV/A/12"}),
    (["TIN-2000 tray 5.00"], {"vendor_tax_id": None}),
    (["Sealant TIN.500ML x 2"], {"vendor_tax_id": None}),
    (["Tin-2024A Container"], {"vendor_tax_id": None}),
    (["Elevat: 123456"], {"vendor_tax_id": None}),
    (["VAT ID: LKR123456"], {"vendor_tax_id": "LKR123456"}),
    (["VAT No: AED100123456700003"], {"vendor_tax_id": "AED100123456700003"}),
    (["TIN: SGD12345"], {"vendor_tax_id": "SGD12345"}),
    (["VAT: CAD1250"], {"vendor_tax_id": None}),
])
def test_parser_keeps_what_it_read_before(lines, expected):
    fields = parse_bill(lines, [])["fields"]
    assert {key: fields[key] for key in expected} == expected


def test_percentages_stay_in_line_item_descriptions():
    lines = parse_bill(["Isopropyl 70% solution 3 4.00 12.00"], [])["lines"]
    assert [(ln["description"], ln["quantity"], ln["amount"]) for ln in lines] == [("Isopropyl 70% solution", 3, 12)]


@pytest.mark.parametrize("lines,expected", [
    (["Supplier: Acme Ltd Date: 2026-01-01"], {"vendor_name": "Acme Ltd"}),
    (["Seller: Acme Ltd Buyer: Zed PLC"], {"vendor_name": "Acme Ltd"}),
    (["Vendor: Acme Ltd    Invoice No: 7"], {"vendor_name": "Acme Ltd"}),
    (["Total 118.00", "Total Inclusive VAT 18.00"], {"total": 118, "tax_amount": 18}),
    (["Total 118.00", "Total incl. VAT 18.00"], {"total": 118, "tax_amount": 18}),
    (["Total 100.00", "Total incl. VAT 118.00"], {"total": 118}),
    (["Reference: PO00714"], {"invoice_number": None, "po_reference": "PO00714"}),
])
def test_neighbouring_text_does_not_change_a_field(lines, expected):
    fields = parse_bill(lines, [])["fields"]
    assert {key: fields[key] for key in expected} == expected


def _read_sample(name):
    tokens, _, _ = extract_tokens((SAMPLES / f"invoice_{name}.pdf").read_bytes(), "application/pdf")
    parsed = parse_bill(group_lines(tokens), tokens)
    checks, meta = validate_bill(parsed["fields"], parsed["lines"], parsed["field_meta"],
                                 date_ambiguous=parsed["date_ambiguous"])
    return parsed["fields"], meta, checks


@pytest.mark.parametrize("name,clean", [
    ("01_text_layer_clean", True),
    ("03_european_eur", True),
    ("06_vendor_not_at_top", True),
    ("05_math_mismatch", False),     # blocking check
    ("07_other_labels", False),      # invoice number only from "Reference:"
    ("10_compact_header", False),    # ambiguous date warning
])
def test_only_clean_samples_can_be_bulk_confirmed(name, clean):
    assert is_clean(*_read_sample(name)) is clean


@pytest.mark.parametrize("change", [
    {"total": {"confidence": 0.6, "source": "llm_grounded"}},
    {"subtotal": {"confidence": 0.7}},
    {"tax_amount": {"value": None, "confidence": 0.0}},
    {"vendor_name": {"confidence": 0.3}},
    {"vendor_name": {"source": "llm_grounded"}},
    {"invoice_number": {"value": None, "confidence": 0.0}},
])
def test_a_doubtful_field_needs_a_person(change):
    fields, meta, checks = _read_sample("01_text_layer_clean")
    for name, patch in change.items():
        meta[name] = {**meta[name], **patch}
        fields[name] = patch.get("value", fields[name])
    assert is_clean(fields, meta, checks) is False


def test_a_missing_vendor_needs_a_person():
    fields, meta, checks = _read_sample("01_text_layer_clean")
    assert is_clean({**fields, "vendor_name": None}, meta, checks) is False


def _ocr_token(text, score):
    return {"page": 1, "text": text, "score": score, "bbox": None, "source": "ocr"}


@pytest.mark.parametrize("written,key", [
    ("Total: 7,250.00", "total"),
    ("Date: 25 Mar 2026", "invoice_date"),
])
def test_a_badly_scanned_value_keeps_its_low_score(written, key):
    tokens = [_ocr_token("Acme Ltd", 0.99), _ocr_token(written, 0.3)]
    meta = parse_bill([t["text"] for t in tokens], tokens)["field_meta"]
    assert meta[key]["confidence"] < 0.4


@pytest.mark.parametrize("field,stored,sent", [
    ("total", Decimal("1650.00"), 1650.0),
    ("total", Decimal("1650.00"), "1650"),
    ("invoice_date", date(2026, 10, 12), "2026-10-12"),
    ("due_date", None, ""),
])
def test_an_unchanged_value_compares_equal_and_is_json_safe(field, stored, sent):
    assert plain_value(field, stored) == plain_value(field, sent)
    json.dumps(plain_value(field, stored))


@pytest.mark.parametrize("subtotal,tax,total,values,clean", [
    ("1 200.00", "180.00", "1 380.00", (1200, 180, 1380), False),   # a space could also separate columns
    ("1 200,00", "180,00", "1 380,00", (1200, 180, 1380), False),
    ("2'450.00", "198.45", "2'648.45", (2450, 198.45, 2648.45), True),
    ("12 000 000.00", "1.00", "12 000 001.00", (12000000, 1, 12000001), False),
])
def test_space_and_apostrophe_thousands_keep_their_leading_digits(subtotal, tax, total, values, clean):
    lines = ["Acme Ltd", "Invoice No: A-1", "Date: 2026-11-01", "Currency: CHF",
             f"Subtotal: {subtotal}", f"Tax: {tax}", f"Total: {total}"]
    tokens = [{"page": 1, "text": line, "score": 1.0, "bbox": None, "source": "text_layer"} for line in lines]
    parsed = parse_bill(lines, tokens)
    fields = parsed["fields"]
    assert (fields["subtotal"], fields["tax_amount"], fields["total"]) == values
    checks, meta = validate_bill(fields, parsed["lines"], parsed["field_meta"])
    assert is_clean(fields, meta, checks) is clean
