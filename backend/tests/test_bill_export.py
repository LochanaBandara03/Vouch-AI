"""Tests for the CSV downloads built from confirmed invoices."""
from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal

import pytest

from app.api.routes.datasets import _parse
from app.bills.export import (
    audit_csv,
    full_csv,
    match_vendor,
    net_amount,
    require_one_currency,
    temporary_vendor_id,
)
from app.services.tables import TABLES

VENDORS = [
    {"vendor_id": "V001", "name": "Acme Supplies Ltd", "bank_account": "DE89 3704 0044 0532 0130 00"},
    {"vendor_id": "V002", "name": "Globex", "bank_account": "111222333"},
]


def bill(**over):
    row = {
        "id": "3f2a9c1e-0000-0000-0000-000000000001",
        "file_name": "a.pdf",
        "vendor_name": "Acme Supplies Ltd",
        "vendor_tax_id": None,
        "invoice_number": "INV-000535",
        "invoice_date": date(2026, 10, 15),
        "due_date": None,
        "currency": "USD",
        "subtotal": Decimal("300.00"),
        "tax_amount": Decimal("45.00"),
        "total": Decimal("345.00"),
        "po_reference": "PO00811",
        "bank_iban": None,
        "bank_account": None,
        "bank_swift": None,
    }
    return row | over


def read(text):
    return list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))


def test_audit_csv_has_the_upload_columns_and_loads_in_the_upload_parser():
    text = audit_csv([bill()], VENDORS)
    assert text.splitlines()[0] == ",".join(TABLES["invoices"])
    assert _parse("invoices", text.encode()) == [
        ["INV-3F2A9C1E", "INV-000535", "PO00811", "V001", "300.00", "2026-10-15"]
    ]


def test_audit_csv_leaves_missing_values_empty():
    row = read(audit_csv([bill(po_reference=None, invoice_date=None, invoice_number=None)], VENDORS))[0]
    assert row["po_id"] == row["invoice_date"] == row["invoice_number"] == ""


def test_amount_is_before_tax():
    assert net_amount(bill()) == Decimal("300.00")
    assert net_amount(bill(subtotal=None)) == Decimal("300.00")
    assert net_amount(bill(subtotal=None, tax_amount=None)) == Decimal("345.00")


def test_vendor_matched_by_bank_account_before_name():
    assert match_vendor(bill(bank_iban="DE89370400440532013000", vendor_name="Someone else"), VENDORS) == "V001"
    assert match_vendor(bill(bank_account="111222333"), VENDORS) == "V002"
    assert match_vendor(bill(vendor_name="ACME SUPPLIES, LTD."), VENDORS) == "V001"
    assert match_vendor(bill(vendor_name="Initech"), VENDORS) is None


def test_shared_bank_account_is_settled_by_name():
    vendors = VENDORS + [{"vendor_id": "V003", "name": "Initech", "bank_account": "111222333"}]
    assert match_vendor(bill(vendor_name="Globex", bank_account="111222333"), vendors) == "V002"
    assert match_vendor(bill(vendor_name="Initech", bank_account="111222333"), vendors) == "V003"


def test_names_without_latin_letters_do_not_match_each_other():
    vendors = [{"vendor_id": "V010", "name": "株式会社東京", "bank_account": None}]
    assert match_vendor(bill(vendor_name="ООО Ромашка"), vendors) is None
    assert match_vendor(bill(vendor_name="株式会社東京"), vendors) == "V010"
    assert temporary_vendor_id(bill(vendor_name="ООО Ромашка")) != temporary_vendor_id(bill(vendor_name="株式会社大阪"))


def test_unknown_vendor_gets_a_stable_temporary_id():
    first = bill(vendor_name="Initech Ltd")
    again = bill(id="9b000000-0000-0000-0000-000000000002", vendor_name="INITECH  LTD")
    rows = read(audit_csv([first, again], VENDORS))
    assert rows[0]["vendor_id"] == rows[1]["vendor_id"] == temporary_vendor_id(first)
    assert rows[0]["vendor_id"].startswith("NEW-")


def test_mixed_currencies_are_refused():
    require_one_currency(["USD", "usd"])
    with pytest.raises(ValueError, match="EUR, USD"):
        require_one_currency(["USD", "EUR"])
    with pytest.raises(ValueError, match="unknown, USD"):
        require_one_currency(["USD", None])
    with pytest.raises(ValueError):
        audit_csv([bill(), bill(currency="EUR")], VENDORS)


def test_full_csv_has_one_row_per_line_item_and_keeps_mixed_currencies():
    other = bill(id="9b000000-0000-0000-0000-000000000002", currency="EUR", vendor_name="Initech")
    lines = {
        str(bill()["id"]): [
            {"line_no": 1, "description": "Chairs", "quantity": Decimal("2"), "unit_price": Decimal("100.00"),
             "amount": Decimal("200.00"), "tax_rate": Decimal("15")},
            {"line_no": 2, "description": "Desk, oak", "quantity": Decimal("1"), "unit_price": Decimal("100.00"),
             "amount": Decimal("100.00"), "tax_rate": None},
        ]
    }
    rows = read(full_csv([bill(), other], lines, VENDORS))
    assert [(r["invoice_id"], r["line_no"], r["description"]) for r in rows] == [
        ("INV-3F2A9C1E", "1", "Chairs"),
        ("INV-3F2A9C1E", "2", "Desk, oak"),
        ("INV-9B000000", "", ""),
    ]
    assert rows[0]["line_amount"] == "200.00"
    assert rows[0]["total"] == "345.00"
    assert rows[2]["currency"] == "EUR"


def test_text_from_a_document_cannot_become_a_spreadsheet_formula():
    hostile = bill(vendor_name="=HYPERLINK(\"http://x\")", invoice_number="@SUM(A1)", subtotal=Decimal("-5.00"))
    row = read(full_csv([hostile], {}, []))[0]
    assert row["vendor_name"].startswith("'=")
    assert row["invoice_number"] == "'@SUM(A1)"
    assert row["subtotal"] == "-5.00"
    assert read(audit_csv([hostile], []))[0]["invoice_number"] == "'@SUM(A1)"


def test_bank_accounts_match_across_separators():
    assert match_vendor(bill(vendor_name="Other", bank_account="111-222-333"), VENDORS) == "V002"
    assert match_vendor(bill(vendor_name="Other", bank_iban="de89.3704.0044.0532.0130.00"), VENDORS) == "V001"


@pytest.mark.parametrize("one, other", [("කමල", "කාමල"), ("राम", "रामा"), ("கமலா", "கமல")])
def test_names_differing_only_in_a_vowel_sign_stay_different(one, other):
    vendors = [{"vendor_id": "V020", "name": one, "bank_account": None}]
    assert match_vendor(bill(vendor_name=other), vendors) is None
    assert match_vendor(bill(vendor_name=one), vendors) == "V020"
    assert temporary_vendor_id(bill(vendor_name=one)) != temporary_vendor_id(bill(vendor_name=other))


def test_the_same_name_in_another_unicode_form_matches():
    vendors = [{"vendor_id": "V021", "name": "Café Nord", "bank_account": None}]
    assert match_vendor(bill(vendor_name="CAFÉ NORD"), vendors) == "V021"


def test_leading_newline_is_escaped():
    assert read(full_csv([bill(vendor_name="\n=1+1")], {}, []))[0]["vendor_name"] == "'\n=1+1"
