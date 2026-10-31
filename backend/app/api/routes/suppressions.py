from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from psycopg_pool import ConnectionPool

from app.core.db import get_pool
from app.core.security import CurrentUser, require_role
from app.services import suppressions as svc

router = APIRouter(prefix="/suppressions", tags=["suppressions"])


@router.get("")
def list_suppressions(user: CurrentUser = Depends(require_role("admin", "reviewer")),
                      pool: ConnectionPool = Depends(get_pool)):
    """The organisation's suppressions, newest first, with how many findings each has suppressed."""
    return svc.list_suppressions(pool, user.org_id)


@router.delete("/{suppression_id}", status_code=204)
def delete_suppression(suppression_id: UUID, user: CurrentUser = Depends(require_role("admin")),
                       pool: ConnectionPool = Depends(get_pool)):
    """Remove a suppression. Findings already marked suppressed keep that status."""
    if not svc.delete_suppression(pool, user.org_id, suppression_id):
        raise HTTPException(404, "Suppression not found")
    return Response(status_code=204)
