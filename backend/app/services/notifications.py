"""In-app notifications between auditors and reviewers.

The database is the source of truth: every notification is a row in `notifications`, scoped by org and
addressed to one user. The browser reads its own rows (RLS) and gets new ones through Realtime; only this
module writes them. A notification must never break an audit or a review, so the `safe_*` helpers log and
swallow errors.

Who is told, and when:
  review_requested  every active reviewer and admin in the org, when a run reaches `awaiting_review`
  review_nudged     the same people, when an auditor presses "Nudge reviewers" (rate limited)
  review_done       the auditor who started the run, when the last pending finding is decided
  run_completed     the auditor who started the run, when the report is written
The person who caused the event is never notified about their own action.
"""
from __future__ import annotations

import logging

from psycopg_pool import ConnectionPool

log = logging.getLogger(__name__)

KINDS = ("review_requested", "review_nudged", "review_done", "run_completed")
NUDGE_COOLDOWN_MINUTES = 5

_RUN_SQL = (
    "select r.id, r.org_id, r.status, r.created_by, d.name as dataset_name "
    "from audit_runs r left join datasets d on d.id = r.dataset_id where r.id = %s")

_NOTIFY_REVIEWERS_SQL = (
    "insert into notifications (org_id, user_id, kind, run_id, title, body, link) "
    "select %s, p.id, %s, %s, %s, %s, %s from profiles p "
    "where p.org_id = %s and p.status = 'active' and p.role in ('reviewer', 'admin') "
    "and p.id is distinct from %s returning id")

_NOTIFY_ONE_SQL = (
    "insert into notifications (org_id, user_id, kind, run_id, title, body, link) "
    "values (%s, %s, %s, %s, %s, %s, %s) returning id")


def _run(pool: ConnectionPool, run_id) -> dict | None:
    with pool.connection() as conn:
        return conn.execute(_RUN_SQL, (run_id,)).fetchone()


def _counts(pool: ConnectionPool, run_id) -> dict:
    with pool.connection() as conn:
        rows = conn.execute(
            "select status, count(*) as n from findings where run_id = %s group by status", (run_id,)).fetchall()
    return {row["status"]: row["n"] for row in rows}


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _insert_reviewers(conn, run: dict, kind: str, pending: int, actor_id) -> int:
    name = run["dataset_name"] or "a dataset"
    title = "Reminder: findings are waiting for review" if kind == "review_nudged" else "Findings need your review"
    body = f"{_plural(pending, 'high-risk finding')} from the audit of {name} {'is' if pending == 1 else 'are'} waiting."
    rows = conn.execute(_NOTIFY_REVIEWERS_SQL, (
        run["org_id"], kind, run["id"], title, body, "/review", run["org_id"], actor_id)).fetchall()
    return len(rows)


def notify_reviewers(pool: ConnectionPool, run_id, kind: str = "review_requested", actor_id=None) -> int:
    """Tell every active reviewer and admin in the run's org that findings wait for them. Returns how many."""
    run = _run(pool, run_id)
    if run is None:
        return 0
    pending = _counts(pool, run_id).get("pending_review", 0)
    with pool.connection() as conn:
        return _insert_reviewers(conn, run, kind, pending, actor_id)


def nudge_reviewers(pool: ConnectionPool, run_id, actor_id) -> int | None:
    """Remind reviewers, at most once per cooldown per run. Returns how many were notified, or None when
    reviewers were already notified inside the cooldown. The check and the insert share one transaction
    under a per-run advisory lock, so two simultaneous nudges cannot both pass."""
    run = _run(pool, run_id)
    if run is None:
        return 0
    pending = _counts(pool, run_id).get("pending_review", 0)
    with pool.connection() as conn, conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (str(run_id),))
        recent = conn.execute(
            "select 1 from notifications where run_id = %s and kind in ('review_requested', 'review_nudged') "
            "and created_at > now() - make_interval(mins => %s) limit 1",
            (run_id, NUDGE_COOLDOWN_MINUTES)).fetchone()
        if recent is not None:
            return None
        return _insert_reviewers(conn, run, "review_nudged", pending, actor_id)


def notify_creator(pool: ConnectionPool, run_id, kind: str, actor_id=None) -> int:
    """Tell the auditor who started the run. Skipped when there is no creator or they caused the event."""
    run = _run(pool, run_id)
    if run is None or run["created_by"] is None or run["created_by"] == actor_id:
        return 0
    name = run["dataset_name"] or "a dataset"
    if kind == "review_done":
        counts = _counts(pool, run_id)
        title = "Review finished"
        body = (f"All high-risk findings for {name} were reviewed ({counts.get('approved', 0)} confirmed, "
                f"{counts.get('rejected', 0)} rejected). The report is being written.")
    else:
        title = "Audit complete"
        body = f"The audit of {name} is finished and its report is ready."
    with pool.connection() as conn:
        rows = conn.execute(_NOTIFY_ONE_SQL, (
            run["org_id"], run["created_by"], kind, run["id"], title, body, f"/runs/{run['id']}")).fetchall()
    return len(rows)


def after_graph(pool: ConnectionPool, run_id) -> None:
    """Called when graph.invoke returns: the run is either paused for review or finished."""
    run = _run(pool, run_id)
    if run is None:
        return
    if run["status"] == "awaiting_review":
        notify_reviewers(pool, run_id, "review_requested", actor_id=run["created_by"])  # the starter knows
    elif run["status"] == "completed":
        notify_creator(pool, run_id, "run_completed")


def safe_after_graph(pool: ConnectionPool, run_id) -> None:
    try:
        after_graph(pool, run_id)
    except Exception:  # noqa: BLE001 - a missed notification must not fail the audit
        log.exception("Could not send notifications for run %s", run_id)


def safe_review_done(pool: ConnectionPool, run_id, actor_id) -> None:
    try:
        notify_creator(pool, run_id, "review_done", actor_id)
    except Exception:  # noqa: BLE001 - the review is already saved
        log.exception("Could not send review-done notification for run %s", run_id)


def list_for_user(pool: ConnectionPool, user_id, limit: int = 50) -> dict:
    with pool.connection() as conn:
        items = conn.execute(
            "select id, kind, run_id, title, body, link, created_at, read_at from notifications "
            "where user_id = %s order by created_at desc limit %s", (user_id, limit)).fetchall()
        unread = conn.execute(
            "select count(*) as n from notifications where user_id = %s and read_at is null",
            (user_id,)).fetchone()["n"]
    return {"unread": unread, "items": items}


def mark_read(pool: ConnectionPool, user_id, notification_id) -> bool:
    with pool.connection() as conn:
        row = conn.execute(
            "update notifications set read_at = now() where id = %s and user_id = %s and read_at is null "
            "returning id", (notification_id, user_id)).fetchone()
    return row is not None


def mark_all_read(pool: ConnectionPool, user_id) -> int:
    with pool.connection() as conn:
        rows = conn.execute(
            "update notifications set read_at = now() where user_id = %s and read_at is null returning id",
            (user_id,)).fetchall()
    return len(rows)
