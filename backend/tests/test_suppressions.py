"""Reviewer suppressions and rule health. Fakes only, no database: the SQL tests check text and parameters,
not Postgres behaviour."""
import os
import sys
from pathlib import Path
from uuid import uuid4

os.environ.setdefault("DATABASE_URL", "postgresql://x")
os.environ.setdefault("SUPABASE_URL", "https://x.supabase.co")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "data_gen"))

import pandas as pd  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from generate import generate  # noqa: E402
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from psycopg.types.json import Jsonb  # noqa: E402

from app.agents.graph import attach_suppressions, build_graph  # noqa: E402
from app.agents.reporter import _facts, _numbers, template_report, write_report  # noqa: E402
from app.api.routes import findings as findings_route  # noqa: E402
from app.api.routes import rules as rules_route  # noqa: E402
from app.core.db import get_pool  # noqa: E402
from app.core.security import CurrentUser, get_any_user  # noqa: E402
from app.main import app  # noqa: E402
from app.rules.financial import RULES, run_rules  # noqa: E402
from app.services import runs as runs_svc  # noqa: E402
from app.services.lifecycle import HOLDS_RUN  # noqa: E402
from app.services.store import PgStore, status_for, summarize  # noqa: E402
from app.services.suppressions import add_posters, apply_suppressions, find_suppression, match_key  # noqa: E402
from test_workflow import FakeStore  # noqa: E402

ORG, OTHER_ORG = uuid4(), uuid4()


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class FakePool:
    """Answers by SQL text. `finding` is what the review update returns; `inserted` records suppression inserts."""

    def __init__(self, finding=None, existing=None, deleted=True, health=None, poster=None):
        self.finding, self.existing, self.deleted = finding, existing, deleted
        self.health, self.poster = health or [], poster
        self.calls = []

    def connection(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        if sql.startswith("update findings"):
            return _Result([self.finding] if self.finding else [])
        if sql.startswith("select id from suppressions"):
            return _Result([self.existing] if self.existing else [])
        if sql.startswith("insert into suppressions"):
            return _Result([{"id": "sup-1"}])
        if sql.startswith("select je.posted_by"):
            return _Result([{"posted_by": self.poster}] if self.poster else [])
        if sql.startswith("delete from suppressions"):
            return _Result([{"id": params[0]}] if self.deleted else [])
        if "from findings f join audit_runs r" in sql:
            return _Result(self.health)
        return _Result([])

    def sql_like(self, text):
        return [c for c in self.calls if c[0].startswith(text)]


def finding_row(rule_id, evidence):
    return {"id": uuid4(), "run_id": uuid4(), "rule_id": rule_id, "evidence": evidence}


DUP = {"vendor_id": "V1", "amount": 1200.5, "payment_id": "P2", "match": "same_amount"}
ROUND = {"vendor_id": "V9", "amount": 7000.0, "payment_id": "P3"}
OFF = {"entry_id": "J1", "payment_id": "P4", "posted_at": "2025-03-08T23:10:00", "reason": "weekend",
       "posted_by": "E7"}  # 2025-03-08 is a Saturday


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(findings_route.svc, "claim_resume", lambda *a, **k: False)
    yield TestClient(app)
    app.dependency_overrides.clear()


def login(pool, role="reviewer", org=ORG):
    user = CurrentUser(id=uuid4(), email="u@x.com", role=role, org_id=org, status="active", requested_role=role)
    app.dependency_overrides[get_any_user] = lambda: user
    app.dependency_overrides[get_pool] = lambda: pool
    return user


# Review route ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("rule_id, evidence, key", [
    ("duplicate_payment", DUP, {"vendor_id": "V1", "amount": 1200.5}),
    ("round_amount", ROUND, {"vendor_id": "V9", "amount": 7000.0}),
])
def test_reject_with_suppress_similar_creates_row_with_rule_key(client, rule_id, evidence, key):
    pool = FakePool(finding=finding_row(rule_id, evidence))
    user = login(pool)
    r = client.post(f"/findings/{uuid4()}/review",
                    json={"decision": "rejected", "note": "known vendor", "suppress_similar": True})
    assert r.status_code == 200
    body = r.json()
    assert body["suppression_created"] is True and body["suppression_id"] == "sup-1"
    sql, params = pool.sql_like("insert into suppressions")[0]
    assert params[0] == ORG and params[1] == rule_id and isinstance(params[2], Jsonb)
    assert params[2].obj == key and params[3] == "known vendor" and params[4] == user.id


def test_off_hours_posting_cannot_be_suppressed(client):
    pool = FakePool(finding=finding_row("off_hours_posting", OFF))
    login(pool)
    r = client.post(f"/findings/{uuid4()}/review", json={"decision": "rejected", "suppress_similar": True})
    assert r.status_code == 200
    assert r.json()["suppression_created"] is False and "cannot be suppressed" in r.json()["suppression_reason"]
    assert not pool.sql_like("insert into suppressions") and not pool.sql_like("select je.posted_by")


def test_stored_off_hours_row_never_suppresses_a_finding():
    row = sup("off_hours_posting", {"posted_by": "E7", "weekday": 5})
    f = {"rule_id": "off_hours_posting", "evidence": OFF, "requires_review": False}
    assert find_suppression(f, [row], ORG) is None
    assert apply_suppressions([f], [row], ORG) == 0 and "suppressed" not in f


@pytest.mark.parametrize("match", ["same_invoice", "rekeyed_invoice", None])
def test_real_duplicates_never_create_a_suppression(client, match):
    pool = FakePool(finding=finding_row("duplicate_payment", {**DUP, "match": match}))
    login(pool)
    r = client.post(f"/findings/{uuid4()}/review", json={"decision": "rejected", "suppress_similar": True})
    assert r.status_code == 200
    assert r.json()["suppression_created"] is False and "same_amount" in r.json()["suppression_reason"]
    assert not pool.sql_like("insert into suppressions")


@pytest.mark.parametrize("match", ["same_invoice", "rekeyed_invoice"])
def test_stored_row_never_hides_a_real_duplicate(match):
    row = sup("duplicate_payment", {"vendor_id": "V1", "amount": 1200.5})
    real = {"rule_id": "duplicate_payment", "evidence": {**DUP, "match": match}, "requires_review": True}
    assert find_suppression(real, [row], ORG) is None
    assert apply_suppressions([real], [row], ORG) == 0
    assert real["requires_review"] is True and "suppressed" not in real
    repeat = {"rule_id": "duplicate_payment", "evidence": DUP, "requires_review": True}
    assert apply_suppressions([repeat], [row], ORG) == 1


def test_approve_ignores_suppress_similar(client):
    pool = FakePool(finding=finding_row("duplicate_payment", DUP))
    login(pool)
    r = client.post(f"/findings/{uuid4()}/review", json={"decision": "approved", "suppress_similar": True})
    assert r.status_code == 200
    assert r.json()["suppression_created"] is False and "rejection" in r.json()["suppression_reason"]
    assert not pool.sql_like("insert into suppressions") and not pool.sql_like("select id from suppressions")


def test_flag_off_by_default_creates_nothing(client):
    pool = FakePool(finding=finding_row("duplicate_payment", DUP))
    login(pool)
    r = client.post(f"/findings/{uuid4()}/review", json={"decision": "rejected"})
    assert r.json()["suppression_created"] is False and "suppression_reason" not in r.json()
    assert not pool.sql_like("insert into suppressions")


@pytest.mark.parametrize("rule_id", ["segregation_of_duties", "approval_limit_breach", "ghost_vendor",
                                     "bank_change_before_payment", "employee_vendor_match", "split_payment",
                                     "invoice_po_mismatch"])
def test_unsupported_rule_returns_false_with_reason(client, rule_id):
    pool = FakePool(finding=finding_row(rule_id, {"vendor_id": "V1", "amount": 10.0}))
    login(pool)
    r = client.post(f"/findings/{uuid4()}/review", json={"decision": "rejected", "suppress_similar": True})
    assert r.status_code == 200
    assert r.json()["suppression_created"] is False and r.json()["suppression_reason"]
    assert not pool.sql_like("insert into suppressions")


def test_duplicate_suppression_is_not_inserted_twice(client):
    pool = FakePool(finding=finding_row("duplicate_payment", DUP), existing={"id": "sup-0"})
    login(pool)
    body = client.post(f"/findings/{uuid4()}/review", json={"decision": "rejected", "suppress_similar": True}).json()
    assert body["suppression_created"] is False and body["suppression_id"] == "sup-0"
    assert not pool.sql_like("insert into suppressions")


def test_review_all_never_creates_suppressions(client):
    pool = FakePool(finding={"run_id": uuid4()})
    login(pool)
    r = client.post("/findings/review-all", json={"decision": "rejected", "finding_ids": [], "suppress_similar": True})
    assert r.status_code == 200
    assert not any("suppressions" in sql for sql, _ in pool.calls)


# Matching -------------------------------------------------------------------------------------------

def test_match_keys_per_rule():
    assert match_key("duplicate_payment", DUP) == {"vendor_id": "V1", "amount": 1200.5}
    assert match_key("round_amount", ROUND) == {"vendor_id": "V9", "amount": 7000.0}
    assert match_key("off_hours_posting", OFF) is None
    assert match_key("duplicate_payment", {"amount": 5.0}) is None
    assert match_key("ghost_vendor", {"vendor_id": "V1", "amount": 5.0}) is None


def sup(rule_id, match, org=ORG):
    return {"id": uuid4(), "org_id": org, "rule_id": rule_id, "match": match}


def test_matching_suppresses_only_equal_keys():
    f = {"rule_id": "duplicate_payment", "evidence": DUP}
    assert find_suppression(f, [sup("duplicate_payment", {"vendor_id": "V1", "amount": 1200.5})], ORG)
    assert find_suppression(f, [sup("duplicate_payment", {"vendor_id": "V1", "amount": 1200})], ORG) is None
    assert find_suppression(f, [sup("duplicate_payment", {"vendor_id": "V2", "amount": 1200.5})], ORG) is None
    assert find_suppression(f, [sup("round_amount", {"vendor_id": "V1", "amount": 1200.5})], ORG) is None


def test_matching_honours_org():
    f = {"rule_id": "duplicate_payment", "evidence": DUP}
    row = sup("duplicate_payment", {"vendor_id": "V1", "amount": 1200.5}, org=OTHER_ORG)
    assert find_suppression(f, [row], ORG) is None
    assert find_suppression(f, [row], OTHER_ORG) is row


def test_stored_row_for_an_unsupported_rule_never_matches():
    f = {"rule_id": "ghost_vendor", "evidence": {"vendor_id": "V1", "amount": 1200.5}, "requires_review": True}
    assert apply_suppressions([f], [sup("ghost_vendor", {"vendor_id": "V1", "amount": 1200.5})], ORG) == 0
    assert f["requires_review"] is True and "suppressed" not in f


# Detector -------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def data():
    frames, labels = generate(pos=300, seed=7)
    return frames, labels


class SupStore(FakeStore):
    def __init__(self, frames, rows=None, fail=False):
        super().__init__(frames)
        self.rows, self.fail = rows or [], fail

    def active_suppressions(self, org_id):
        if self.fail:
            raise RuntimeError("db down")
        return self.rows


def run_detector(store):
    graph = build_graph(store, InMemorySaver())
    state = {"run_id": "r1", "dataset_id": "d1", "org_id": str(ORG), "scope": None}
    graph.invoke(state, {"configurable": {"thread_id": "r1"}})
    return graph


def with_repeat_order(monkeypatch):
    """The seeded data has no same_amount duplicate, so add one alongside the real findings."""
    real = run_rules
    extra = {"rule_id": "duplicate_payment", "severity": "high", "record_type": "payment", "record_id": "PX",
             "evidence": dict(DUP), "confidence": 1.0, "requires_review": True}

    def fake(frames, checks):
        found = real(frames, checks)
        return found + [dict(extra, evidence=dict(DUP))] if checks == ["duplicate_payment"] else found

    monkeypatch.setattr("app.agents.graph.run_rules", fake)


def test_detector_saves_matching_findings_suppressed_and_leaves_the_rest(data, monkeypatch):
    frames, _ = data
    with_repeat_order(monkeypatch)
    base = SupStore(frames)
    run_detector(base)
    key = match_key("duplicate_payment", DUP)
    store = SupStore(frames, rows=[sup("duplicate_payment", key)])
    run_detector(store)

    assert len(store.findings) == len(base.findings)  # nothing dropped
    by_id = {(f["rule_id"], f["record_id"]): f for f in base.findings}
    hit = 0
    for f in store.findings:
        before = by_id[(f["rule_id"], f["record_id"])]
        if f["record_id"] == "PX":
            hit += 1
            assert f["status"] == "suppressed" and f["requires_review"] is False
        else:
            assert f["status"] == before["status"] and f["requires_review"] == before["requires_review"]
    assert hit == 1
    assert ("detector", "detect") in store.steps


def test_detector_loading_error_leaves_everything_unsuppressed_and_audit_completes(data):
    frames, _ = data
    base = SupStore(frames)
    run_detector(base)
    broken = SupStore(frames, fail=True)
    graph = run_detector(broken)  # must not raise
    assert [f["status"] for f in broken.findings] == [f["status"] for f in base.findings]
    assert graph.get_state({"configurable": {"thread_id": "r1"}}).next == ("review_gate",)

    findings = [{"rule_id": "duplicate_payment", "evidence": DUP, "requires_review": True}]
    note = attach_suppressions(findings, {}, broken, ORG)
    assert note.startswith("failed") and "suppressed" not in findings[0] and findings[0]["requires_review"] is True


def test_store_without_suppressions_means_none(data):
    findings = [{"rule_id": "duplicate_payment", "evidence": DUP, "requires_review": True}]
    assert attach_suppressions(findings, {}, FakeStore({}), ORG) == "none"


def test_add_posters_adds_a_key_only():
    frames = {"journal_entries": pd.DataFrame([{"entry_id": "J1", "posted_by": "E7"}])}
    findings = [{"rule_id": "off_hours_posting", "evidence": {"entry_id": "J1", "reason": "night"}}]
    add_posters(findings, frames)
    assert findings[0]["evidence"] == {"entry_id": "J1", "reason": "night", "posted_by": "E7"}


def test_run_whose_only_high_finding_is_suppressed_is_not_held_for_review(monkeypatch):
    high = {"rule_id": "duplicate_payment", "severity": "high", "record_type": "payment", "record_id": "P2",
            "evidence": DUP, "confidence": 1.0, "requires_review": True}
    monkeypatch.setattr("app.agents.graph.run_rules", lambda frames, checks: [dict(high, evidence=dict(DUP))]
                        if checks == ["duplicate_payment"] else [])
    frames = {"payments": pd.DataFrame(), "journal_entries": pd.DataFrame()}

    held = SupStore(frames)
    graph = run_detector(held)
    assert graph.get_state({"configurable": {"thread_id": "r1"}}).next == ("review_gate",)

    free = SupStore(frames, rows=[sup("duplicate_payment", {"vendor_id": "V1", "amount": 1200.5})])
    graph = run_detector(free)
    assert graph.get_state({"configurable": {"thread_id": "r1"}}).next == ()
    assert free.status == "completed" and ("review_gate", "Paused") not in free.steps
    assert [f["status"] for f in free.findings] == ["suppressed"]
    assert summarize(free.findings)["suppressed"] == 1


def test_status_for_and_lifecycle_sets():
    assert status_for({"requires_review": False, "suppressed": True}) == "suppressed"
    assert status_for({"requires_review": True}) == "pending_review"
    assert status_for({"requires_review": False}) == "open"
    assert HOLDS_RUN == {"pending_review"}


def test_claim_resume_counts_only_pending_review():
    pool = FakePool()
    runs_svc.claim_resume(pool, uuid4(), ORG)
    sql, _ = pool.calls[0]
    assert "status = 'pending_review'" in sql and "suppressed" not in sql and "org_id = %s" in sql


def test_save_findings_stores_status_and_suppression_id():
    class Many(FakePool):
        def cursor(self):
            return self

        def executemany(self, sql, seq):
            self.many = (sql, list(seq))

    pool = Many()
    sid = uuid4()
    hidden = dict(rule_id="duplicate_payment", severity="high", record_type="payment", record_id="P1",
                  evidence={}, confidence=1.0, requires_review=False, suppressed=True, suppression_id=sid)
    plain = dict(hidden, record_id="P2", suppressed=False, suppression_id=None, requires_review=True)
    PgStore(pool).save_findings("r", str(ORG), [hidden, plain])
    sql, rows = pool.many
    assert sql.count("%s") == len(rows[0]) == 17
    assert rows[0][10] == "suppressed" and rows[0][-1] == sid
    assert rows[1][10] == "pending_review" and rows[1][-1] is None


# Report ---------------------------------------------------------------------------------------------

def _rows():
    ev = {"amount": 100.0}
    return [
        {"rule_id": "duplicate_payment", "severity": "high", "status": "approved", "evidence": ev},
        {"rule_id": "duplicate_payment", "severity": "high", "status": "suppressed", "evidence": ev},
        {"rule_id": "duplicate_payment", "severity": "high", "status": "suppressed", "evidence": ev},
        {"rule_id": "round_amount", "severity": "low", "status": "open", "evidence": ev},
    ]


def test_summary_counts_suppressed_per_rule_and_not_as_open():
    s = summarize(_rows(), 50)
    assert s["suppressed"] == 2 and s["open"] == 1 and s["confirmed"] == 1 and s["flagged"] == 4
    assert s["by_rule"]["duplicate_payment"]["suppressed"] == 2 and s["by_rule"]["round_amount"]["suppressed"] == 0


def test_report_facts_and_template_state_the_suppressed_count():
    s = summarize(_rows(), 50)
    assert "Suppressed (matched an earlier reviewer rejection, not reviewed): 2" in _facts(s, [])
    assert "- duplicate_payment: 3, 1, 0, 2" in _facts(s, [])
    assert "Suppressed (matched an earlier rejection):** 2" in template_report(s)
    assert "2 suppressed" in template_report(s)

    class Llm:
        def invoke(self, _):
            return type("R", (), {"content": "**3** findings; **2** suppressed."})()

    assert write_report(Llm(), s, []).endswith("suppressed.")  # 2 is in the facts, so it is accepted
    assert 2.0 in _numbers(_facts(s, []))


# Management routes ----------------------------------------------------------------------------------

def test_delete_is_admin_only(client):
    pool = FakePool()
    login(pool, role="reviewer")
    assert client.delete(f"/suppressions/{uuid4()}").status_code == 403
    login(pool, role="auditor")
    assert client.delete(f"/suppressions/{uuid4()}").status_code == 403
    assert not pool.calls


def test_delete_is_org_scoped_and_404_for_another_org(client):
    sid = uuid4()
    pool = FakePool(deleted=False)
    login(pool, role="admin")
    assert client.delete(f"/suppressions/{sid}").status_code == 404
    sql, params = pool.calls[0]
    assert "org_id = %s" in sql and params == (sid, ORG)
    pool.deleted = True
    assert client.delete(f"/suppressions/{sid}").status_code == 204


def test_list_is_org_scoped_and_open_to_reviewers_not_auditors(client):
    pool = FakePool()
    login(pool, role="reviewer")
    assert client.get("/suppressions").status_code == 200
    sql, params = pool.calls[0]
    assert "s.org_id = %s" in sql and "f.org_id = s.org_id" in sql and params == (ORG,)
    login(pool, role="auditor")
    assert client.get("/suppressions").status_code == 403


# Rule health ----------------------------------------------------------------------------------------

def test_rule_health_no_data_lists_the_catalogue_with_zeros(client):
    pool = FakePool(health=[])
    login(pool, role="auditor")
    body = client.get("/rules/health").json()
    assert body["days"] == 30 and body["excluded_bulk"] == 0
    assert {r["rule_id"] for r in body["rules"]} == set(RULES)
    assert all(r["flagged"] == 0 and r["precision"] is None for r in body["rules"])
    sql, params = pool.calls[0]
    assert "f.org_id = %s" in sql and params == (ORG, ORG, 30)


def test_rule_health_excludes_bulk_and_computes_precision(client):
    # SQL filters bulk out of confirmed/rejected; the fake returns what the query would.
    pool = FakePool(health=[
        {"rule_id": "duplicate_payment", "flagged": 10, "confirmed": 3, "rejected": 1, "pending": 2,
         "suppressed": 1, "excluded_bulk": 4},
        {"rule_id": "round_amount", "flagged": 5, "confirmed": 0, "rejected": 0, "pending": 0,
         "suppressed": 0, "excluded_bulk": 5},
    ])
    login(pool)
    body = client.get("/rules/health?days=7").json()
    assert body["days"] == 7 and body["excluded_bulk"] == 9 and "bulk" in body["note"]
    by = {r["rule_id"]: r for r in body["rules"]}
    assert by["duplicate_payment"]["precision"] == 0.75 and by["duplicate_payment"]["excluded_bulk"] == 4
    assert by["round_amount"]["precision"] is None  # only bulk decisions: no data
    assert body["rules"][0]["rule_id"] == "duplicate_payment"  # sorted by rejected volume
    sql, params = pool.calls[0]
    assert "is distinct from 'bulk'" in sql and "review_mode = 'bulk'" in sql and params == (ORG, ORG, 7)


def test_rule_health_rejects_a_bad_window(client):
    login(FakePool())
    assert client.get("/rules/health?days=0").status_code == 422
    assert client.get("/rules/health?days=9999").status_code == 422
