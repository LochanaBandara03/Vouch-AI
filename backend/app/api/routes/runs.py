from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel
from psycopg_pool import ConnectionPool

from app.core.db import get_pool
from app.core.security import CurrentUser, get_current_user, require_role
from app.services import notifications, risk_models
from app.services import runs as svc
from app.services.lifecycle import with_flags

router = APIRouter(tags=["runs"])

SEVERITY_ORDER = "case severity when 'high' then 0 when 'medium' then 1 else 2 end"


class StartRun(BaseModel):
    dataset_id: UUID
    scope: str | None = None


@router.post("/runs", status_code=202)
def start(body: StartRun, background: BackgroundTasks, request: Request,
          user: CurrentUser = Depends(require_role("admin", "auditor")),
          pool: ConnectionPool = Depends(get_pool)):
    with pool.connection() as conn:
        owned = conn.execute("select 1 from datasets where id = %s and org_id = %s",
                             (body.dataset_id, user.org_id)).fetchone()
    if not owned:
        raise HTTPException(404, "Dataset not found")
    run = svc.start_run(pool, user, body.dataset_id, body.scope)
    background.add_task(svc.run_graph, request.app.state.graph, pool, run["id"], svc.initial_state(run))
    return {"id": run["id"], "status": "queued"}


@router.get("/runs")
def list_runs(user: CurrentUser = Depends(get_current_user), pool: ConnectionPool = Depends(get_pool)):
    with pool.connection() as conn:
        rows = conn.execute(
            "select r.id, r.dataset_id, d.name as dataset_name, r.status, r.current_step, r.scope, r.summary, "
            "r.created_at, (select count(*) from findings f where f.run_id = r.id and f.status not in ('rejected', 'suppressed')) "
            "as findings_count "
            "from audit_runs r left join datasets d on d.id = r.dataset_id "
            "where r.org_id = %s order by r.created_at desc limit 100", (user.org_id,)).fetchall()
    return [with_flags(r) for r in rows]


@router.get("/runs/{run_id}")
def get_run(run_id: UUID, user: CurrentUser = Depends(get_current_user),
            pool: ConnectionPool = Depends(get_pool)):
    with pool.connection() as conn:
        run = conn.execute("select * from audit_runs where id = %s and org_id = %s",
                           (run_id, user.org_id)).fetchone()
        if not run:
            raise HTTPException(404, "Run not found")
        run["steps"] = conn.execute(
            "select id, agent, action, detail, created_at from agent_steps where run_id = %s order by id",
            (run_id,)).fetchall()
    return with_flags(run)


@router.get("/runs/{run_id}/findings")
def run_findings(run_id: UUID, status: str | None = None,
                 user: CurrentUser = Depends(get_current_user), pool: ConnectionPool = Depends(get_pool)):
    with pool.connection() as conn:
        return conn.execute(
            f"select {risk_models.FINDING_COLUMNS} from findings where run_id = %s and org_id = %s and (%s::text is null or status = %s) "
            f"order by {SEVERITY_ORDER}, record_id", (run_id, user.org_id, status, status)).fetchall()


@router.post("/runs/{run_id}/resume", status_code=202)
def resume(run_id: UUID, background: BackgroundTasks, request: Request,
           user: CurrentUser = Depends(require_role("admin", "reviewer")),
           pool: ConnectionPool = Depends(get_pool)):
    if not svc.claim_resume(pool, run_id, user.org_id):
        raise HTTPException(409, "Run is not awaiting review, or findings are still pending")
    background.add_task(svc.run_graph, request.app.state.graph, pool, run_id, svc.resume_payload())
    notifications.safe_review_done(pool, run_id, user.id)
    return {"id": run_id, "status": "resuming"}
