from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel
from psycopg_pool import ConnectionPool

from app.core.db import get_pool
from app.core.security import CurrentUser, get_current_user, require_role
from app.services import runs as svc

router = APIRouter(prefix="/findings", tags=["findings"])


class Review(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str | None = None


@router.get("/review-queue")
def review_queue(user: CurrentUser = Depends(get_current_user), pool: ConnectionPool = Depends(get_pool)):
    with pool.connection() as conn:
        return conn.execute(
            "select * from findings where org_id = %s and status = 'pending_review' order by run_id, record_id",
            (user.org_id,)).fetchall()


@router.post("/{finding_id}/review")
def review(finding_id: UUID, body: Review, background: BackgroundTasks, request: Request,
           user: CurrentUser = Depends(require_role("admin", "reviewer")),
           pool: ConnectionPool = Depends(get_pool)):
    with pool.connection() as conn:
        row = conn.execute(
            "update findings set status = %s, reviewed_by = %s, reviewed_at = now(), review_note = %s "
            "where id = %s and org_id = %s and status = 'pending_review' returning run_id",
            (body.decision, user.id, body.note, finding_id, user.org_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Finding not found or not pending review")

    # Reviewing the last pending finding resumes the run.
    resumed = svc.claim_resume(pool, row["run_id"], user.org_id)
    if resumed:
        background.add_task(svc.run_graph, request.app.state.graph, pool, row["run_id"], svc.resume_payload())
    return {"id": finding_id, "status": body.decision, "run_resumed": resumed}


@router.post("/review-all")
def review_all(body: Review, background: BackgroundTasks, request: Request,
               user: CurrentUser = Depends(require_role("admin", "reviewer")),
               pool: ConnectionPool = Depends(get_pool)):
    with pool.connection() as conn:
        rows = conn.execute(
            "update findings set status = %s, reviewed_by = %s, reviewed_at = now(), review_note = %s "
            "where org_id = %s and status = 'pending_review' returning run_id",
            (body.decision, user.id, body.note, user.org_id)).fetchall()

    run_ids = {row["run_id"] for row in rows}
    resumed = 0
    for run_id in run_ids:
        if svc.claim_resume(pool, run_id, user.org_id):
            resumed += 1
            background.add_task(svc.run_graph, request.app.state.graph, pool, run_id, svc.resume_payload())
    return {"reviewed": len(rows), "runs_resumed": resumed}
