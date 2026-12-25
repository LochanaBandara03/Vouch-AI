"""Tests for adding confirmed invoices to an audit upload."""
from __future__ import annotations

import io
from contextlib import nullcontext
from decimal import Decimal
from types import SimpleNamespace

import psycopg
import pandas as pd
import pytest
from fastapi import HTTPException, UploadFile

from app.services.evidence import FrameEvidenceSource  # noqa: E402
from app.api.routes import datasets
from app.api.routes.datasets import _overrides, _parse
from app.bills.intake import add_confirmed_invoices
from app.services.tables import TABLES
from tests.test_bill_export import VENDORS, bill

SECOND = "9b000000-0000-0000-0000-000000000002"


def csv_row(**over):
    row = {"invoice_id": "I-1", "invoice_number": "A-1", "po_id": "PO1", "vendor_id": "V001",
           "amount": "10", "invoice_date": "2026-01-01"} | over
    return [row[c] for c in TABLES["invoices"]]


def codes(warnings):
    return [w["code"] for w in warnings]


def test_confirmed_invoices_become_rows_in_upload_column_order():
    rows, preview, warnings = add_confirmed_invoices([], [bill()], VENDORS, {})
    assert [dict(zip(TABLES["invoices"], r)) for r in rows] == [{
        "invoice_id": "INV-3F2A9C1E", "invoice_number": "INV-000535", "po_id": "PO00811",
        "vendor_id": "V001", "amount": Decimal("300.00"), "invoice_date": bill()["invoice_date"],
    }]
    assert warnings == []
    assert preview[0]["matched"] is True and preview[0]["vendor_name"] == "Acme Supplies Ltd"


def test_unmatched_vendor_gets_a_temporary_id_and_a_warning():
    rows, preview, warnings = add_confirmed_invoices([], [bill(vendor_name="Initech")], VENDORS, {})
    assert rows[0][3].startswith("NEW-")
    assert preview[0]["matched"] is False
    assert codes(warnings) == ["unmatched_vendor"]
    assert warnings[0]["bill_id"] == str(bill()["id"])


def test_a_picked_vendor_replaces_the_match():
    unknown = bill(vendor_name="Initech")
    rows, preview, warnings = add_confirmed_invoices([], [unknown], VENDORS, {str(unknown["id"]): "V002"})
    assert rows[0][3] == "V002"
    assert preview[0]["matched"] is True and warnings == []


def test_a_picked_vendor_must_be_on_the_list_and_belong_to_a_chosen_invoice():
    with pytest.raises(ValueError, match="V999"):
        add_confirmed_invoices([], [bill()], VENDORS, {str(bill()["id"]): "V999"})
    with pytest.raises(ValueError, match="not selected"):
        add_confirmed_invoices([], [bill()], VENDORS, {SECOND: "V001"})


def test_repeated_invoice_numbers_are_kept_and_warned():
    twin = bill(id=SECOND, invoice_number="inv 000535")
    rows, _, warnings = add_confirmed_invoices([], [bill(), twin], VENDORS, {})
    assert len(rows) == 2
    assert codes(warnings) == ["repeated_invoice_number"] * 2

    rows, _, warnings = add_confirmed_invoices([csv_row(invoice_number="INV-000535")], [bill()], VENDORS, {})
    assert len(rows) == 1
    assert codes(warnings) == ["repeated_invoice_number", "currency_unchecked"]


def test_repeats_only_inside_the_csv_and_missing_numbers_are_not_warned():
    existing = [csv_row(), csv_row(invoice_id="I-2"), csv_row(invoice_id="I-3", invoice_number=None)]
    _, _, warnings = add_confirmed_invoices(existing, [bill(invoice_number=None)], VENDORS, {})
    assert codes(warnings) == ["currency_unchecked"]


def test_an_invoice_already_in_invoices_csv_is_not_added_again():
    rows, preview, warnings = add_confirmed_invoices(
        [csv_row(invoice_id="INV-3F2A9C1E", invoice_number="INV-000535")], [bill()], VENDORS, {})
    assert rows == []
    assert preview[0]["skipped"] is True
    assert codes(warnings) == ["already_in_invoices_csv"]


def test_mixed_currencies_are_refused():
    with pytest.raises(ValueError, match="different currencies"):
        add_confirmed_invoices([], [bill(), bill(id=SECOND, currency="EUR")], VENDORS, {})


def test_a_skipped_invoice_reports_what_invoices_csv_holds():
    existing = [csv_row(invoice_id="INV-3F2A9C1E", vendor_id="NEW-AAAA", po_id="PO9", amount="5")]
    rows, preview, warnings = add_confirmed_invoices(existing, [bill()], VENDORS, {str(bill()["id"]): "V002"})
    assert rows == []
    assert (preview[0]["vendor_id"], preview[0]["po_id"], preview[0]["amount"]) == ("NEW-AAAA", "PO9", "5")
    assert codes(warnings) == ["already_in_invoices_csv"]


def test_combining_with_invoices_csv_says_its_currency_cannot_be_checked():
    _, _, warnings = add_confirmed_invoices([csv_row()], [bill()], VENDORS, {})
    assert codes(warnings) == ["currency_unchecked"]
    assert "USD" in warnings[0]["message"] and warnings[0]["bill_id"] is None


def test_a_skipped_invoice_with_an_unlisted_vendor_is_not_matched_and_says_the_pick_is_ignored():
    existing = [csv_row(invoice_id="INV-3F2A9C1E", vendor_id="NEW-AAAA")]
    _, preview, warnings = add_confirmed_invoices(existing, [bill()], VENDORS, {str(bill()["id"]): "V002"})
    assert preview[0]["matched"] is False
    assert "picked V002 is not used" in warnings[0]["message"]


@pytest.mark.parametrize("raw", [b"invoice_id,po_id\n\xe9,1\n", b"invoice_id\n" + b"a" * 200_000], ids=["latin-1", "huge field"])
def test_an_unreadable_csv_is_a_422_not_a_crash(raw):
    with pytest.raises(HTTPException) as err:
        _parse("invoices", raw)
    assert err.value.status_code == 422


@pytest.mark.parametrize("raw", ["[" * 200_000, '{"a": ' + "1" * 5000 + "}", "nope", "[]"], ids=["too deep", "number too long", "not json", "not an object"])
def test_bad_vendor_overrides_are_a_422(raw):
    with pytest.raises(HTTPException) as err:
        _overrides(raw)
    assert err.value.status_code == 422


def test_the_preview_lists_the_vendors_to_pick_from(monkeypatch):
    monkeypatch.setattr(datasets, "confirmed_bills", lambda *_: [bill()])

    class Pool:
        def connection(self):
            return nullcontext()

    upload = UploadFile(io.BytesIO(b"vendor_id,name,country,bank_account,created_at\nV001,Acme Supplies Ltd,,,\n"))
    out = datasets.preview_invoices(
        vendors=upload, invoices=None, bill_ids=[bill()["id"]], vendor_overrides="{}",
        user=SimpleNamespace(org_id="o1"), pool=Pool())
    assert out["vendors"] == [{"vendor_id": "V001", "name": "Acme Supplies Ltd"}]


def test_an_oversized_csv_is_a_422(monkeypatch):
    monkeypatch.setattr(datasets, "MAX_CSV_MB", 0)
    with pytest.raises(HTTPException) as err:
        datasets._read("vendors", UploadFile(io.BytesIO(b"x")))
    assert err.value.status_code == 422 and "limit" in err.value.detail


def test_a_value_the_database_refuses_is_a_422():
    class Pool:
        def connection(self):
            return self

        def transaction(self):
            return nullcontext()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, *args):
            raise psycopg.errors.InvalidTextRepresentation("invalid input syntax for type numeric")

    def csv_for(table):
        return UploadFile(io.BytesIO((",".join(datasets.TABLES[table]) + "\n").encode()))

    files = {t: csv_for(t) for t in datasets.TABLES}
    with pytest.raises(HTTPException) as err:
        datasets.upload_dataset(name="d", bill_ids=[], vendor_overrides="{}",
                                user=SimpleNamespace(org_id="o1", id="u1"), pool=Pool(), **files)
    assert err.value.status_code == 422 and "could not be loaded" in err.value.detail


def test_a_blank_date_reads_as_none_in_evidence():
    frames = {"vendors": pd.DataFrame({"vendor_id": ["V1"], "created_at": pd.to_datetime([None])})}
    assert FrameEvidenceSource(frames, "o", "d").rows("vendors", "vendor_id", ["V1"])[0]["created_at"] is None
