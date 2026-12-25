"""Persistence of triage fields, review_mode on review routes, queue order SQL, reviewer prior input.
Fake pool, no database: these check the SQL text and parameters, not Postgres behaviour."""
import os
from uuid import uuid4

os.environ.setdefault("DATABASE_URL", "postgresql://x")
os.environ.setdefault("SUPABASE_URL", "https://x.supabase.co")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from psycopg.types.json import Jsonb  # noqa: E402

from app.api.routes import findings as findings_route  # noqa: E402
from app.core.db import get_pool  # noqa: E402
from app.core.security import CurrentUser, get_any_user  # noqa: E402
from app.main import app  # noqa: E402
from app.services import runs as runs_svc  # noqa: E402
from app.services import store as store_mod  # noqa: E402
from app.triage.prior import reject_priors  # noqa: E402
from app.triage.queue import QUEUE_ORDER_SQL  # noqa: E402

ORG = uuid4()


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class FakePool:
    def __init__(self, rows=None):
        self.rows = rows or []
        self.calls = []
        self.many = []

    def connection(self):
        return self

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        if "from risk_models" in sql:      # the queue asks whether a model is active; none here
            return _Result([])
        return _Result(self.rows)

    def executemany(self, sql, seq):
        self.many.append((sql, list(seq)))


def test_save_findings_persists_triage_keys():
    pool = FakePool()
    finding = dict(rule_id="duplicate_payment", severity="high", record_type="payment", record_id="P1",
                   evidence={"match": "exact"}, explanation="x", confidence=1.0, requires_review=True,
                   risk_score=71.5, risk_reasons=["new vendor"], triage_features={"vendor_new": 1})
    bare = dict(finding, record_id="P2")
    for key in ("risk_score", "risk_reasons", "triage_features"):
        del bare[key]
    store_mod.PgStore(pool).save_findings(str(uuid4()), str(ORG), [finding, bare])
    sql, rows = pool.many[0]
    assert "risk_score, risk_reasons, triage_features" in sql
    assert sql.count("%s") == len(rows[0]) == 17
    score, reasons, features = rows[0][-6:-3]
    assert rows[0][-3:] == (None, None, None) and rows[1][-3:] == (None, None, None)  # no model, no suppression
    assert score == 71.5 and isinstance(reasons, Jsonb) and isinstance(features, Jsonb)
    assert reasons.obj == ["new vendor"] and features.obj == {"vendor_new": 1}
    assert rows[1][-6] == 0.0 and rows[1][-5].obj == [] and rows[1][-4].obj == {}  # defaults when missing
    assert rows[0][3] == "high" and rows[0][10] == "pending_review"  # rule fields unchanged


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(findings_route.svc, "claim_resume", lambda *a, **k: False)
    yield TestClient(app)
    app.dependency_overrides.clear()


def login(pool, role="reviewer"):
    user = CurrentUser(id=uuid4(), email="u@x.com", role=role, org_id=ORG, status="active", requested_role=role)
    app.dependency_overrides[get_any_user] = lambda: user
    app.dependency_overrides[get_pool] = lambda: pool
    return user


def test_single_review_sets_review_mode_single(client):
    pool = FakePool(rows=[{"run_id": uuid4()}])
    user = login(pool)
    fid = uuid4()
    r = client.post(f"/findings/{fid}/review", json={"decision": "rejected"})
    assert r.status_code == 200
    sql, params = pool.calls[0]
    assert "review_mode = 'single'" in sql and "org_id = %s" in sql and "status = 'pending_review'" in sql
    assert findings_route.RUN_AWAITING in sql
    assert params == ("rejected", user.id, None, fid, ORG)


def test_review_all_sets_review_mode_bulk(client):
    pool = FakePool(rows=[{"run_id": uuid4()}])
    user = login(pool)
    fid = uuid4()
    r = client.post("/findings/review-all", json={"decision": "rejected", "finding_ids": [str(fid)]})
    assert r.status_code == 200 and r.json()["reviewed"] == 1
    sql, params = pool.calls[0]
    assert "review_mode = 'bulk'" in sql and "org_id = %s" in sql and "status = 'pending_review'" in sql
    assert "id = any(%s)" in sql and findings_route.RUN_AWAITING in sql
    assert params == ("rejected", user.id, None, ORG, [fid])


def test_review_all_refuses_a_request_without_the_shown_ids(client):
    pool = FakePool()
    login(pool)
    assert client.post("/findings/review-all", json={"decision": "approved"}).status_code == 422
    assert pool.calls == []


def test_review_queue_uses_queue_order_and_org_scope(client):
    pool = FakePool(rows=[{"id": 1, "risk_score": 80.0, "risk_reasons": ["a"]}])
    login(pool)
    r = client.get("/findings/review-queue")
    assert r.status_code == 200 and r.json()[0]["risk_reasons"] == ["a"]
    sql, params = pool.calls[-1]
    assert sql.endswith("order by " + QUEUE_ORDER_SQL)
    assert QUEUE_ORDER_SQL.startswith("risk_score desc, case severity")
    assert "org_id = %s" in sql and "status = 'pending_review'" in sql and params == (ORG,)
    assert findings_route.RUN_AWAITING in sql


def test_bulk_and_unmarked_rows_do_not_feed_the_prior():
    rows = [dict(rule_id="duplicate_payment", match="exact", status="rejected", review_mode="bulk")] * 9
    rows += [dict(rule_id="duplicate_payment", match="exact", status="rejected", review_mode=None)] * 3
    rows += [dict(rule_id="duplicate_payment", match="exact", status="approved", review_mode="single")]
    pool = FakePool(rows=rows)
    got = store_mod.reviewed_labels(pool, ORG)
    sql, params = pool.calls[0]
    assert "org_id = %s" in sql and "status in ('approved', 'rejected')" in sql and params == (ORG,)
    table = reject_priors(got)
    assert table.org_labels == 1 and table.org_rejected == 0
    assert table.get("duplicate_payment", "exact").labels == 1


def test_startup_fails_interrupted_runs_but_keeps_paused_ones():
    pool = FakePool(rows=[{"id": uuid4()}])
    assert runs_svc.fail_interrupted(pool) == 1
    sql, (error, statuses) = pool.calls[0]
    assert "status = 'failed'" in sql and "status = any(%s)" in sql and "restarted" in error
    assert set(statuses) == {"queued", "planning", "detecting", "resuming", "reporting"}
