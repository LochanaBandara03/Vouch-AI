"""Pending-account gate and approval, with a fake pool (no database)."""
import os
from uuid import uuid4

os.environ.setdefault("DATABASE_URL", "postgresql://x")
os.environ.setdefault("SUPABASE_URL", "https://x.supabase.co")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.db import CHECKPOINT_TABLES, get_pool, lock_checkpoint_tables  # noqa: E402
from app.core.security import PENDING_DETAIL, CurrentUser, get_any_user  # noqa: E402
from app.main import app  # noqa: E402

ORG, OTHER_ORG = uuid4(), uuid4()


class FakePool:
    """Holds profiles in a dict and mimics the two UPDATE ... RETURNING statements."""

    def __init__(self, profiles):
        self.profiles = profiles
        self.calls = []

    def connection(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params):
        self.calls.append((sql, params))
        assert "org_id = %s" in sql
        if "set status = 'active'" in sql:
            user_id, org_id = params
            row = self.profiles.get(user_id)
            if row is None or row["org_id"] != org_id:
                return _Result(None)
            row["status"] = "active"
            return _Result({k: v for k, v in row.items() if k != "org_id"})
        raise AssertionError(sql)


class _Result:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


def make_user(role="reviewer", status="active"):
    return CurrentUser(id=uuid4(), email="u@x.com", role=role, org_id=ORG, status=status, requested_role=role)


@pytest.fixture
def client():
    yield TestClient(app)
    app.dependency_overrides.clear()


def login_as(user, pool=None):
    app.dependency_overrides[get_any_user] = lambda: user
    app.dependency_overrides[get_pool] = lambda: pool


def test_pending_user_can_read_me(client):
    user = make_user(status="pending")
    login_as(user)
    r = client.get("/me")
    assert r.status_code == 200
    assert r.json()["status"] == "pending" and r.json()["requested_role"] == "reviewer"


@pytest.mark.parametrize("method,path", [
    ("get", "/datasets"), ("get", "/runs"), ("get", "/findings/review-queue"), ("get", "/admin/users"),
])
def test_pending_user_blocked_everywhere_else(client, method, path):
    login_as(make_user(role="admin", status="pending"))
    r = getattr(client, method)(path)
    assert r.status_code == 403
    assert r.json()["detail"] == PENDING_DETAIL


def test_approve_requires_admin(client):
    login_as(make_user(role="reviewer"))
    assert client.post(f"/admin/users/{uuid4()}/approve").status_code == 403


def test_approve_activates_and_is_idempotent(client):
    target = uuid4()
    pool = FakePool({target: {"id": target, "org_id": ORG, "email": "p@x.com", "role": "reviewer",
                              "status": "pending", "requested_role": "reviewer", "created_at": None}})
    login_as(make_user(role="admin"), pool)
    for _ in range(2):
        r = client.post(f"/admin/users/{target}/approve")
        assert r.status_code == 200
        assert r.json()["status"] == "active" and r.json()["role"] == "reviewer"
    assert all(params[1] == ORG for _, params in pool.calls)


def test_approve_other_org_is_404(client):
    target = uuid4()
    pool = FakePool({target: {"id": target, "org_id": OTHER_ORG, "status": "pending"}})
    login_as(make_user(role="admin"), pool)
    assert client.post(f"/admin/users/{target}/approve").status_code == 404
    assert pool.profiles[target]["status"] == "pending"


def test_startup_locks_the_checkpoint_tables():
    ran = []

    class Pool:
        def connection(self):
            return self

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql):
            ran.append(sql)

    lock_checkpoint_tables(Pool())
    assert ran == [f"alter table if exists {t} enable row level security" for t in CHECKPOINT_TABLES]
