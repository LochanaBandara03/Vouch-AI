import csv
import io

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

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
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    present = reader.fieldnames or []
    missing = [c for c in columns if c not in present and c not in OPTIONAL_COLUMNS.get(table, ())]
    if missing:
        raise HTTPException(422, f"{table}.csv is missing columns: {', '.join(missing)}")
    return [[(row.get(c) or None) for c in columns] for row in reader]


@router.post("/datasets", status_code=201)
async def upload_dataset(
    name: str = Form(...),
    employees: UploadFile = File(...),
    vendors: UploadFile = File(...),
    purchase_orders: UploadFile = File(...),
    invoices: UploadFile = File(...),
    payments: UploadFile = File(...),
    journal_entries: UploadFile = File(...),
    audit_logs: UploadFile | None = File(None),
    user: CurrentUser = Depends(require_role("admin", "auditor")),
    pool: ConnectionPool = Depends(get_pool),
):
    files = {"employees": employees, "vendors": vendors, "purchase_orders": purchase_orders,
             "invoices": invoices, "payments": payments, "journal_entries": journal_entries,
             "audit_logs": audit_logs}
    parsed = {t: _parse(t, await f.read()) for t, f in files.items() if f is not None}

    # One transaction: a bad file leaves nothing behind.
    with pool.connection() as conn, conn.transaction():
        dataset_id = conn.execute(
            "insert into datasets (org_id, name, row_counts, created_by) values (%s, %s, %s, %s) returning id",
            (user.org_id, name, "{}", user.id)).fetchone()["id"]
        for table, rows in parsed.items():
            cols = ", ".join(["dataset_id", "org_id", *TABLES[table]])
            with conn.cursor().copy(f"copy {table} ({cols}) from stdin") as copy:
                for row in rows:
                    copy.write_row([dataset_id, user.org_id, *row])
        counts = {t: len(r) for t, r in parsed.items()}
        conn.execute("update datasets set row_counts = %s where id = %s", (Jsonb(counts), dataset_id))
    return {"id": dataset_id, "name": name, "row_counts": counts}
