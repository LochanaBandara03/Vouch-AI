from fastapi import APIRouter, Depends, Query
from psycopg_pool import ConnectionPool

from app.core.db import get_pool
from app.core.security import CurrentUser, get_current_user
from app.rules.financial import RULES

router = APIRouter(prefix="/rules", tags=["rules"])

# One query over the organisation's findings from runs started in the window. Decisions made through
# review-all (review_mode 'bulk') say nothing about a rule, so they are counted apart as excluded_bulk.
# review_mode null (reviewed before migration 006) is kept as a single decision.
HEALTH_SQL = (
    "select f.rule_id, count(*) as flagged, "
    "count(*) filter (where f.status = 'approved' and f.review_mode is distinct from 'bulk') as confirmed, "
    "count(*) filter (where f.status = 'rejected' and f.review_mode is distinct from 'bulk') as rejected, "
    "count(*) filter (where f.status = 'pending_review' and r.status = 'awaiting_review') as pending, "
    "count(*) filter (where f.status = 'suppressed') as suppressed, "
    "count(*) filter (where f.status in ('approved', 'rejected') and f.review_mode = 'bulk') as excluded_bulk "
    "from findings f join audit_runs r on r.id = f.run_id "
    "where f.org_id = %s and r.org_id = %s and r.created_at >= now() - make_interval(days => %s) "
    "group by f.rule_id")


def health_rows(rows: list[dict]) -> list[dict]:
    """Merge the query rows with the rule catalogue so rules with no findings show zeros. precision is
    confirmed / (confirmed + rejected), null when there are no single decisions."""
    by_rule = {r["rule_id"]: r for r in rows}
    out = []
    for rule_id in sorted(set(RULES) | set(by_rule)):
        r = by_rule.get(rule_id, {})
        counts = {k: int(r.get(k) or 0) for k in
                  ("flagged", "confirmed", "rejected", "pending", "suppressed", "excluded_bulk")}
        decided = counts["confirmed"] + counts["rejected"]
        rule = RULES.get(rule_id)
        out.append({"rule_id": rule_id, "description": rule.description if rule else None,
                    "severity": rule.severity if rule else None, **counts,
                    "precision": counts["confirmed"] / decided if decided else None})
    out.sort(key=lambda x: (-x["rejected"], -x["flagged"], x["rule_id"]))
    return out


@router.get("/health")
def rule_health(days: int = Query(30, ge=1, le=365), user: CurrentUser = Depends(get_current_user),
                pool: ConnectionPool = Depends(get_pool)):
    with pool.connection() as conn:
        rows = conn.execute(HEALTH_SQL, (user.org_id, user.org_id, days)).fetchall()
    rules = health_rows(rows)
    return {"days": days, "excluded_bulk": sum(r["excluded_bulk"] for r in rules),
            "note": "confirmed and rejected exclude bulk decisions (excluded_bulk). precision is "
                    "confirmed / (confirmed + rejected), null with no decisions. Window is by run start date.",
            "rules": rules}
