import csv
import io
import json
import uuid

import psycopg
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from app.bills.intake import add_confirmed_invoices
from app.bills.service import confirmed_bills, record_promotion
from app.core.db import get_pool
from app.core.security import CurrentUser, get_any_user, get_current_user, require_role
from app.services.tables import OPTIONAL_COLUMNS, TABLES

router = APIRouter(tags=["datasets"])


@router.get("/me")
def me(user: CurrentUser = Depends(get_any_user)):
    # The only route open to pending accounts, so the UI can show the waiting screen.
    return {"id": user.id, "email": user.email, "role": user.role, "status": user.status,
            "requested_role": user.requested_role, "org_id": user.org_id}


@router.get("/datasets")
def list_datasets(user: CurrentUser = Depends(get_current_user), pool: ConnectionPool = Depends(get_pool)):
    with pool.connection() as conn:
        return conn.execute(
            "select id, name, row_counts, created_at from datasets where org_id = %s order by created_at desc",
            (user.org_id,)).fetchall()


def _parse(table: str, raw: bytes) -> list[list]:
    columns = list(TABLES[table])
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        present, records = reader.fieldnames or [], list(reader)
    except (UnicodeDecodeError, csv.Error):
        raise HTTPException(422, f"{table}.csv is not a readable UTF-8 CSV file")
    missing = [c for c in columns if c not in present and c not in OPTIONAL_COLUMNS.get(table, ())]
    if missing:
        raise HTTPException(422, f"{table}.csv is missing columns: {', '.join(missing)}")
    return [[(row.get(c) or None) for c in columns] for row in records]


MAX_CSV_MB = 20


def _read(table: str, upload: UploadFile) -> list[list]:
    raw = upload.file.read(MAX_CSV_MB * 1024 * 1024 + 1)
    if len(raw) > MAX_CSV_MB * 1024 * 1024:
        raise HTTPException(422, f"{table}.csv exceeds the {MAX_CSV_MB} MB limit")
    return _parse(table, raw)


MAX_BILLS = 900  # a multipart form takes 1000 fields, and each id is one


def _overrides(raw: str) -> dict[str, str]:
    """The vendor picks, sent as a JSON object of bill id to vendor id."""
    try:
        picks = json.loads(raw or "{}")
    except (ValueError, RecursionError):  # not JSON, a number too long to read, or nested too deep
        picks = None
    if not isinstance(picks, dict) or not all(isinstance(v, str) for v in picks.values()):
        raise HTTPException(422, "vendor_overrides must be a JSON object of bill id to vendor id")
    return {str(k).lower(): v for k, v in picks.items() if v}


def _bill_rows(conn, org_id: str, bill_ids: list[uuid.UUID], parsed: dict[str, list[list]], overrides: str):
    """The chosen confirmed bills as invoice rows, matched against the uploaded vendors.csv."""
    if len(bill_ids) > MAX_BILLS:
        raise HTTPException(422, f"Choose at most {MAX_BILLS} confirmed invoices")
    picks = _overrides(overrides)
    vendors = [dict(zip(TABLES["vendors"], row)) for row in parsed["vendors"]]
    try:
        bills = confirmed_bills(conn, org_id, [str(i) for i in bill_ids])
        rows, preview, warnings = add_confirmed_invoices(parsed.get("invoices", []), bills, vendors, picks)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return bills, rows, preview, warnings


@router.post("/datasets/preview-invoices")
def preview_invoices(
    vendors: UploadFile = File(...),
    invoices: UploadFile | None = File(None),
    bill_ids: list[uuid.UUID] = Form(...),
    vendor_overrides: str = Form("{}"),
    user: CurrentUser = Depends(require_role("admin", "auditor")),
    pool: ConnectionPool = Depends(get_pool),
):
    """What an upload would do with these confirmed invoices. Writes nothing."""
    parsed = {"vendors": _read("vendors", vendors)}
    if invoices is not None:
        parsed["invoices"] = _read("invoices", invoices)
    with pool.connection() as conn:
        bills, _, preview, warnings = _bill_rows(conn, user.org_id, bill_ids, parsed, vendor_overrides)
    return {"invoices": preview, "warnings": warnings, "currency": bills[0].get("currency"),
            "csv_count": len(parsed.get("invoices", [])),
            "vendors": [{"vendor_id": v["vendor_id"], "name": v["name"]}
                        for v in (dict(zip(TABLES["vendors"], row)) for row in parsed["vendors"]) if v["vendor_id"]]}


@router.post("/datasets", status_code=201)
def upload_dataset(
    name: str = Form(...),
    employees: UploadFile = File(...),
    vendors: UploadFile = File(...),
    purchase_orders: UploadFile = File(...),
    invoices: UploadFile | None = File(None),
    payments: UploadFile = File(...),
    journal_entries: UploadFile = File(...),
    audit_logs: UploadFile | None = File(None),
    bill_ids: list[uuid.UUID] = Form([]),
    vendor_overrides: str = Form("{}"),
    user: CurrentUser = Depends(require_role("admin", "auditor")),
    pool: ConnectionPool = Depends(get_pool),
):
    files = {"employees": employees, "vendors": vendors, "purchase_orders": purchase_orders,
             "invoices": invoices, "payments": payments, "journal_entries": journal_entries,
             "audit_logs": audit_logs}
    if invoices is None and not bill_ids:
        raise HTTPException(422, "Provide invoices.csv, confirmed invoices, or both")
    parsed = {t: _read(t, f) for t, f in files.items() if f is not None}
    warnings: list[dict] = []

    # One transaction: a bad file leaves nothing behind.
    try:
        with pool.connection() as conn, conn.transaction():
            preview = []
            if bill_ids:
                _, rows, preview, warnings = _bill_rows(conn, user.org_id, bill_ids, parsed, vendor_overrides)
                parsed["invoices"] = [*parsed.get("invoices", []), *rows]
            dataset_id = conn.execute(
                "insert into datasets (org_id, name, row_counts, created_by) values (%s, %s, %s, %s) returning id",
                (user.org_id, name, "{}", user.id)).fetchone()["id"]
            for table, rows in parsed.items():
                cols = ", ".join(["dataset_id", "org_id", *TABLES[table]])
                with conn.cursor().copy(f"copy {table} ({cols}) from stdin") as copy:
                    for row in rows:
                        copy.write_row([dataset_id, user.org_id, *row])
            for entry in (e for e in preview if not e["skipped"]):
                record_promotion(conn, user.org_id, entry["bill_id"], dataset_id, entry["vendor_id"],
                                 entry["po_id"], entry["invoice_id"])
            counts = {t: len(r) for t, r in parsed.items()}
            conn.execute("update datasets set row_counts = %s where id = %s", (Jsonb(counts), dataset_id))
    except (psycopg.DataError, psycopg.IntegrityError) as exc:  # a value or a repeated id COPY refuses
        where = f" ({exc.diag.context})" if exc.diag.context else ""
        raise HTTPException(422, f"The data could not be loaded: {exc.diag.message_primary or exc}{where}")
    return {"id": dataset_id, "name": name, "row_counts": counts, "warnings": warnings}
