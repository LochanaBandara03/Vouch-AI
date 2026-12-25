import logging
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel
from psycopg_pool import ConnectionPool

from app.core.db import get_pool
from app.core.security import CurrentUser, get_current_user, require_role
from app.services import risk_models, suppressions
from app.services import runs as svc
from app.triage.queue import MODEL_QUEUE_ORDER_SQL, QUEUE_ORDER_SQL

router = APIRouter(prefix="/findings", tags=["findings"])
log = logging.getLogger(__name__)


class Review(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str | None = None
    suppress_similar: bool = False  # honoured by /{id}/review only, and only for a rejection


class BulkReview(Review):
    finding_ids: list[UUID]  # exactly the findings the reviewer was shown


# A finding can be queued and decided only once its run has paused for review. Deciding it earlier would
# leave nothing pending when the graph pauses, and the run would never resume.
RUN_AWAITING = ("exists (select 1 from audit_runs r where r.id = findings.run_id "
                "and r.status = 'awaiting_review')")


@router.get("/review-queue")
def review_queue(user: CurrentUser = Depends(get_current_user), pool: ConnectionPool = Depends(get_pool)):
    order = MODEL_QUEUE_ORDER_SQL if risk_models.has_active_model(pool, user.org_id) else QUEUE_ORDER_SQL
    with pool.connection() as conn:
        return conn.execute(
            f"select {risk_models.FINDING_COLUMNS} from findings where org_id = %s and status = 'pending_review' "
            f"and {RUN_AWAITING} order by {order}", (user.org_id,)).fetchall()


CHALLENGE_SQL = (
    "select finding_id, rule_id, recommendation, reasoning, evidence, arguments, mode, model, guard, created_at "
    "from finding_challenges where finding_id = %s and org_id = %s")


@router.get("/{finding_id}/challenge")
def challenge(finding_id: UUID, user: CurrentUser = Depends(get_current_user),
              pool: ConnectionPool = Depends(get_pool)):
    """The advisory evidence pack, skeptic arguments and recommendation for one finding. Advice only: the
    finding's status is decided by the reviewer. 404 when the finding has none (not high risk, or the run
    predates the challenge stage)."""
    with pool.connection() as conn:
        row = conn.execute(CHALLENGE_SQL, (finding_id, user.org_id)).fetchone()
    if row is None:
        raise HTTPException(404, "No challenge for this finding")
    return {**row, "advisory": True}


@router.post("/{finding_id}/review")
def review(finding_id: UUID, body: Review, background: BackgroundTasks, request: Request,
           user: CurrentUser = Depends(require_role("admin", "reviewer")),
           pool: ConnectionPool = Depends(get_pool)):
    with pool.connection() as conn:
        row = conn.execute(
            "update findings set status = %s, reviewed_by = %s, reviewed_at = now(), review_note = %s, "
            "review_mode = 'single' where id = %s and org_id = %s and status = 'pending_review' "
            f"and {RUN_AWAITING} "
            "returning id, run_id, rule_id, evidence",
            (body.decision, user.id, body.note, finding_id, user.org_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Finding not found or not pending review")

    outcome = {"suppression_created": False}
    if body.suppress_similar:
        if body.decision != "rejected":
            outcome["suppression_reason"] = "Only a rejection can suppress similar findings."
        else:
            try:
                outcome = suppressions.create_from_rejection(pool, user.org_id, user.id, row, body.note)
            except Exception:  # noqa: BLE001 - the review is already saved; do not fail it
                log.exception("Could not save suppression for finding %s", finding_id)
                outcome = {"suppression_created": False, "suppression_reason": "The suppression could not be saved."}

    # Reviewing the last pending finding resumes the run.
    resumed = svc.resume_if_ready(pool, request.app.state.graph, background, row["run_id"], user.org_id, user.id)
    return {"id": finding_id, "status": body.decision, "run_resumed": resumed, **outcome}


@router.post("/review-all")
def review_all(body: BulkReview, background: BackgroundTasks, request: Request,
               user: CurrentUser = Depends(require_role("admin", "reviewer")),
               pool: ConnectionPool = Depends(get_pool)):
    with pool.connection() as conn:
        rows = conn.execute(
            "update findings set status = %s, reviewed_by = %s, reviewed_at = now(), review_note = %s, "
            "review_mode = 'bulk' where org_id = %s and status = 'pending_review' and id = any(%s) "
            f"and {RUN_AWAITING} returning run_id",
            (body.decision, user.id, body.note, user.org_id, body.finding_ids)).fetchall()

    run_ids = {row["run_id"] for row in rows}
    resumed = 0
    for run_id in run_ids:
        if svc.resume_if_ready(pool, request.app.state.graph, background, run_id, user.org_id, user.id):
            resumed += 1
    return {"reviewed": len(rows), "runs_resumed": resumed}
