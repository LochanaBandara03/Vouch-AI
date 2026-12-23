from __future__ import annotations

import logging
from uuid import UUID

from langgraph.types import Command
from psycopg_pool import ConnectionPool

from app.core.security import CurrentUser
from app.services import notifications
from app.services.lifecycle import sources_for

log = logging.getLogger(__name__)


def _config(run_id) -> dict:
    return {"configurable": {"thread_id": str(run_id)}}


def start_run(pool: ConnectionPool, user: CurrentUser, dataset_id: UUID, scope: str | None) -> dict:
    with pool.connection() as conn:
        return conn.execute(
            "insert into audit_runs (org_id, dataset_id, scope, created_by) values (%s, %s, %s, %s) "
            "returning id, org_id, dataset_id, scope",
            (user.org_id, dataset_id, scope, user.id)).fetchone()


def run_graph(graph, pool: ConnectionPool, run_id, payload) -> None:
    """Runs in a background task. Both the first run and a resume go through here."""
    try:
        graph.invoke(payload, _config(run_id))
    except Exception as exc:
        log.exception("Run %s failed", run_id)
        mark_failed(pool, run_id, str(exc))
        return
    notifications.safe_after_graph(pool, run_id)  # paused for review, or finished


def mark_failed(pool: ConnectionPool, run_id, error: str) -> None:
    with pool.connection() as conn:
        conn.execute(
            "update audit_runs set status = 'failed', error = %s, updated_at = now() "
            "where id = %s and status = any(%s)",
            (error, run_id, sources_for("failed")))


def initial_state(run: dict) -> dict:
    return {"run_id": str(run["id"]), "dataset_id": str(run["dataset_id"]),
            "org_id": str(run["org_id"]), "scope": run["scope"]}


def claim_resume(pool: ConnectionPool, run_id, org_id) -> bool:
    """Atomic: only one caller wins, and only when no finding is still pending."""
    with pool.connection() as conn:
        row = conn.execute(
            "update audit_runs set status = 'resuming', updated_at = now() "
            "where id = %s and org_id = %s and status = 'awaiting_review' "
            "and not exists (select 1 from findings where run_id = %s and status = 'pending_review') "
            "returning id", (run_id, org_id, run_id)).fetchone()
    return row is not None


def resume_payload() -> Command:
    return Command(resume={"reviewed": True})
