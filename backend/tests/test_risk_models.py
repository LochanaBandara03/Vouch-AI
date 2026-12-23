"""Risk model storage, admin endpoints, activation and rescoring, queue order, detector scoring.
An in-memory fake pool answers by SQL text, so these check our statements and logic, not Postgres
behaviour (the transaction, FOR UPDATE, the partial unique index and ORDER BY are untested here)."""
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

os.environ.setdefault("DATABASE_URL", "postgresql://x")
os.environ.setdefault("SUPABASE_URL", "https://x.supabase.co")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.agents.graph import attach_model_scores  # noqa: E402
from app.api.routes import admin as admin_route  # noqa: E402
from app.core.db import get_pool  # noqa: E402
from app.core.security import CurrentUser, get_any_user  # noqa: E402
from app.main import app  # noqa: E402
from app.triage.model import ARTIFACT_KIND, FEATURE_SET, feature_names  # noqa: E402
from app.triage.queue import MODEL_QUEUE_ORDER_SQL, QUEUE_ORDER_SQL  # noqa: E402

ORG, OTHER = uuid4(), uuid4()
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def artifact(coef=2.0):
    names = feature_names()
    return {"kind": ARTIFACT_KIND, "feature_set": FEATURE_SET, "feature_names": names,
            "means": [0.0] * len(names), "scales": [1.0] * len(names),
            "coefficients": [coef if n == "vendor_new" else 0.0 for n in names], "intercept": 0.0}


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class FakeDB:
    """Models, findings and labels in memory. Answers the statements the services send."""

    def __init__(self):
        self.models, self.findings, self.labels, self.calls = {}, [], [], []

    def add_model(self, org, active=False, train_until=None, art=None):
        mid = uuid4()
        self.models[mid] = {"id": mid, "org_id": org, "artifact": art or artifact(), "metrics": {"beats_baseline": True},
                            "feature_set": FEATURE_SET, "train_until": train_until, "n_labels": 200, "n_rejected": 40,
                            "beats_baseline": True, "is_active": active, "created_at": T0 + timedelta(len(self.models)),
                            "created_by": None, "activated_at": None, "activated_by": None}
        return mid

    def add_finding(self, org, status="pending_review", features=None, reasons=None):
        f = {"id": uuid4(), "org_id": org, "status": status, "triage_features": features,
             "risk_reasons": list(reasons or []), "p_confirm": None, "risk_model_id": None}
        self.findings.append(f)
        return f

    # pool protocol
    def connection(self):
        return self

    def cursor(self):
        return self

    def transaction(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def _summary(self, m):
        return {k: v for k, v in m.items() if k != "artifact"}

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        if "from findings where org_id = %s and status in ('approved', 'rejected')" in sql:
            assert "org_id = %s" in sql
            return _Result([r for r in self.labels if r["org_id"] == params[0]])
        if sql.startswith("insert into risk_models"):
            assert "false" in sql  # saved inactive
            org, art, metrics, fs, until, n, nrej, beats, user = params
            mid = self.add_model(org, False, until, art.obj)
            self.models[mid].update(metrics=metrics.obj, n_labels=n, n_rejected=nrej, beats_baseline=beats, created_by=user)
            return _Result([self._summary(self.models[mid])])
        if "from risk_models where org_id = %s order by" in sql:
            assert "artifact" not in sql
            return _Result([self._summary(m) for m in sorted(self.models.values(), key=lambda m: m["created_at"], reverse=True)
                            if m["org_id"] == params[0]])
        if "select 1 as active from risk_models" in sql:
            return _Result([{"active": 1}] if any(m["org_id"] == params[0] and m["is_active"] for m in self.models.values()) else [])
        if sql.startswith("select id, artifact from risk_models"):
            m = self.models.get(params[0])
            return _Result([m] if m and m["org_id"] == params[1] else [])
        if sql.startswith("update risk_models set is_active = false where org_id = %s and is_active and id"):
            for m in self.models.values():
                if m["org_id"] == params[0] and m["id"] != params[1]:
                    m["is_active"] = False
            return _Result([])
        if sql.startswith("update risk_models set is_active = true"):
            user, mid, org = params
            m = self.models[mid]
            assert m["org_id"] == org
            m.update(is_active=True, activated_by=user, activated_at=T0)
            return _Result([self._summary(m)])
        if sql.startswith("update risk_models set is_active = false where org_id = %s and is_active returning"):
            hit = [m for m in self.models.values() if m["org_id"] == params[0] and m["is_active"]]
            for m in hit:
                m["is_active"] = False
            return _Result([{"id": m["id"]} for m in hit])
        if sql.startswith("select id, triage_features, risk_reasons from findings") or sql.startswith(
                "select id, risk_reasons from findings"):
            assert "org_id = %s" in sql and "status = 'pending_review'" in sql
            return _Result([f for f in self.findings if f["org_id"] == params[0] and f["status"] == "pending_review"])
        raise AssertionError(sql)

    def executemany(self, sql, seq):
        assert "org_id = %s" in sql and "status = 'pending_review'" in sql
        by_id = {f["id"]: f for f in self.findings}
        for row in seq:
            f = by_id[row[-2]]
            assert f["org_id"] == row[-1] and f["status"] == "pending_review"
            if "p_confirm = null" in sql:
                f.update(p_confirm=None, risk_model_id=None, risk_reasons=row[0].obj)
            else:
                f.update(p_confirm=row[0], risk_model_id=row[1], risk_reasons=row[2].obj)


def user(role="admin", org=ORG):
    return CurrentUser(id=uuid4(), email="a@x.com", role=role, org_id=org, status="active", requested_role=role)


@pytest.fixture
def db():
    return FakeDB()


@pytest.fixture
def client(db):
    app.dependency_overrides[get_pool] = lambda: db
    app.dependency_overrides[get_any_user] = lambda: user()
    yield TestClient(app)
    app.dependency_overrides.clear()


def label(i, org=ORG, status="approved", rule="duplicate_payment"):
    return {"org_id": org, "rule_id": rule, "record_id": f"R{i}", "run_id": uuid4(), "evidence": {"i": i},
            "triage_features": {"vendor_new": 1}, "status": status, "review_mode": "single",
            "reviewed_at": T0 + timedelta(hours=i), "risk_score": 50.0, "severity": "high"}


# --- training ----------------------------------------------------------------------------------------

def test_train_with_too_few_labels_writes_nothing(client, db):
    db.labels = [label(i) for i in range(3)] + [label(9, OTHER)]
    r = client.post("/admin/risk-model/train")
    body = r.json()
    assert r.status_code == 200 and body["trained"] is False and body["model"] is None
    assert body["message"].startswith("Not ready to train") and body["readiness"]["n_labels"] == 3
    assert db.models == {} and not any("insert" in sql for sql, _ in db.calls)
    assert "artifact" not in body


def test_trained_model_is_saved_inactive_and_returned_without_artifact(client, db, monkeypatch):
    result = {"trained": True, "reason": None, "artifact": artifact(), "metrics": {"beats_baseline": False},
              "n_labels": 210, "n_rejected": 40, "train_until": "2026-02-01T00:00:00+00:00", "readiness": {"ready": True}}
    monkeypatch.setattr(admin_route, "train", lambda labels, engine="logreg": result)
    r = client.post("/admin/risk-model/train")
    body = r.json()
    assert r.status_code == 200 and body["trained"] is True and body["model"]["is_active"] is False
    assert "artifact" not in body["model"] and body["model"]["beats_baseline"] is False
    (m,) = db.models.values()
    assert m["org_id"] == ORG and m["is_active"] is False and m["n_labels"] == 210
    assert "p_confirm" not in r.text and "likely" not in r.text.lower()


# --- activation --------------------------------------------------------------------------------------

def test_activate_flips_flag_and_rescores_only_this_orgs_pending_rows(client, db):
    old, new = db.add_model(ORG, active=True), db.add_model(ORG)
    theirs = db.add_model(OTHER, active=True)
    feats = {"vendor_new": 1, "vendor_age_days": 10}
    pending = db.add_finding(ORG, features=feats, reasons=["amount is high"])
    no_features = db.add_finding(ORG, features={})
    reviewed = db.add_finding(ORG, status="approved", features=feats)
    elsewhere = db.add_finding(OTHER, features=feats)

    r = client.post(f"/admin/risk-model/{new}/activate")
    assert r.status_code == 200 and r.json()["is_active"] is True and r.json()["rescored"] == 2
    assert db.models[new]["is_active"] and not db.models[old]["is_active"]
    assert db.models[theirs]["is_active"]                      # another org's model untouched
    assert pending["p_confirm"] > 0.5 and pending["risk_model_id"] == new
    assert pending["risk_reasons"][0] == "amount is high"       # existing reason kept
    assert pending["risk_reasons"][1] == "ranked higher because vendor was created 10 days before the payment"
    assert no_features["p_confirm"] is None and no_features["risk_model_id"] is None
    for untouched in (reviewed, elsewhere):
        assert untouched["p_confirm"] is None and untouched["risk_reasons"] == []

    client.post(f"/admin/risk-model/{new}/activate")           # again: no duplicate model reasons
    assert len(pending["risk_reasons"]) == 2


def test_activate_model_of_another_org_is_404_and_changes_nothing(client, db):
    mine, theirs = db.add_model(ORG, active=True), db.add_model(OTHER)
    f = db.add_finding(ORG, features={"vendor_new": 1})
    r = client.post(f"/admin/risk-model/{theirs}/activate")
    assert r.status_code == 404
    assert db.models[mine]["is_active"] and not db.models[theirs]["is_active"] and f["p_confirm"] is None
    assert client.post(f"/admin/risk-model/{uuid4()}/activate").status_code == 404


def test_activate_with_unloadable_artifact_is_409(client, db):
    bad = db.add_model(ORG, art={"kind": "other"})
    assert client.post(f"/admin/risk-model/{bad}/activate").status_code == 409
    assert not db.models[bad]["is_active"]


def test_deactivate_clears_scores_and_model_reasons(client, db):
    mid = db.add_model(ORG, active=True)
    f = db.add_finding(ORG, features={"vendor_new": 1}, reasons=["amount is high", "ranked higher because x"])
    f.update(p_confirm=0.9, risk_model_id=mid)
    r = client.post("/admin/risk-model/deactivate")
    assert r.json() == {"deactivated": True} and not db.models[mid]["is_active"]
    assert f["p_confirm"] is None and f["risk_model_id"] is None and f["risk_reasons"] == ["amount is high"]
    assert client.post("/admin/risk-model/deactivate").json() == {"deactivated": False}


# --- status ------------------------------------------------------------------------------------------

def test_status_lists_models_and_suggests_retrain(client, db):
    db.labels = [label(i, status="rejected" if i % 5 == 0 else "approved", rule="a" if i % 2 else "b")
                 for i in range(220)]
    db.labels.append(label(1, OTHER))
    cut = T0 + timedelta(hours=169)                              # 50 labels reviewed after hour 169 (170..219)
    db.add_model(ORG, active=True, train_until=cut)
    db.add_model(OTHER, active=True)
    body = client.get("/admin/risk-model").json()
    assert body["readiness"]["ready"] is True and body["readiness"]["n_labels"] == 220
    assert len(body["models"]) == 1 and body["active"]["is_active"] and "artifact" not in body["active"]
    assert body["labels_since_active"] == 50 and body["retrain_suggested"] is True


def test_status_without_a_model_counts_all_usable_labels(client, db):
    db.labels = [label(i) for i in range(10)] + [dict(label(99), review_mode="bulk")]
    body = client.get("/admin/risk-model").json()
    assert body["active"] is None and body["models"] == []
    assert body["labels_since_active"] == 10 and body["retrain_suggested"] is False
    assert body["readiness"]["excluded"]["not_single"] == 1


# --- access and queue --------------------------------------------------------------------------------

@pytest.mark.parametrize("role", ["auditor", "reviewer"])
def test_non_admin_gets_403(db, role):
    app.dependency_overrides[get_pool] = lambda: db
    app.dependency_overrides[get_any_user] = lambda: user(role)
    c = TestClient(app)
    try:
        assert c.get("/admin/risk-model").status_code == 403
        assert c.post("/admin/risk-model/train").status_code == 403
        assert c.post("/admin/risk-model/deactivate").status_code == 403
        assert c.post(f"/admin/risk-model/{uuid4()}/activate").status_code == 403
    finally:
        app.dependency_overrides.clear()
    assert db.calls == []


def queue_sql(db):
    return [sql for sql, _ in db.calls if "from findings" in sql][-1]


def test_queue_uses_model_order_only_when_a_model_is_active(client, db):
    db.findings = []
    # The fake answers the pending-findings selects only; give the queue its own SELECT.
    original = db.execute

    def execute(sql, params=()):
        if sql.startswith("select id, run_id"):
            db.calls.append((sql, params))
            return _Result([])
        return original(sql, params)

    db.execute = execute
    client.get("/findings/review-queue")
    plain = queue_sql(db)
    assert plain.endswith("order by " + QUEUE_ORDER_SQL) and "p_confirm" not in plain

    db.add_model(OTHER, active=True)                             # another org's model does not count
    client.get("/findings/review-queue")
    assert queue_sql(db).endswith("order by " + QUEUE_ORDER_SQL)

    db.add_model(ORG, active=True)
    client.get("/findings/review-queue")
    sql = queue_sql(db)
    assert sql.endswith("order by " + MODEL_QUEUE_ORDER_SQL) and "org_id = %s" in sql
    assert "p_confirm" not in sql.split(" from ")[0]            # not in the returned columns


# --- detector scoring --------------------------------------------------------------------------------

class ModelStore:
    def __init__(self, row=None, fail=False):
        self.row, self.fail = row, fail

    def active_risk_model(self, org_id):
        if self.fail:
            raise RuntimeError("db down")
        return self.row


def new_findings():
    return [{"risk_reasons": ["r0"], "triage_features": {"vendor_new": 1, "vendor_age_days": 3}},
            {"risk_reasons": [], "triage_features": {}}]


def test_detector_scores_new_findings_with_active_model():
    fs = new_findings()
    mid = uuid4()
    assert attach_model_scores(fs, ModelStore({"id": mid, "artifact": artifact()}), ORG) == "scored"
    assert fs[0]["p_confirm"] > 0.5 and fs[0]["risk_model_id"] == mid
    assert fs[0]["risk_reasons"][0] == "r0" and fs[0]["risk_reasons"][1].startswith("ranked higher because")
    assert fs[1]["p_confirm"] is None and fs[1]["risk_model_id"] is None


def test_detector_scoring_without_model_or_on_error_leaves_findings_alone():
    for store in (ModelStore(None), object()):
        fs = new_findings()
        assert attach_model_scores(fs, store, ORG) == "none"
        assert all("p_confirm" not in f for f in fs)
    for store in (ModelStore(fail=True), ModelStore({"id": uuid4(), "artifact": {"kind": "bad"}})):
        fs = new_findings()
        assert attach_model_scores(fs, store, ORG).startswith("failed")
        assert all("p_confirm" not in f and "risk_model_id" not in f for f in fs)
        assert fs[0]["risk_reasons"] == ["r0"]
