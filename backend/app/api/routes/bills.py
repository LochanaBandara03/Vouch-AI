"""API routes for bulk invoice/bill PDF upload, OCR extraction, review, and dataset promotion."""
from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from psycopg_pool import ConnectionPool

from app.agents.llm import get_llm
from app.bills.lifecycle import IllegalBillTransition, check_transition
from app.bills.ocr import MIME_EXT, render_page_png, sha256_hex, sniff_mime
from app.bills.service import (
    HEADER_FIELDS,
    confirm_clean_bills,
    duplicate_keys,
    export_bills_csv,
    extract_document,
    is_duplicate,
    mark_confirmed,
    promote_bills_to_dataset,
    update_bill_fields,
)
from app.bills.validate import is_clean
from app.bills.storage import LocalFileStore
from app.core.config import get_settings
from app.core.db import get_pool
from app.core.security import CurrentUser, get_current_user, require_role

router = APIRouter(prefix="/bills", tags=["bills"])


def _get_file_store() -> LocalFileStore:
    return LocalFileStore(get_settings().bills_dir)


def _get_bill_llm():
    s = get_settings()
    if not s.bill_llm:
        return None
    return get_llm(s.llm_model, s.groq_api_key)


class PatchBillBody(BaseModel):
    fields: dict[str, Any] = {}
    lines: list[dict[str, Any]] | None = None


class ConfirmBillBody(BaseModel):
    override_note: str | None = None


class ConfirmCleanBody(BaseModel):
    document_ids: list[uuid.UUID] = Field(min_length=1, max_length=1000)


class PromoteBillsBody(BaseModel):
    bill_ids: list[str]
    dataset_id: str | None = None
    dataset_name: str | None = None


class ExportBillsBody(BaseModel):
    bill_ids: list[uuid.UUID] = Field(min_length=1, max_length=1000)
    kind: Literal["audit", "full"]
    dataset_id: uuid.UUID | None = None


@router.post("", status_code=202)
def upload_bills(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    user: CurrentUser = Depends(require_role("admin", "auditor")),
    pool: ConnectionPool = Depends(get_pool),
):
    if not files or len(files) > 20:
        raise HTTPException(422, "Upload between 1 and 20 files at a time")

    settings = get_settings()
    max_bytes = settings.bill_max_mb * 1024 * 1024
    store = _get_file_store()
    llm = _get_bill_llm()
    results = []

    for f in files:
        raw = f.file.read()
        if not raw:
            raise HTTPException(422, f"{f.filename or 'file'} is empty")
        if len(raw) > max_bytes:
            raise HTTPException(422, f"{f.filename or 'file'} exceeds {settings.bill_max_mb} MB limit")

        mime = sniff_mime(raw)
        if not mime:
            raise HTTPException(422, f"{f.filename or 'file'} is not a supported PDF, PNG, or JPEG")

        digest = sha256_hex(raw)
        with pool.connection() as conn:
            existing = conn.execute(
                "select id, file_name, status from bill_documents where org_id = %s and sha256 = %s",
                (user.org_id, digest),
            ).fetchone()
            if existing:
                results.append({
                    "id": str(existing["id"]),
                    "file_name": existing["file_name"],
                    "status": existing["status"],
                    "duplicate": True,
                })
                continue

            doc_id = str(uuid.uuid4())
            rel_path = store.save(user.org_id, doc_id, MIME_EXT[mime], raw)
            inserted = conn.execute(
                """insert into bill_documents
                   (id, org_id, file_path, file_name, mime_type, size_bytes, sha256, status, created_by)
                   values (%s, %s, %s, %s, %s, %s, %s, 'uploaded', %s)
                   on conflict (org_id, sha256) do nothing returning id""",
                (doc_id, user.org_id, rel_path, f.filename or f"bill.{MIME_EXT[mime]}", mime, len(raw), digest, user.id),
            ).fetchone()
            if inserted is None:  # the same file arrived in another request since the check above
                store.delete(rel_path)
                existing = conn.execute(
                    "select id, file_name, status from bill_documents where org_id = %s and sha256 = %s",
                    (user.org_id, digest),
                ).fetchone()
                results.append({"id": str(existing["id"]), "file_name": existing["file_name"],
                                "status": existing["status"], "duplicate": True})
                continue

        background_tasks.add_task(
            extract_document,
            pool,
            store,
            user.org_id,
            doc_id,
            max_pages=settings.bill_max_pages,
            llm=llm,
        )
        results.append({
            "id": doc_id,
            "file_name": f.filename or f"bill.{MIME_EXT[mime]}",
            "status": "uploaded",
            "duplicate": False,
        })

    return {"documents": results}


@router.get("")
def list_bills(
    status: str | None = Query(None),
    user: CurrentUser = Depends(get_current_user),
    pool: ConnectionPool = Depends(get_pool),
):
    sql = """
        select d.id as document_id, d.file_name, d.mime_type, d.page_count, d.status, d.error, d.created_at,
               b.id as bill_id, b.vendor_name, b.invoice_number, b.invoice_date, b.currency,
               b.subtotal, b.tax_amount, b.total, b.po_reference, b.field_meta, b.checks,
               b.matched_dataset_id, b.promoted_invoice_id
        from bill_documents d
        left join bills b on b.document_id = d.id and b.org_id = d.org_id
        where d.org_id = %s
    """
    params: list[Any] = [user.org_id]
    if status:
        sql += " and d.status = %s"
        params.append(status)
    sql += " order by d.created_at desc"

    with pool.connection() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
        keys = duplicate_keys(conn, user.org_id)

    out = []
    for r in rows:
        meta = r.get("field_meta") or {}
        confs = [float(v.get("confidence", 0.0)) for v in meta.values() if isinstance(v, dict) and v.get("value") is not None]
        checks = r.get("checks") or []
        out.append({
            "document_id": str(r["document_id"]),
            "bill_id": str(r["bill_id"]) if r.get("bill_id") else None,
            "file_name": r["file_name"],
            "mime_type": r["mime_type"],
            "page_count": r["page_count"],
            "status": r["status"],
            "error": r["error"],
            "created_at": r["created_at"],
            "vendor_name": r.get("vendor_name"),
            "invoice_number": r.get("invoice_number"),
            "invoice_date": r.get("invoice_date"),
            "currency": r.get("currency"),
            "subtotal": float(r["subtotal"]) if r.get("subtotal") is not None else None,
            "tax_amount": float(r["tax_amount"]) if r.get("tax_amount") is not None else None,
            "total": float(r["total"]) if r.get("total") is not None else None,
            "po_reference": r.get("po_reference"),
            "min_confidence": round(min(confs), 3) if confs else None,
            "blocking_checks": sum(1 for c in checks if c.get("severity") == "block"),
            "warning_checks": sum(1 for c in checks if c.get("severity") == "warn"),
            "clean": r["status"] == "needs_review" and r.get("bill_id") is not None
            and not is_duplicate(r, keys) and is_clean(r, meta, checks),
            "matched_dataset_id": str(r["matched_dataset_id"]) if r.get("matched_dataset_id") else None,
            "promoted_invoice_id": r.get("promoted_invoice_id"),
        })
    return out


@router.get("/{document_id}")
def get_bill(
    document_id: str,
    user: CurrentUser = Depends(get_current_user),
    pool: ConnectionPool = Depends(get_pool),
):
    with pool.connection() as conn:
        doc = conn.execute(
            "select id, file_name, mime_type, size_bytes, page_count, status, error, created_at from bill_documents where id = %s and org_id = %s",
            (document_id, user.org_id),
        ).fetchone()
        if not doc:
            raise HTTPException(404, "Bill document not found")

        bill = conn.execute(
            "select * from bills where document_id = %s and org_id = %s",
            (document_id, user.org_id),
        ).fetchone()
        lines = []
        edits = []
        if bill:
            lines = conn.execute(
                "select id, line_no, description, quantity, unit_price, amount, tax_rate from bill_lines where bill_id = %s and org_id = %s order by line_no",
                (bill["id"], user.org_id),
            ).fetchall()
            edits = conn.execute(
                "select id, field, old_value, new_value, edited_by, edited_at from bill_edits where bill_id = %s and org_id = %s order by edited_at desc",
                (bill["id"], user.org_id),
            ).fetchall()
        ext = conn.execute(
            "select id, extractor_version, method, llm_model, ms, created_at from bill_extractions where document_id = %s and org_id = %s order by created_at desc limit 1",
            (document_id, user.org_id),
        ).fetchone()

    return {"document": doc, "bill": bill, "lines": lines, "edits": edits, "extraction": ext}


@router.get("/{document_id}/file")
def get_bill_file(
    document_id: str,
    user: CurrentUser = Depends(get_current_user),
    pool: ConnectionPool = Depends(get_pool),
):
    with pool.connection() as conn:
        doc = conn.execute(
            "select file_path, mime_type, file_name from bill_documents where id = %s and org_id = %s",
            (document_id, user.org_id),
        ).fetchone()
    if not doc:
        raise HTTPException(404, "Bill document not found")
    try:
        data = _get_file_store().read(doc["file_path"])
    except FileNotFoundError:
        raise HTTPException(404, "Stored file missing")
    return Response(content=data, media_type=doc["mime_type"], headers={"Content-Disposition": f'inline; filename="{doc["file_name"]}"'})


@router.get("/{document_id}/pages/{page_num}")
def get_bill_page(
    document_id: str,
    page_num: int,
    user: CurrentUser = Depends(get_current_user),
    pool: ConnectionPool = Depends(get_pool),
):
    with pool.connection() as conn:
        doc = conn.execute(
            "select file_path, mime_type from bill_documents where id = %s and org_id = %s",
            (document_id, user.org_id),
        ).fetchone()
    if not doc:
        raise HTTPException(404, "Bill document not found")
    try:
        raw = _get_file_store().read(doc["file_path"])
        png = render_page_png(raw, doc["mime_type"], page_num)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(404, str(exc))
    return Response(content=png, media_type="image/png")


@router.patch("/{document_id}")
def patch_bill(
    document_id: str,
    body: PatchBillBody,
    user: CurrentUser = Depends(require_role("admin", "auditor")),
    pool: ConnectionPool = Depends(get_pool),
):
    with pool.connection() as conn:
        bill = conn.execute(
            "select id from bills where document_id = %s and org_id = %s",
            (document_id, user.org_id),
        ).fetchone()
    if not bill:
        raise HTTPException(404, "Bill not found")

    bad_keys = [k for k in body.fields if k not in HEADER_FIELDS]
    if bad_keys:
        raise HTTPException(422, f"Unknown bill fields: {', '.join(bad_keys)}")

    try:
        updated = update_bill_fields(pool, user.org_id, str(bill["id"]), user.id, body.fields, body.lines)
    except IllegalBillTransition as exc:
        raise HTTPException(409, str(exc))
    return {"bill": updated}


@router.post("/confirm-clean")
def confirm_clean(
    body: ConfirmCleanBody,
    user: CurrentUser = Depends(require_role("admin", "auditor")),
    pool: ConnectionPool = Depends(get_pool),
):
    """Confirm the listed invoices that have no warnings and no doubtful fields; leave the rest for review."""
    ids = [str(i) for i in body.document_ids]
    return {"confirmed": confirm_clean_bills(pool, user.org_id, user.id, ids)}


@router.post("/{document_id}/confirm")
def confirm_bill(
    document_id: str,
    body: ConfirmBillBody = ConfirmBillBody(),
    user: CurrentUser = Depends(require_role("admin", "auditor")),
    pool: ConnectionPool = Depends(get_pool),
):
    with pool.connection() as conn, conn.transaction():
        doc = conn.execute(
            # Locked, so an edit in flight finishes before the checks below are read.
            "select status from bill_documents where id = %s and org_id = %s for update",
            (document_id, user.org_id),
        ).fetchone()
        if not doc:
            raise HTTPException(404, "Bill document not found")
        try:
            check_transition(doc["status"], "confirmed")
        except IllegalBillTransition as exc:
            raise HTTPException(409, str(exc))

        bill = conn.execute(
            "select id, checks from bills where document_id = %s and org_id = %s",
            (document_id, user.org_id),
        ).fetchone()
        if not bill:
            raise HTTPException(409, "Bill has not been extracted yet")

        blocking = [c for c in (bill.get("checks") or []) if c.get("severity") == "block"]
        if blocking and not (body.override_note and body.override_note.strip()):
            raise HTTPException(422, f"Blocking checks present ({blocking[0]['message']}). Provide override_note to confirm.")

        if body.override_note and body.override_note.strip():
            conn.execute(
                """insert into bill_edits (bill_id, org_id, field, old_value, new_value, edited_by)
                   values (%s, %s, 'override_note', 'null'::jsonb, to_jsonb(%s::text), %s)""",
                (bill["id"], user.org_id, body.override_note.strip(), user.id),
            )

        mark_confirmed(conn, user.org_id, user.id, document_id)
    return {"document_id": document_id, "status": "confirmed"}


@router.post("/{document_id}/reject")
def reject_bill(
    document_id: str,
    user: CurrentUser = Depends(require_role("admin", "auditor")),
    pool: ConnectionPool = Depends(get_pool),
):
    with pool.connection() as conn, conn.transaction():
        doc = conn.execute(
            "select status from bill_documents where id = %s and org_id = %s",
            (document_id, user.org_id),
        ).fetchone()
        if not doc:
            raise HTTPException(404, "Bill document not found")
        try:
            check_transition(doc["status"], "rejected")
        except IllegalBillTransition as exc:
            raise HTTPException(409, str(exc))
        conn.execute(
            "update bill_documents set status = 'rejected', updated_at = now() where id = %s and org_id = %s",
            (document_id, user.org_id),
        )
    return {"document_id": document_id, "status": "rejected"}


@router.post("/{document_id}/reextract", status_code=202)
def reextract_bill(
    document_id: str,
    background_tasks: BackgroundTasks,
    user: CurrentUser = Depends(require_role("admin", "auditor")),
    pool: ConnectionPool = Depends(get_pool),
):
    with pool.connection() as conn:
        doc = conn.execute(
            "select status from bill_documents where id = %s and org_id = %s",
            (document_id, user.org_id),
        ).fetchone()
        if not doc:
            raise HTTPException(404, "Bill document not found")
        try:
            check_transition(doc["status"], "extracting")
        except IllegalBillTransition as exc:
            raise HTTPException(409, str(exc))

    settings = get_settings()
    background_tasks.add_task(
        extract_document,
        pool,
        _get_file_store(),
        user.org_id,
        document_id,
        max_pages=settings.bill_max_pages,
        llm=_get_bill_llm(),
    )
    return {"document_id": document_id, "status": "extracting"}


@router.delete("/{document_id}")
def delete_bill(
    document_id: str,
    user: CurrentUser = Depends(require_role("admin")),
    pool: ConnectionPool = Depends(get_pool),
):
    with pool.connection() as conn, conn.transaction():
        doc = conn.execute(
            "delete from bill_documents where id = %s and org_id = %s returning file_path",
            (document_id, user.org_id),
        ).fetchone()
        if not doc:
            raise HTTPException(404, "Bill document not found")
    _get_file_store().delete(doc["file_path"])
    return {"deleted": document_id}


@router.post("/export")
def export_bills(
    body: ExportBillsBody,
    user: CurrentUser = Depends(require_role("admin", "auditor")),
    pool: ConnectionPool = Depends(get_pool),
):
    """Download confirmed invoices as CSV. A dataset, if given, supplies the vendor IDs."""
    try:
        text = export_bills_csv(
            pool,
            user.org_id,
            [str(i) for i in body.bill_ids],
            body.kind,
            dataset_id=str(body.dataset_id) if body.dataset_id else None,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    name = "invoices.csv" if body.kind == "audit" else "invoices_full.csv"
    return Response(content=text.encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/promote")
def promote_bills(
    body: PromoteBillsBody,
    user: CurrentUser = Depends(require_role("admin", "auditor")),
    pool: ConnectionPool = Depends(get_pool),
):
    try:
        return promote_bills_to_dataset(
            pool,
            user.org_id,
            user.id,
            body.bill_ids,
            dataset_id=body.dataset_id,
            dataset_name=body.dataset_name,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc))
