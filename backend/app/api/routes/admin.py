from typing import Literal
from uuid import UUID

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from psycopg_pool import ConnectionPool

from app.core.db import get_pool
from app.core.security import CurrentUser, require_role
from app.services import risk_models
from app.services import users as user_service
from app.triage.train import ENGINES_ALL, readiness, train, usable_labels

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


# --- triage model ----------------------------------------------------------------------------------
# The model only orders the review queue and adds reason text. It is saved inactive and an admin
# activates it. Responses never carry the artifact.

RETRAIN_AFTER_LABELS = 50


def _utc(value) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def _labels_since(labels: list[dict], active: dict | None) -> int:
    """Usable single labels reviewed after the active model's train_until (all of them with no model)."""
    rows, _ = usable_labels(labels)
    if active is None or active.get("train_until") is None:
        return len(rows)
    since = _utc(active["train_until"])
    return sum(r["_when"] > since for r in rows)


@router.get("/risk-model")
def risk_model_status(user: CurrentUser = Depends(require_role("admin")),
                      pool: ConnectionPool = Depends(get_pool)):
    labels = risk_models.labelled_rows(pool, user.org_id)
    ready = readiness(labels)
    models = risk_models.list_models(pool, user.org_id)
    active = next((m for m in models if m["is_active"]), None)
    since = _labels_since(labels, active)
    return {"readiness": ready, "active": active, "models": models, "labels_since_active": since,
            "retrain_suggested": since >= RETRAIN_AFTER_LABELS and bool(ready["ready"])}


@router.post("/risk-model/train")
def risk_model_train(engine: str = "logreg", user: CurrentUser = Depends(require_role("admin")),
                     pool: ConnectionPool = Depends(get_pool)):
    if engine not in ENGINES_ALL:
        raise HTTPException(400, f"engine must be one of {', '.join(ENGINES_ALL)}")
    labels = risk_models.labelled_rows(pool, user.org_id)
    result = train(labels, engine=engine)
    if not result["trained"]:
        return {"trained": False, "message": result["reason"], "model": None, "readiness": result["readiness"]}
    model = risk_models.insert_model(pool, user.org_id, user.id, result)
    return {"trained": True, "message": "Model trained and saved. It is inactive until an admin activates it.",
            "model": model, "readiness": result["readiness"]}


@router.post("/risk-model/deactivate")
def risk_model_deactivate(user: CurrentUser = Depends(require_role("admin")),
                          pool: ConnectionPool = Depends(get_pool)):
    return {"deactivated": risk_models.deactivate(pool, user.org_id, user.id)}


@router.post("/risk-model/{model_id}/activate")
def risk_model_activate(model_id: UUID, user: CurrentUser = Depends(require_role("admin")),
                        pool: ConnectionPool = Depends(get_pool)):
    try:
        row = risk_models.activate(pool, user.org_id, model_id, user.id)
    except ValueError as exc:
        raise HTTPException(409, f"This model cannot be loaded: {exc}")
    if row is None:
        raise HTTPException(404, "Model not found")
    return row
