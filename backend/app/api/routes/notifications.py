from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from psycopg_pool import ConnectionPool

from app.core.db import get_pool
from app.core.security import CurrentUser, get_current_user, require_role
from app.services import notifications as svc

router = APIRouter(tags=["notifications"])


@router.get("/notifications")
def list_notifications(user: CurrentUser = Depends(get_current_user), pool: ConnectionPool = Depends(get_pool)):
    """The caller's own notifications, newest first, with the unread count."""
    return svc.list_for_user(pool, user.id)


@router.post("/notifications/read-all")
def read_all(user: CurrentUser = Depends(get_current_user), pool: ConnectionPool = Depends(get_pool)):
    return {"marked": svc.mark_all_read(pool, user.id)}


@router.post("/notifications/{notification_id}/read")
def read_one(notification_id: UUID, user: CurrentUser = Depends(get_current_user),
             pool: ConnectionPool = Depends(get_pool)):
    if not svc.mark_read(pool, user.id, notification_id):
        raise HTTPException(404, "Notification not found or already read")
    return {"id": notification_id, "read": True}


@router.post("/runs/{run_id}/nudge")
def nudge_reviewers(run_id: UUID, user: CurrentUser = Depends(require_role("admin", "auditor")),
                    pool: ConnectionPool = Depends(get_pool)):
    """Remind the org's reviewers that this run is waiting for them."""
    with pool.connection() as conn:
        run = conn.execute("select status from audit_runs where id = %s and org_id = %s",
                           (run_id, user.org_id)).fetchone()
    if run is None:
        raise HTTPException(404, "Run not found")
    if run["status"] != "awaiting_review":
        raise HTTPException(409, "This run is not waiting for review")
    notified = svc.nudge_reviewers(pool, run_id, user.id)
    if notified is None:
        raise HTTPException(
            429, f"Reviewers were already notified in the last {svc.NUDGE_COOLDOWN_MINUTES} minutes. Try again later.")
    return {"notified": notified}
