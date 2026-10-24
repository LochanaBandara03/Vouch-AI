from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from psycopg_pool import ConnectionPool

from app.core.db import get_pool
from app.core.security import CurrentUser, require_role

router = APIRouter(prefix="/admin", tags=["admin"])


class RoleChange(BaseModel):
    role: Literal["admin", "auditor", "reviewer"]


@router.get("/users")
def users(user: CurrentUser = Depends(require_role("admin")), pool: ConnectionPool = Depends(get_pool)):
    with pool.connection() as conn:
        return conn.execute(
            "select id, email, role, created_at from profiles where org_id = %s order by created_at",
            (user.org_id,)).fetchall()


@router.patch("/users/{user_id}")
def change_role(user_id: UUID, body: RoleChange, user: CurrentUser = Depends(require_role("admin")),
                pool: ConnectionPool = Depends(get_pool)):
    if user_id == user.id and body.role != "admin":
        raise HTTPException(400, "Admins cannot remove their own admin role")
    with pool.connection() as conn:
        row = conn.execute(
            "update profiles set role = %s where id = %s and org_id = %s returning id, email, role",
            (body.role, user_id, user.org_id)).fetchone()
    if row is None:
        raise HTTPException(404, "User not found")
    return row
