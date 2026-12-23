"""Notifications between auditors and reviewers. Fake pool, no database: these check who is addressed, the
SQL text and parameters, and the route guards, not Postgres behaviour."""
import os
from uuid import uuid4

os.environ.setdefault("DATABASE_URL", "postgresql://x")
os.environ.setdefault("SUPABASE_URL", "https://x.supabase.co")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.api.routes import findings as findings_route  # noqa: E402
from app.api.routes import runs as runs_route  # noqa: E402
from app.core.db import get_pool  # noqa: E402
from app.core.security import CurrentUser, get_any_user  # noqa: E402
from app.main import app  # noqa: E402
from app.services import notifications as n  # noqa: E402
from app.services import runs as runs_svc  # noqa: E402

ORG = uuid4()
RUN = uuid4()
AUDITOR = uuid4()


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class ScriptedPool:
    """Answers by a fragment of the SQL text. `script` maps fragment -> rows; the first match wins."""

    def __init__(self, script=None):
        self.script = script or {}
        self.calls = []

    def connection(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        for fragment, rows in self.script.items():
            if fragment in sql:
                return _Result(rows)
        return _Result([])

    def transaction(self):
        return self

    def inserts(self):
        return [c for c in self.calls if c[0].startswith("insert into notifications")]


def run_row(status="awaiting_review", created_by=AUDITOR):
    return {"id": RUN, "org_id": ORG, "status": status, "created_by": created_by, "dataset_name": "Q3 ledger"}


def test_reviewers_are_all_active_reviewers_and_admins_except_the_actor():
    actor = uuid4()
    pool = ScriptedPool({"from audit_runs r": [run_row()], "group by status": [{"status": "pending_review", "n": 3}],
                         "insert into notifications": [{"id": 1}, {"id": 2}]})
    assert n.notify_reviewers(pool, RUN, "review_nudged", actor) == 2
    sql, params = pool.inserts()[0]
    assert "p.org_id = %s" in sql and "p.status = 'active'" in sql and "p.role in ('reviewer', 'admin')" in sql
    assert "p.id is distinct from %s" in sql
    org, kind, run, title, body, link, org_filter, excluded = params
    assert (org, kind, run, link, org_filter, excluded) == (ORG, "review_nudged", RUN, "/review", ORG, actor)
    assert title.startswith("Reminder") and "3 high-risk findings" in body and "Q3 ledger" in body


def test_reviewer_message_uses_singular_for_one_finding():
    pool = ScriptedPool({"from audit_runs r": [run_row()], "group by status": [{"status": "pending_review", "n": 1}]})
    n.notify_reviewers(pool, RUN)
    assert "1 high-risk finding from" in pool.inserts()[0][1][4] and "is waiting" in pool.inserts()[0][1][4]


def test_unknown_run_notifies_nobody():
    pool = ScriptedPool()
    assert n.notify_reviewers(pool, RUN) == 0 and n.notify_creator(pool, RUN, "run_completed") == 0
    assert pool.inserts() == []


def test_creator_gets_review_done_with_counts_and_a_link_to_the_run():
    reviewer = uuid4()
    pool = ScriptedPool({"from audit_runs r": [run_row()],
                         "group by status": [{"status": "approved", "n": 2}, {"status": "rejected", "n": 1}],
                         "insert into notifications": [{"id": 1}]})
    assert n.notify_creator(pool, RUN, "review_done", reviewer) == 1
    org, user, kind, run, title, body, link = pool.inserts()[0][1]
    assert (org, user, kind, run, link) == (ORG, AUDITOR, "review_done", RUN, f"/runs/{RUN}")
    assert "2 confirmed, 1 rejected" in body


def test_creator_is_not_told_about_their_own_action_or_when_unknown():
    pool = ScriptedPool({"from audit_runs r": [run_row()]})
    assert n.notify_creator(pool, RUN, "review_done", actor_id=AUDITOR) == 0
    pool = ScriptedPool({"from audit_runs r": [run_row(created_by=None)]})
    assert n.notify_creator(pool, RUN, "run_completed") == 0
    assert pool.inserts() == []


@pytest.mark.parametrize("status,expected", [("awaiting_review", "review_requested"), ("completed", "run_completed"),
                                              ("failed", None), ("reporting", None)])
def test_after_graph_notifies_by_the_status_the_run_stopped_in(status, expected):
    pool = ScriptedPool({"from audit_runs r": [run_row(status)], "insert into notifications": [{"id": 1}]})
    n.after_graph(pool, RUN)
    kinds = [n_kind(c) for c in pool.inserts()]
    assert kinds == ([expected] if expected else [])


def n_kind(call):
    sql, params = call
    return params[1] if sql is n._NOTIFY_REVIEWERS_SQL else params[2]


def test_an_admin_who_started_the_run_is_not_told_it_needs_review():
    pool = ScriptedPool({"from audit_runs r": [run_row()], "insert into notifications": [{"id": 1}]})
    n.after_graph(pool, RUN)
    assert pool.inserts()[0][1][-1] == AUDITOR  # excluded as the actor


def test_run_graph_notifies_after_success_but_not_after_failure(monkeypatch):
    seen = []
    monkeypatch.setattr(runs_svc.notifications, "safe_after_graph", lambda pool, run_id: seen.append(run_id))
    monkeypatch.setattr(runs_svc, "mark_failed", lambda *a: None)

    class Graph:
        def __init__(self, fail):
            self.fail = fail

        def invoke(self, *a):
            if self.fail:
                raise RuntimeError("boom")

    runs_svc.run_graph(Graph(False), None, RUN, {})
    runs_svc.run_graph(Graph(True), None, RUN, {})
    assert seen == [RUN]


def test_notification_errors_never_escape(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(n, "after_graph", boom)
    monkeypatch.setattr(n, "notify_creator", boom)
    n.safe_after_graph(None, RUN)
    n.safe_review_done(None, RUN, uuid4())


@pytest.fixture
def client():
    app.state.graph = object()  # the review routes hand it to a background task, which the tests stub out
    yield TestClient(app)
    app.dependency_overrides.clear()


def login(pool, role="auditor"):
    user = CurrentUser(id=uuid4(), email="u@x.com", role=role, org_id=ORG, status="active", requested_role=role)
    app.dependency_overrides[get_any_user] = lambda: user
    app.dependency_overrides[get_pool] = lambda: pool
    return user


def test_nudge_notifies_reviewers_for_a_run_awaiting_review(client):
    pool = ScriptedPool({"select status from audit_runs": [{"status": "awaiting_review"}],
                         "from notifications where run_id": [],
                         "from audit_runs r": [run_row()], "insert into notifications": [{"id": 1}, {"id": 2}]})
    user = login(pool)
    r = client.post(f"/runs/{RUN}/nudge")
    assert r.status_code == 200 and r.json() == {"notified": 2}
    assert pool.inserts()[0][1][1] == "review_nudged" and pool.inserts()[0][1][-1] == user.id
    assert pool.calls[0][1] == (RUN, ORG)  # the run lookup is scoped by org


def test_nudge_checks_the_cooldown_and_inserts_under_one_per_run_lock():
    pool = ScriptedPool({"from audit_runs r": [run_row()], "insert into notifications": [{"id": 1}]})
    assert n.nudge_reviewers(pool, RUN, uuid4()) == 1
    sqls = [c[0] for c in pool.calls]
    lock = next(i for i, q in enumerate(sqls) if "pg_advisory_xact_lock" in q)
    check = next(i for i, q in enumerate(sqls) if "from notifications where run_id" in q)
    insert = next(i for i, q in enumerate(sqls) if q.startswith("insert into notifications"))
    assert lock < check < insert
    assert pool.calls[lock][1] == (str(RUN),)


def test_nudge_inside_the_cooldown_inserts_nothing():
    pool = ScriptedPool({"from audit_runs r": [run_row()], "from notifications where run_id": [{"?column?": 1}]})
    assert n.nudge_reviewers(pool, RUN, uuid4()) is None
    assert pool.inserts() == []


def test_nudge_is_refused_for_the_wrong_status_unknown_runs_and_during_cooldown(client):
    pool = ScriptedPool({"select status from audit_runs": [{"status": "completed"}]})
    login(pool)
    assert client.post(f"/runs/{RUN}/nudge").status_code == 409
    login(ScriptedPool())
    assert client.post(f"/runs/{RUN}/nudge").status_code == 404
    pool = ScriptedPool({"select status from audit_runs": [{"status": "awaiting_review"}],
                         "from audit_runs r": [run_row()], "from notifications where run_id": [{"?column?": 1}]})
    login(pool)
    assert client.post(f"/runs/{RUN}/nudge").status_code == 429
    assert pool.inserts() == []


def test_a_reviewer_cannot_nudge(client):
    login(ScriptedPool(), role="reviewer")
    assert client.post(f"/runs/{RUN}/nudge").status_code == 403


def test_list_and_mark_read_are_scoped_to_the_caller(client):
    pool = ScriptedPool({"count(*)": [{"n": 4}], "from notifications where user_id": [{"id": 1, "title": "t"}],
                         "update notifications": [{"id": 1}]})
    user = login(pool)
    body = client.get("/notifications").json()
    assert body["unread"] == 4 and body["items"][0]["title"] == "t"
    assert all(c[1][0] == user.id for c in pool.calls)
    nid = uuid4()
    assert client.post(f"/notifications/{nid}/read").status_code == 200
    assert pool.calls[-1][1] == (nid, user.id)
    assert client.post("/notifications/read-all").json() == {"marked": 1}
    login(ScriptedPool())
    assert client.post(f"/notifications/{nid}/read").status_code == 404


def test_last_review_tells_the_auditor_and_an_earlier_one_does_not(client, monkeypatch):
    told = []
    monkeypatch.setattr(findings_route.notifications, "safe_review_done", lambda *a: told.append(a))
    monkeypatch.setattr(findings_route.svc, "run_graph", lambda *a: None)
    pool = ScriptedPool({"update findings": [{"id": uuid4(), "run_id": RUN, "rule_id": "r", "evidence": {}}]})
    user = login(pool, role="reviewer")
    monkeypatch.setattr(findings_route.svc, "claim_resume", lambda *a: False)
    client.post(f"/findings/{uuid4()}/review", json={"decision": "approved"})
    assert told == []
    monkeypatch.setattr(findings_route.svc, "claim_resume", lambda *a: True)
    client.post(f"/findings/{uuid4()}/review", json={"decision": "approved"})
    assert told == [(pool, RUN, user.id)]


def test_review_all_tells_only_the_auditors_of_runs_it_resumed(client, monkeypatch):
    resumed_run, waiting_run = uuid4(), uuid4()
    told = []
    monkeypatch.setattr(findings_route.notifications, "safe_review_done", lambda *a: told.append(a))
    monkeypatch.setattr(findings_route.svc, "run_graph", lambda *a: None)
    monkeypatch.setattr(findings_route.svc, "claim_resume", lambda pool, run_id, org: run_id == resumed_run)
    pool = ScriptedPool({"update findings": [{"run_id": resumed_run}, {"run_id": waiting_run}]})
    user = login(pool, role="reviewer")
    r = client.post("/findings/review-all", json={"decision": "approved"})
    assert r.json() == {"reviewed": 2, "runs_resumed": 1}
    assert told == [(pool, resumed_run, user.id)]


def test_manual_resume_tells_the_auditor_and_a_refused_one_does_not(client, monkeypatch):
    told = []
    monkeypatch.setattr(runs_route.notifications, "safe_review_done", lambda *a: told.append(a))
    monkeypatch.setattr(runs_route.svc, "run_graph", lambda *a: None)
    pool = ScriptedPool()
    user = login(pool, role="reviewer")
    monkeypatch.setattr(runs_route.svc, "claim_resume", lambda *a: False)
    assert client.post(f"/runs/{RUN}/resume").status_code == 409 and told == []
    monkeypatch.setattr(runs_route.svc, "claim_resume", lambda *a: True)
    assert client.post(f"/runs/{RUN}/resume").status_code == 202
    assert told == [(pool, RUN, user.id)]
