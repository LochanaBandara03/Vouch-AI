from fastapi import APIRouter, Depends
from psycopg_pool import ConnectionPool

from app.core.db import get_pool
from app.core.security import CurrentUser, get_current_user
from app.services.lifecycle import COUNTED_STATUSES

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}

# Findings are counted from the latest run per dataset, so re-running an audit replaces the
# earlier numbers instead of adding to them. Runs that have not reached review yet are left out.
LATEST_RUNS = """
    select distinct on (dataset_id) id, dataset_id from audit_runs
    where org_id = %s and status = any(%s)
    order by dataset_id, created_at desc
"""


@router.get("/audits")
def audits_summary(user: CurrentUser = Depends(get_current_user), pool: ConnectionPool = Depends(get_pool)):
    org = user.org_id
    counted = list(COUNTED_STATUSES)
    with pool.connection() as conn:
        runs = conn.execute(
            "select count(*) filter (where created_at >= date_trunc('month', now())) as this_month, "
            "count(*) filter (where created_at >= date_trunc('month', now()) - interval '1 month' "
            "and created_at < date_trunc('month', now())) as last_month "
            "from audit_runs where org_id = %s", (org,)).fetchone()
        rows = conn.execute(
            f"with latest as ({LATEST_RUNS}) "
            "select f.rule_id, f.severity, count(*) as count, "
            "coalesce(sum(coalesce((f.evidence->>'amount')::numeric, (f.evidence->>'invoice_amount')::numeric)), 0) "
            "as amount "
            "from findings f join latest l on l.id = f.run_id "
            "where f.org_id = %s and f.status not in ('rejected', 'suppressed') group by f.rule_id, f.severity",
            (org, counted, org)).fetchall()
        datasets = conn.execute(f"select count(*) as n from ({LATEST_RUNS}) latest", (org, counted)).fetchone()["n"]
        pending = conn.execute(
            "select count(*) as n from findings f join audit_runs r on r.id = f.run_id "
            "where f.org_id = %s and f.status = 'pending_review' and r.status = 'awaiting_review'",
            (org,)).fetchone()["n"]

    by_rule = sorted(
        ({"rule_id": r["rule_id"], "severity": r["severity"], "count": r["count"]} for r in rows),
        key=lambda r: (SEVERITY_ORDER.get(r["severity"], 3), -r["count"], r["rule_id"]))
    return {
        "runs_this_month": runs["this_month"],
        "runs_last_month": runs["last_month"],
        "open_findings": sum(r["count"] for r in by_rule),
        "datasets": datasets,
        "awaiting_review": pending,
        "value_flagged": float(sum(r["amount"] for r in rows)),
        "by_rule": by_rule,
    }


@router.get("/review-summary")
def review_summary(user: CurrentUser = Depends(get_current_user), pool: ConnectionPool = Depends(get_pool)):
    with pool.connection() as conn:
        f = conn.execute(
            "select count(*) filter (where f.status = 'pending_review' and r.status = 'awaiting_review') as pending, "
            "coalesce(extract(epoch from now() - min(r.created_at) filter "
            "(where f.status = 'pending_review' and r.status = 'awaiting_review')) / 86400, 0) "
            "as oldest_days, "
            "count(*) filter (where f.status = 'approved' and f.reviewed_at >= now() - interval '7 days') as confirmed, "
            "count(*) filter (where f.status = 'rejected' and f.reviewed_at >= now() - interval '7 days') as rejected "
            "from findings f join audit_runs r on r.id = f.run_id where f.org_id = %s",
            (user.org_id,)).fetchone()
        awaiting = conn.execute(
            "select count(*) as n from audit_runs where org_id = %s and status = 'awaiting_review'",
            (user.org_id,)).fetchone()["n"]
    return {
        "pending_high": f["pending"],
        "oldest_pending_days": int(f["oldest_days"]),
        "confirmed_week": f["confirmed"],
        "rejected_week": f["rejected"],
        "runs_awaiting": awaiting,
    }
