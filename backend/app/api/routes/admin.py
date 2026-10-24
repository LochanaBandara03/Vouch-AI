from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from psycopg_pool import ConnectionPool

from app.core.db import get_pool
from app.core.security import CurrentUser, require_role
from app.services import users as user_service

router = APIRouter(prefix="/admin", tags=["admin"])


class RoleChange(BaseModel):
    role: Literal["admin", "auditor", "reviewer"]


@router.get("/users")
def users(user: CurrentUser = Depends(require_role("admin")), pool: ConnectionPool = Depends(get_pool)):
    return user_service.list_users(pool, user.org_id)


@router.patch("/users/{user_id}")
def change_role(user_id: UUID, body: RoleChange, user: CurrentUser = Depends(require_role("admin")),
                pool: ConnectionPool = Depends(get_pool)):
    if user_id == user.id and body.role != "admin":
        raise HTTPException(400, "Admins cannot remove their own admin role")
    row = user_service.set_role(pool, user.org_id, user_id, body.role)
    if row is None:
        raise HTTPException(404, "User not found")
    return row


@router.post("/users/{user_id}/approve")
def approve(user_id: UUID, user: CurrentUser = Depends(require_role("admin")),
            pool: ConnectionPool = Depends(get_pool)):
    row = user_service.approve_user(pool, user.org_id, user_id)
    if row is None:
        raise HTTPException(404, "User not found")
    return row
