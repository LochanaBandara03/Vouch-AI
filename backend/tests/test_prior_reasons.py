"""Reviewer prior as reason text on findings: the pure attach_prior_reasons, the detector wrapper, the
PgStore loader's SQL, and model activation/deactivation keeping the prior line. Fakes only, no database."""
import copy
import os
import re
import sys
from pathlib import Path
from uuid import uuid4

os.environ.setdefault("DATABASE_URL", "postgresql://x")
os.environ.setdefault("SUPABASE_URL", "https://x.supabase.co")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "data_gen"))

import pytest  # noqa: E402
from generate import generate  # noqa: E402
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402

from app.agents.graph import attach_prior, build_graph  # noqa: E402
from app.services import risk_models  # noqa: E402
from app.services.store import PgStore  # noqa: E402
from app.triage.prior import PRIOR_REASON_PREFIX, CellPrior, attach_prior_reasons, prior_reason  # noqa: E402
from test_risk_models import FakeDB, ORG, OTHER  # noqa: E402
from test_workflow import FakeStore  # noqa: E402

BANNED = re.compile(r"likel|predict|flag", re.I)


def label(rule, match, status, mode="single"):
    return {"rule_id": rule, "match": match, "status": status, "review_mode": mode}


def finding(rule="duplicate_payment", match="same_amount", reasons=("amount is high",), **extra):
    return {"rule_id": rule, "evidence": {"match": match} if match else {}, "risk_score": 70.0,
            "severity": "high", "requires_review": True, "risk_reasons": list(reasons), **extra}


def nine_of_ten(rule="duplicate_payment", match="same_amount"):
    return [label(rule, match, "rejected")] * 9 + [label(rule, match, "approved")]


# --- pure function -------------------------------------------------------------------------------

def test_prior_line_appended_with_counts_and_nothing_else_changes():
    f = finding()
    before = copy.deepcopy(f)
    assert attach_prior_reasons([f], nine_of_ten()) == 1
    assert f["risk_reasons"] == ["amount is high", "reviewers rejected 9 of 10 similar findings reviewed one "
                                 "at a time (same rule and match: duplicate_payment, same_amount)"]
    assert {k: v for k, v in f.items() if k != "risk_reasons"} == {k: v for k, v in before.items() if k != "risk_reasons"}


def test_rule_without_match_names_the_rule_only():
    f = finding("segregation_of_duties", None)
    attach_prior_reasons([f], nine_of_ten("segregation_of_duties", None))
    assert f["risk_reasons"][-1].endswith("(same rule: segregation_of_duties)")


def test_needs_five_single_labels():
    four = [label("duplicate_payment", "same_amount", "rejected")] * 4
    f = finding()
    assert attach_prior_reasons([f], four) == 0 and f["risk_reasons"] == ["amount is high"]
    assert attach_prior_reasons([f], four + [label("duplicate_payment", "same_amount", "approved")]) == 1
    assert f["risk_reasons"][-1].startswith("reviewers rejected 4 of 5 ")


def test_bulk_and_null_mode_labels_are_ignored():
    rows = ([label("duplicate_payment", "same_amount", "rejected", "bulk")] * 20
            + [label("duplicate_payment", "same_amount", "rejected", None)] * 20
            + [label("duplicate_payment", "same_amount", "rejected")] * 4)
    f = finding()
    assert attach_prior_reasons([f], rows) == 0 and f["risk_reasons"] == ["amount is high"]


def test_other_cells_do_not_count():
    f = finding(match="same_invoice")
    assert attach_prior_reasons([f], nine_of_ten(match="same_amount")) == 0
    assert f["risk_reasons"] == ["amount is high"]


def test_no_labels_leaves_reasons_unchanged():
    fs = [finding(), finding("ghost_vendor", None, reasons=())]
    before = copy.deepcopy(fs)
    assert attach_prior_reasons(fs, []) == 0 and fs == before


def test_rerun_replaces_instead_of_duplicating():
    f = finding()
    attach_prior_reasons([f], nine_of_ten())
    attach_prior_reasons([f], nine_of_ten())
    assert sum(r.startswith(PRIOR_REASON_PREFIX) for r in f["risk_reasons"]) == 1
    attach_prior_reasons([f], nine_of_ten() + [label("duplicate_payment", "same_amount", "approved")])
    assert [r for r in f["risk_reasons"] if r.startswith(PRIOR_REASON_PREFIX)] == [
        f["risk_reasons"][-1]] and "9 of 11" in f["risk_reasons"][-1]


def test_suppressed_findings_keep_their_reasons():
    f = finding(suppressed=True, reasons=("amount is high", "reviewers rejected 1 of 5 stale"))
    assert attach_prior_reasons([f], nine_of_ten()) == 0
    assert f["risk_reasons"] == ["amount is high", "reviewers rejected 1 of 5 stale"]


def test_bad_label_row_leaves_every_reason_unchanged():
    fs = [finding(), finding()]
    before = copy.deepcopy(fs)
    with pytest.raises(KeyError):
        attach_prior_reasons(fs, nine_of_ten() + [{"status": "rejected", "review_mode": "single"}])
    assert fs == before


def test_wording_has_no_banned_words_and_states_counts():
    for match in ("same_amount", None):
        for r in (0, 3, 10):
            text = prior_reason(CellPrior("duplicate_payment", match, 10, r, 0.5, 0.5))
            assert not BANNED.search(text) and f"{r} of 10" in text and "%" not in text


# --- detector wrapper ----------------------------------------------------------------------------

class LabelStore:
    def __init__(self, rows=None, fail=False):
        self.rows, self.fail, self.orgs = rows or [], fail, []

    def reviewed_labels(self, org_id):
        self.orgs.append(org_id)
        if self.fail:
            raise RuntimeError("db down")
        return [r for r in self.rows if r.get("org_id", org_id) == org_id]


def test_wrapper_outcomes_and_org_scope():
    fs = [finding()]
    assert attach_prior(fs, object(), ORG) == "none"                       # store without the loader
    assert attach_prior(fs, LabelStore(), ORG) == "none" and fs[0]["risk_reasons"] == ["amount is high"]
    theirs = LabelStore([{**r, "org_id": OTHER} for r in nine_of_ten()])
    assert attach_prior(fs, theirs, ORG) == "none" and theirs.orgs == [ORG]  # another org's labels
    mine = LabelStore([{**r, "org_id": ORG} for r in nine_of_ten()])
    assert attach_prior(fs, mine, ORG) == "applied" and mine.orgs == [ORG]
    assert fs[0]["risk_reasons"][-1].startswith("reviewers rejected 9 of 10")


def test_wrapper_error_leaves_reasons_and_does_not_raise():
    fs = [finding()]
    assert attach_prior(fs, LabelStore(fail=True), ORG) == "failed, reasons unchanged: RuntimeError"
    assert fs[0]["risk_reasons"] == ["amount is high"]


def test_pgstore_loader_is_org_scoped():
    class Pool:
        def connection(self):
            return self

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params):
            self.call = (sql, params)
            return type("R", (), {"fetchall": lambda _self: []})()

    pool = Pool()
    assert PgStore(pool).reviewed_labels(ORG) == []
    sql, params = pool.call
    assert "where org_id = %s" in sql and params == (ORG,)
    assert "status in ('approved', 'rejected')" in sql and "review_mode" in sql


class DetailStore(FakeStore):
    def __init__(self, frames, labels=None, fail=False):
        super().__init__(frames)
        self.labels, self.fail, self.details = labels, fail, {}

    def add_step(self, run_id, org_id, agent, action, detail=None):
        super().add_step(run_id, org_id, agent, action, detail)
        self.details[(agent, action)] = detail

    def reviewed_labels(self, org_id):
        if self.fail:
            raise RuntimeError("db down")
        return self.labels or []


@pytest.fixture(scope="module")
def frames():
    return generate(pos=300, seed=7)[0]


def run(store):
    build_graph(store, InMemorySaver()).invoke(
        {"run_id": "r1", "dataset_id": "d1", "org_id": str(ORG), "scope": None}, {"configurable": {"thread_id": "r1"}})
    return store


def test_detector_records_the_prior_outcome_and_only_touches_reasons(frames):
    base = run(DetailStore(frames))
    assert base.details[("detector", "detect")]["prior"] == "none"
    target = base.findings[0]
    cell = (target["rule_id"], target["evidence"].get("match"))
    with_prior = run(DetailStore(frames, labels=nine_of_ten(*cell)))
    assert with_prior.details[("detector", "detect")]["prior"] == "applied"
    assert len(with_prior.findings) == len(base.findings)
    hit = 0
    for a, b in zip(base.findings, with_prior.findings):
        assert {k: v for k, v in a.items() if k != "risk_reasons"} == {k: v for k, v in b.items() if k != "risk_reasons"}
        if (a["rule_id"], a["evidence"].get("match")) == cell:
            hit += 1
            assert b["risk_reasons"][:-1] == a["risk_reasons"]
            assert b["risk_reasons"][-1].startswith("reviewers rejected 9 of 10")
        else:
            assert b["risk_reasons"] == a["risk_reasons"]
    assert hit >= 1

    broken = run(DetailStore(frames, fail=True))
    assert broken.details[("detector", "detect")]["prior"].startswith("failed")
    assert [f["risk_reasons"] for f in broken.findings] == [f["risk_reasons"] for f in base.findings]
    assert broken.status == "awaiting_review"                               # the audit carried on


# --- model activation and deactivation keep the prior line ---------------------------------------

def test_activate_and_deactivate_keep_the_prior_line():
    db = FakeDB()
    prior = "reviewers rejected 9 of 10 similar findings reviewed one at a time (same rule: ghost_vendor)"
    f = db.add_finding(ORG, features={"vendor_new": 1, "vendor_age_days": 10}, reasons=["amount is high", prior])
    mid = db.add_model(ORG)
    risk_models.activate(db, ORG, mid, uuid4())
    risk_models.activate(db, ORG, mid, uuid4())                             # twice: still one of each
    assert f["risk_reasons"][:2] == ["amount is high", prior]
    assert f["risk_reasons"].count(prior) == 1 and len(f["risk_reasons"]) == 3
    assert f["risk_reasons"][2].startswith(risk_models.MODEL_REASON_PREFIX)
    assert risk_models.deactivate(db, ORG) is True
    assert f["risk_reasons"] == ["amount is high", prior]
