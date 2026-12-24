"""Bill extraction, review, and dataset promotion service."""
from __future__ import annotations

import json
import time
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from app.bills.export import (
    audit_csv,
    full_csv,
    invoice_id,
    match_vendor,
    net_amount,
    require_one_currency,
)
from app.bills.lifecycle import IllegalBillTransition, check_transition
from app.bills.llm_extract import fill_missing_with_llm
from app.bills.ocr import MIME_EXT, extract_tokens, group_lines
from app.bills.parse import parse_bill
from app.bills.storage import FileStore
from app.bills.validate import is_clean, validate_bill

EXTRACTOR_VERSION = "rapidocr-v1"
HEADER_FIELDS = (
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


NUMERIC_FIELDS = ("subtotal", "tax_amount", "total")


def plain_value(field: str, value: Any) -> Any:
    """One comparable, JSON-safe form for a field, whether it came from the database or a form."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if field in NUMERIC_FIELDS:
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return str(value).strip()


def duplicate_keys(conn: Any, org_id: str) -> set[tuple[str, float]]:
    """(invoice number, total) pairs carried by more than one bill that has not been rejected."""
    rows = conn.execute(
        """select lower(b.invoice_number) as number, b.total
           from bills b join bill_documents d on d.id = b.document_id and d.org_id = b.org_id
           where b.org_id = %s and d.status <> 'rejected'
             and b.invoice_number is not null and b.total is not null
           group by lower(b.invoice_number), b.total
           having count(*) > 1""",
        (org_id,),
    ).fetchall()
    return {(r["number"], float(r["total"])) for r in rows}


def is_duplicate(row: dict[str, Any], keys: set[tuple[str, float]]) -> bool:
    if not row.get("invoice_number") or row.get("total") is None:
        return False
    return (str(row["invoice_number"]).lower(), float(row["total"])) in keys


def _has_twin(conn: Any, org_id: str, document_id: Any, number: Any, total: Any) -> bool:
    """Whether another bill in the organisation has this invoice number and total."""
    if not number or total is None:
        return False
    return conn.execute(
        """select 1 from bills b
           where b.org_id = %s and b.document_id <> %s
             and lower(coalesce(b.invoice_number, '')) = lower(%s)
             and b.total = %s
           limit 1""",
        (org_id, document_id, str(number), total),
    ).fetchone() is not None


def extract_document(
    pool: ConnectionPool,
    file_store: FileStore,
    org_id: str,
    document_id: str,
    *,
    max_pages: int = 10,
    llm: Any = None,
) -> None:
    """Run OCR/text-layer extraction, parsing, optional LLM fill, and validation."""
    with pool.connection() as conn:
        doc = conn.execute(
            "select id, org_id, file_path, mime_type, status from bill_documents where id = %s and org_id = %s",
            (document_id, org_id),
        ).fetchone()
        if not doc:
            return
        check_transition(doc["status"], "extracting")
        conn.execute(
            "update bill_documents set status = 'extracting', error = null, updated_at = now() where id = %s and org_id = %s",
            (document_id, org_id),
        )

    t0 = time.monotonic()
    try:
        raw = file_store.read(doc["file_path"])
        tokens, method, page_count = extract_tokens(raw, doc["mime_type"], max_pages=max_pages)
        lines = group_lines(tokens)
        parsed = parse_bill(lines, tokens)
        fields = parsed["fields"]
        field_meta = parsed["field_meta"]
        parsed_lines = parsed["lines"]

        llm_info = {"used": False, "accepted": [], "rejected": []}
        if llm is not None:
            fields, field_meta, llm_info = fill_missing_with_llm(llm, lines, fields, field_meta)

        with pool.connection() as conn:
            dup = _has_twin(conn, org_id, document_id, fields.get("invoice_number"), fields.get("total"))

        checks, field_meta = validate_bill(
            fields,
            parsed_lines,
            field_meta,
            date_ambiguous=bool(parsed.get("date_ambiguous")),
            duplicate_match=dup,
        )
        elapsed_ms = int((time.monotonic() - t0) * 1000)

        with pool.connection() as conn, conn.transaction():
            conn.execute(
                """insert into bill_extractions
                   (document_id, org_id, extractor_version, method, llm_model, tokens, proposed, checks, ms)
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    document_id,
                    org_id,
                    EXTRACTOR_VERSION,
                    method,
                    getattr(llm, "model_name", None) if llm_info.get("used") else None,
                    Jsonb(tokens),
                    Jsonb({"fields": fields, "lines": parsed_lines, "llm": llm_info}),
                    Jsonb(checks),
                    elapsed_ms,
                ),
            )

            existing_bill = conn.execute(
                "select * from bills where document_id = %s and org_id = %s",
                (document_id, org_id),
            ).fetchone()

            if existing_bill:
                # Preserve human-edited fields on re-extract
                old_meta = existing_bill.get("field_meta") or {}
                merged_fields = {}
                merged_meta = {}
                for f in HEADER_FIELDS:
                    if isinstance(old_meta.get(f), dict) and old_meta[f].get("source") == "human":
                        merged_fields[f] = existing_bill.get(f)
                        merged_meta[f] = old_meta[f]
                    else:
                        merged_fields[f] = fields.get(f)
                        merged_meta[f] = field_meta.get(f, {})
                bill_id = existing_bill["id"]
                stored_lines = conn.execute(
                    "select amount from bill_lines where bill_id = %s and org_id = %s", (bill_id, org_id)
                ).fetchall()
                date_is_parsed = (old_meta.get("invoice_date") or {}).get("source") != "human"
                checks, merged_meta = validate_bill(
                    merged_fields,
                    stored_lines,
                    merged_meta,
                    date_ambiguous=date_is_parsed and bool(parsed.get("date_ambiguous")),
                    duplicate_match=_has_twin(
                        conn, org_id, document_id, merged_fields["invoice_number"], merged_fields["total"]
                    ),
                )
                conn.execute(
                    """update bills set
                       vendor_name=%s, vendor_tax_id=%s, invoice_number=%s, invoice_date=%s, due_date=%s,
                       currency=%s, subtotal=%s, tax_amount=%s, total=%s, po_reference=%s,
                       bank_iban=%s, bank_account=%s, bank_swift=%s,
                       field_meta=%s, checks=%s, updated_at=now()
                       where id = %s and org_id = %s""",
                    (
                        *[merged_fields[f] for f in HEADER_FIELDS],
                        Jsonb(merged_meta),
                        Jsonb(checks),
                        bill_id,
                        org_id,
                    ),
                )
            else:
                bill_id = conn.execute(
                    """insert into bills
                       (document_id, org_id, vendor_name, vendor_tax_id, invoice_number, invoice_date, due_date,
                        currency, subtotal, tax_amount, total, po_reference, bank_iban, bank_account, bank_swift,
                        field_meta, checks)
                       values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                       returning id""",
                    (
                        document_id,
                        org_id,
                        *[fields[f] for f in HEADER_FIELDS],
                        Jsonb(field_meta),
                        Jsonb(checks),
                    ),
                ).fetchone()["id"]
                for line in parsed_lines:
                    conn.execute(
                        """insert into bill_lines
                           (bill_id, org_id, line_no, description, quantity, unit_price, amount, tax_rate)
                           values (%s, %s, %s, %s, %s, %s, %s, %s)""",
                        (
                            bill_id,
                            org_id,
                            line["line_no"],
                            line.get("description"),
                            line.get("quantity"),
                            line.get("unit_price"),
                            line.get("amount"),
                            line.get("tax_rate"),
                        ),
                    )

            conn.execute(
                "update bill_documents set status = 'needs_review', page_count = %s, updated_at = now() where id = %s and org_id = %s",
                (page_count, document_id, org_id),
            )
    except Exception as exc:
        with pool.connection() as conn:
            conn.execute(
                "update bill_documents set status = 'failed', error = %s, updated_at = now() where id = %s and org_id = %s",
                (str(exc)[:500], document_id, org_id),
            )


def update_bill_fields(
    pool: ConnectionPool,
    org_id: str,
    bill_id: str,
    user_id: str,
    updates: dict[str, Any],
    lines: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Apply human corrections to a bill, log bill_edits, and re-run validation."""
    with pool.connection() as conn, conn.transaction():
        # Same lock as bulk confirm, so an edit and a confirm cannot interleave.
        doc = conn.execute(
            """select d.status from bill_documents d join bills b on b.document_id = d.id
               where b.id = %s and d.org_id = %s for update of d, b""",
            (bill_id, org_id),
        ).fetchone()
        bill = conn.execute(
            "select * from bills where id = %s and org_id = %s",
            (bill_id, org_id),
        ).fetchone()
        if not bill:
            return None

        meta = dict(bill.get("field_meta") or {})
        fields = {f: bill.get(f) for f in HEADER_FIELDS}

        changed = lines is not None
        for f, new_val in updates.items():
            if f not in HEADER_FIELDS:
                continue
            old_val = plain_value(f, fields.get(f))
            new_val = plain_value(f, new_val)
            # The review page sends every field; only a changed one becomes a human value.
            if old_val == new_val:
                continue
            conn.execute(
                """insert into bill_edits (bill_id, org_id, field, old_value, new_value, edited_by)
                   values (%s, %s, %s, %s, %s, %s)""",
                (bill_id, org_id, f, Jsonb(old_val), Jsonb(new_val), user_id),
            )
            changed = True
            fields[f] = new_val
            meta[f] = {"value": new_val, "confidence": 1.0, "source": "human", "page": None, "bbox": None}

        if changed and doc and doc["status"] == "confirmed":
            # Raising undoes the edit log rows above: what a person confirmed is what the audit gets.
            raise IllegalBillTransition("This invoice is confirmed and can no longer be changed")

        if lines is not None:
            conn.execute("delete from bill_lines where bill_id = %s and org_id = %s", (bill_id, org_id))
            for idx, ln in enumerate(lines, start=1):
                conn.execute(
                    """insert into bill_lines
                       (bill_id, org_id, line_no, description, quantity, unit_price, amount, tax_rate)
                       values (%s, %s, %s, %s, %s, %s, %s, %s)""",
                    (
                        bill_id,
                        org_id,
                        idx,
                        ln.get("description"),
                        ln.get("quantity"),
                        ln.get("unit_price"),
                        ln.get("amount"),
                        ln.get("tax_rate"),
                    ),
                )
            current_lines = lines
        else:
            current_lines = conn.execute(
                "select line_no, description, quantity, unit_price, amount, tax_rate from bill_lines where bill_id = %s and org_id = %s order by line_no",
                (bill_id, org_id),
            ).fetchall()

        # The date stays ambiguous until someone changes it.
        date_ambiguous = (meta.get("invoice_date") or {}).get("source") != "human" and any(
            c.get("code") == "ambiguous_date" for c in (bill.get("checks") or [])
        )
        checks, meta = validate_bill(
            fields,
            current_lines,
            meta,
            date_ambiguous=date_ambiguous,
            duplicate_match=_has_twin(conn, org_id, bill["document_id"], fields["invoice_number"], fields["total"]),
        )
        conn.execute(
            """update bills set
               vendor_name=%s, vendor_tax_id=%s, invoice_number=%s, invoice_date=%s, due_date=%s,
               currency=%s, subtotal=%s, tax_amount=%s, total=%s, po_reference=%s,
               bank_iban=%s, bank_account=%s, bank_swift=%s,
               field_meta=%s, checks=%s, updated_at=now()
               where id = %s and org_id = %s""",
            (
                *[fields[f] for f in HEADER_FIELDS],
                Jsonb(meta),
                Jsonb(checks),
                bill_id,
                org_id,
            ),
        )
        return conn.execute("select * from bills where id = %s and org_id = %s", (bill_id, org_id)).fetchone()


def mark_confirmed(conn: Any, org_id: str, user_id: str, document_id: Any) -> None:
    conn.execute(
        "update bill_documents set status = 'confirmed', updated_at = now() where id = %s and org_id = %s",
        (document_id, org_id),
    )
    conn.execute(
        "update bills set confirmed_by = %s, confirmed_at = now(), updated_at = now() "
        "where document_id = %s and org_id = %s",
        (user_id, document_id, org_id),
    )


def confirm_clean_bills(pool: ConnectionPool, org_id: str, user_id: str, document_ids: list[str]) -> list[str]:
    """Confirm those of the listed documents that are still clean. Returns the confirmed document ids."""
    with pool.connection() as conn, conn.transaction():
        rows = conn.execute(
            """select b.*, d.id as document_id
               from bill_documents d
               join bills b on b.document_id = d.id and b.org_id = d.org_id
               where d.org_id = %s and d.status = 'needs_review' and d.id = any(%s::uuid[])
               for update of d, b""",
            (org_id, document_ids),
        ).fetchall()
        keys = duplicate_keys(conn, org_id)
        confirmed = [
            r["document_id"] for r in rows
            if not is_duplicate(r, keys) and is_clean(r, r.get("field_meta") or {}, r.get("checks") or [])
        ]
        for document_id in confirmed:
            mark_confirmed(conn, org_id, user_id, document_id)
    return [str(document_id) for document_id in confirmed]


def confirmed_bills(conn: Any, org_id: str, bill_ids: list[str]) -> list[dict[str, Any]]:
    """The organisation's bills with these ids, all of which a person must have confirmed."""
    rows = conn.execute(
        """select b.*, d.status as doc_status, d.file_name
           from bills b
           join bill_documents d on d.id = b.document_id and d.org_id = b.org_id
           where b.org_id = %s and b.id = any(%s::uuid[])
           order by d.created_at, b.id""",
        (org_id, bill_ids),
    ).fetchall()
    if len(rows) != len(set(bill_ids)):
        raise ValueError("One or more bills were not found")
    unconfirmed = [r["file_name"] for r in rows if r["doc_status"] != "confirmed"]
    if unconfirmed:
        raise ValueError(f"Only confirmed bills can be used (not confirmed: {', '.join(unconfirmed)})")
    return rows


def _dataset_vendors(conn: Any, org_id: str, dataset_id: str) -> list[dict[str, Any]]:
    return conn.execute(
        "select vendor_id, name, bank_account from vendors where dataset_id = %s and org_id = %s order by vendor_id",
        (dataset_id, org_id),
    ).fetchall()


def record_promotion(
    conn: Any, org_id: str, bill_id: Any, dataset_id: Any, vendor_id: str | None, po_id: str | None, inv_id: str
) -> None:
    """Note on the bill which dataset and invoice it became."""
    conn.execute(
        """update bills set
           matched_dataset_id = %s, matched_vendor_id = %s, matched_po_id = %s,
           promoted_invoice_id = %s, updated_at = now()
           where id = %s and org_id = %s""",
        (dataset_id, vendor_id, po_id, inv_id, bill_id, org_id),
    )


def export_bills_csv(
    pool: ConnectionPool,
    org_id: str,
    bill_ids: list[str],
    kind: Literal["audit", "full"],
    *,
    dataset_id: str | None = None,
) -> str:
    """CSV text for confirmed bills: "audit" is invoices.csv, "full" has every extracted value."""
    with pool.connection() as conn:
        rows = confirmed_bills(conn, org_id, bill_ids)
        vendors: list[dict[str, Any]] = []
        if dataset_id:
            if not conn.execute(
                "select 1 from datasets where id = %s and org_id = %s", (dataset_id, org_id)
            ).fetchone():
                raise ValueError("Dataset not found")
            vendors = _dataset_vendors(conn, org_id, dataset_id)
        if kind == "audit":
            return audit_csv(rows, vendors)
        lines = conn.execute(
            """select bill_id, line_no, description, quantity, unit_price, amount, tax_rate
               from bill_lines where org_id = %s and bill_id = any(%s::uuid[])
               order by bill_id, line_no""",
            (org_id, bill_ids),
        ).fetchall()

    lines_by_bill: dict[str, list[dict[str, Any]]] = {}
    for line in lines:
        lines_by_bill.setdefault(str(line["bill_id"]), []).append(line)
    return full_csv(rows, lines_by_bill, vendors)


def promote_bills_to_dataset(
    pool: ConnectionPool,
    org_id: str,
    user_id: str,
    bill_ids: list[str],
    *,
    dataset_id: str | None = None,
    dataset_name: str | None = None,
) -> dict[str, Any]:
    """Promote confirmed bills into a dataset's `invoices` table (existing or newly created)."""
    if not bill_ids:
        raise ValueError("No bill IDs provided")
    if not dataset_id and not dataset_name:
        raise ValueError("Provide either dataset_id or dataset_name")

    with pool.connection() as conn, conn.transaction():
        rows = confirmed_bills(conn, org_id, bill_ids)

        if dataset_id:
            ds = conn.execute(
                "select id, name, row_counts from datasets where id = %s and org_id = %s",
                (dataset_id, org_id),
            ).fetchone()
            if not ds:
                raise ValueError("Target dataset not found")
            target_dataset_id = str(ds["id"])
            target_dataset_name = ds["name"]
            row_counts = dict(ds["row_counts"] or {})
        else:
            target_dataset_id = str(
                conn.execute(
                    "insert into datasets (org_id, name, row_counts, created_by) values (%s, %s, %s, %s) returning id",
                    (org_id, dataset_name, Jsonb({}), user_id),
                ).fetchone()["id"]
            )
            target_dataset_name = dataset_name
            row_counts = {}

        # Bills promoted here earlier count too: the dataset's amounts must stay in one currency.
        # Found through the invoice rows, because promoting a bill elsewhere moves its matched_dataset_id.
        earlier = conn.execute(
            """select distinct b.currency from invoices i
               join bills b on b.org_id = i.org_id and i.invoice_id = 'INV-' || upper(left(b.id::text, 8))
               where i.org_id = %s and i.dataset_id = %s and not (b.id = any(%s::uuid[]))""",
            (org_id, target_dataset_id, bill_ids),
        ).fetchall()
        require_one_currency([r.get("currency") for r in [*rows, *earlier]])

        # Load existing vendors and POs in target dataset for matching
        vendors = _dataset_vendors(conn, org_id, target_dataset_id)
        pos = conn.execute(
            "select po_id from purchase_orders where dataset_id = %s and org_id = %s",
            (target_dataset_id, org_id),
        ).fetchall()
        po_set = {p["po_id"] for p in pos}

        promoted: list[dict[str, Any]] = []
        created_vendors = 0

        for r in rows:
            matched_vendor_id = match_vendor(r, vendors)

            # If building a standalone dataset with no vendors yet, create a vendor record
            if not matched_vendor_id and not dataset_id and r.get("vendor_name"):
                new_vid = f"V-{uuid.uuid4().hex[:6].upper()}"
                conn.execute(
                    """insert into vendors (dataset_id, org_id, vendor_id, name, bank_account)
                       values (%s, %s, %s, %s, %s)""",
                    (target_dataset_id, org_id, new_vid, r["vendor_name"], r.get("bank_iban") or r.get("bank_account")),
                )
                vendors.append({"vendor_id": new_vid, "name": r["vendor_name"],
                                "bank_account": r.get("bank_iban") or r.get("bank_account")})
                matched_vendor_id = new_vid
                created_vendors += 1

            po_ref = r.get("po_reference")
            matched_po_id = po_ref if po_ref and po_ref in po_set else po_ref

            amount = net_amount(r)
            inv_id = invoice_id(r)

            conn.execute(
                """insert into invoices (dataset_id, org_id, invoice_id, invoice_number, po_id, vendor_id, amount, invoice_date)
                   values (%s, %s, %s, %s, %s, %s, %s, %s)
                   on conflict (dataset_id, invoice_id) do update set
                     invoice_number = excluded.invoice_number,
                     po_id = excluded.po_id,
                     vendor_id = excluded.vendor_id,
                     amount = excluded.amount,
                     invoice_date = excluded.invoice_date""",
                (
                    target_dataset_id,
                    org_id,
                    inv_id,
                    r.get("invoice_number"),
                    matched_po_id,
                    matched_vendor_id,
                    amount,
                    r.get("invoice_date"),
                ),
            )

            record_promotion(conn, org_id, r["id"], target_dataset_id, matched_vendor_id, matched_po_id, inv_id)
            promoted.append({"bill_id": str(r["id"]), "invoice_id": inv_id, "vendor_id": matched_vendor_id})

        inv_count = conn.execute(
            "select count(*) as c from invoices where dataset_id = %s and org_id = %s",
            (target_dataset_id, org_id),
        ).fetchone()["c"]
        row_counts["invoices"] = inv_count
        if created_vendors:
            vend_count = conn.execute(
                "select count(*) as c from vendors where dataset_id = %s and org_id = %s",
                (target_dataset_id, org_id),
            ).fetchone()["c"]
            row_counts["vendors"] = vend_count

        conn.execute(
            "update datasets set row_counts = %s where id = %s and org_id = %s",
            (Jsonb(row_counts), target_dataset_id, org_id),
        )

    return {
        "dataset_id": target_dataset_id,
        "dataset_name": target_dataset_name,
        "promoted_count": len(promoted),
        "promoted": promoted,
        "row_counts": row_counts,
    }
