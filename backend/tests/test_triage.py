"""Triage: risk score, features, reasons, reviewer prior and queue order. Fakes only, no database."""
import copy
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "data_gen"))

from generate import HARD_DEFAULTS, build  # noqa: E402

from app.agents.graph import attach_triage  # noqa: E402
from app.rules.financial import run_rules  # noqa: E402
from app.services.store import status_for  # noqa: E402
from app.triage.features import (  # noqa: E402
    build_features, duplicate_vendors, robust_z, sequential_vendors,
)
from app.triage.prior import prior_reason, reject_priors  # noqa: E402
from app.triage.queue import SEVERITY_RANK, order_queue, queue_key  # noqa: E402
from app.triage.reasons import reasons  # noqa: E402
from app.triage.score import components, risk_score, score_findings  # noqa: E402


@pytest.fixture(scope="module")
def hard():
    data = build(300, 7, negatives=HARD_DEFAULTS)
    return data.frames, run_rules(data.frames)


def small_frames(vendor_payments: int = 6, sequential: bool = False) -> dict[str, pd.DataFrame]:
    """One vendor paid `vendor_payments` times at about 1,000, then once at 9,000."""
    rows = [(f"P{n}", f"I{n}", "V1", 1000.0 + 10 * n, f"2025-03-{n + 1:02d} 10:00", "C1", "E1")
            for n in range(vendor_payments)]
    rows.append(("PBIG", "IBIG", "V1", 9000.0, "2025-04-20 10:00", "C1", "E1"))
    payments = pd.DataFrame(rows, columns=["payment_id", "invoice_id", "vendor_id", "amount", "paid_at",
                                           "created_by", "approved_by"])
    payments["paid_at"] = pd.to_datetime(payments["paid_at"])
    return {
        "payments": payments,
        "employees": pd.DataFrame([{"employee_id": "E1", "approval_limit": 10_000.0}]),
        "vendors": pd.DataFrame([{"vendor_id": "V1", "name": "Vendor 1 Ltd", "bank_account": "111",
                                  "created_at": pd.Timestamp("2025-03-01")}]),
        "invoices": pd.DataFrame([{"invoice_id": r[1], "invoice_number": f"{n if sequential else 7 * n:06d}",
                                   "vendor_id": "V1",
                                   "amount": r[3], "invoice_date": pd.Timestamp("2025-03-01")}
                                  for n, r in enumerate(rows)]),
    }


def finding(rule="approval_limit_breach", severity="high", pid="PBIG", amount=9000.0, **extra):
    return {"rule_id": rule, "severity": severity, "record_type": "payment", "record_id": pid,
            "evidence": {"payment_id": pid, "amount": amount, **extra}, "confidence": 1.0,
            "requires_review": severity == "high"}


# --- determinism and the rules-find principle ---------------------------------------------------

def test_scores_and_features_are_deterministic_and_ignore_row_order(hard):
    frames, findings = hard
    first = score_findings(findings, frames)
    again = score_findings(findings, frames)
    shuffled = {**frames, "payments": frames["payments"].sample(frac=1, random_state=3)}
    assert first == again == score_findings(findings, shuffled)
    assert all(0 <= s <= 100 for s in first[0])


def test_scoring_leaves_every_finding_field_unchanged(hard):
    """Rules find, agents reason: triage adds three keys and touches nothing the rule wrote."""
    frames, findings = hard
    before = copy.deepcopy(findings)
    score_findings(findings, frames)
    assert findings == before

    work = copy.deepcopy(findings)
    assert attach_triage(work, frames) == "scored"
    assert len(work) == len(before)
    for after, orig in zip(work, before):
        assert set(after) - set(orig) == {"risk_score", "risk_reasons", "triage_features"}
        assert {k: after[k] for k in orig} == orig
        assert status_for(after) == status_for(orig)


def test_triage_failure_keeps_every_finding_and_scores_zero(hard):
    _, findings = hard
    work = copy.deepcopy(findings)
    assert attach_triage(work, {}).startswith("failed")
    assert len(work) == len(findings) and all(f["risk_score"] == 0.0 for f in work)


def test_features_never_carry_ids_reviewer_or_dates(hard):
    frames, findings = hard
    for feats in build_features(findings[:20], frames):
        assert all(v is None or isinstance(v, (int, float)) for v in feats.values())
        named = [k for k in feats if not k.startswith(("rule=", "match="))]   # one-hots name rules, not records
        assert not any(word in k for k in named for word in ("review", "note", "record", "_id", "_at", "date"))


# --- robust z-score --------------------------------------------------------------------------------

def test_robust_z_values_and_history_minimum():
    assert robust_z(200, [100, 110, 120, 130]) is None                      # 4 < 5
    assert robust_z(200, [100, 110, 120, 130, 140]) == pytest.approx(80 / (1.4826 * 10), abs=1e-3)
    assert robust_z(200, [100, 100, 100, 100, 200]) == pytest.approx(100 / (1.2533 * 20), abs=1e-3)
    assert robust_z(100, [100] * 6) == 0.0
    assert robust_z(150, [100] * 6) is None
    assert robust_z(None, [1, 2, 3, 4, 5]) is None


def test_vendor_z_is_none_under_five_other_payments():
    f = finding()
    assert build_features([f], small_frames(4))[0]["vendor_z"] is None      # 4 others
    feats = build_features([f], small_frames(5))[0]                           # 5 others
    assert feats["vendor_z"] > 3.5 and feats["vendor_history"] == 5
    assert feats["vendor_median"] == 1020.0


# --- score components ----------------------------------------------------------------------------

def test_score_components_follow_the_roadmap_table():
    frames = small_frames(6)
    feats = build_features([finding()], frames)[0]
    parts = components(finding(), feats)
    assert parts["severity"] == 60 and parts["amount"] == 20                 # largest payment
    assert parts["vendor_new"] == 10                                          # created 50 days before
    assert risk_score(finding(), feats) == 90
    low = finding(rule="round_amount", severity="low", pid="P0", amount=1000.0)
    assert components(low, build_features([low], frames)[0])["severity"] == 15
    stat = {**finding(), "confidence": 0.5}
    assert components(stat, feats)["severity"] == 30                         # base x confidence
    capped = {"amount_pct": 1.0, "vendor_new": 1, "bank_change_30d": 1, "sequential_invoices": 1,
              "duplicate_vendor": 1}
    assert risk_score(finding(), capped) == 100


def test_vendor_signals_from_the_frames():
    assert sequential_vendors(small_frames(6, sequential=True)) == {"V1"}     # 000000..000006
    assert sequential_vendors(small_frames(6)) == set()                       # steps of 7
    assert sequential_vendors(small_frames(3, sequential=True)) == set()      # 4 invoices < 5
    vendors = pd.DataFrame([
        {"vendor_id": "V12", "name": "Vendor 12 Ltd", "bank_account": "1"},
        {"vendor_id": "V120", "name": "Vendor 120 Ltd", "bank_account": "2"},
        {"vendor_id": "V7", "name": "Acme, Inc.", "bank_account": "3"},
        {"vendor_id": "V8", "name": "ACME LLC", "bank_account": "4"},
        {"vendor_id": "V9", "name": "Other", "bank_account": "12-34"},
        {"vendor_id": "V10", "name": "Else", "bank_account": "1234"},
    ])
    assert duplicate_vendors({"vendors": vendors}) == {"V7", "V8", "V9", "V10"}


# --- reasons -------------------------------------------------------------------------------------

def test_reasons_come_from_features():
    feats = build_features([finding()], small_frames(6))[0]
    text = reasons(feats)
    assert any(r.startswith("amount is ") and "sigma above this vendor's median of 1,025.00" in r for r in text)
    assert "amount is 90% of the approver's limit of 10,000.00" in text
    assert "vendor was created 50 days before the payment" in text
    assert reasons({}) == []


# --- reviewer prior ------------------------------------------------------------------------------

def labelled(rule, match, status, mode="single"):
    return {"rule_id": rule, "evidence": {"match": match} if match else {}, "status": status, "review_mode": mode}


def test_prior_smoothing_values_and_bulk_rows_are_ignored():
    rows = ([labelled("duplicate_payment", "same_amount", "rejected")] * 5
            + [labelled("duplicate_payment", "same_amount", "approved")]
            + [labelled("segregation_of_duties", None, "rejected", "bulk")] * 20   # review-all: ignored
            + [labelled("segregation_of_duties", None, "rejected", None)]          # unknown mode: ignored
            + [labelled("ghost_vendor", None, "pending_review")])                  # undecided: ignored
    table = reject_priors(rows)
    assert (table.org_labels, table.org_rejected) == (6, 5)
    assert table.org_rate == pytest.approx(6 / 8)                              # (5 + 1) / (6 + 2)
    cell = table.get("duplicate_payment", "same_amount")
    assert cell.rate == pytest.approx((5 + 2 * 0.75) / (6 + 2))                # 0.8125
    assert cell.shown
    assert prior_reason(cell) == ("reviewers rejected 5 of 6 similar findings reviewed one at a time "
                                  "(same rule and match: duplicate_payment, same_amount)")
    empty = table.get("segregation_of_duties")
    assert (empty.labels, empty.rate, empty.shown) == (0, 0.75, False)
    assert prior_reason(empty) is None


def test_prior_with_no_labels_is_a_coin_and_shows_nothing():
    table = reject_priors([])
    assert table.org_rate == 0.5 and table.cells == {}
    four = reject_priors([labelled("ghost_vendor", None, "rejected")] * 4)
    assert not four.get("ghost_vendor").shown


# --- queue order ---------------------------------------------------------------------------------

def test_queue_without_scores_or_labels_keeps_the_severity_order():
    rows = [{"run_id": r, "record_id": rec, "rule_id": rule, "severity": sev}
            for r, rec, rule, sev in [("b", "P2", "x", "low"), ("a", "P9", "x", "high"), ("a", "P1", "x", "medium"),
                                      ("b", "P1", "x", "high"), ("a", "P3", "y", "high"), ("a", "P3", "x", "high")]]
    fallback = sorted(rows, key=lambda f: (SEVERITY_RANK[f["severity"]], f["run_id"], f["record_id"], f["rule_id"]))
    assert order_queue(rows) == fallback
    assert order_queue([{**r, "risk_score": 0.0} for r in rows]) == [{**r, "risk_score": 0.0} for r in fallback]
    assert reject_priors([]).cells == {}                                      # no labels, nothing to apply


def test_queue_orders_by_score_then_severity():
    a = {"run_id": "r", "record_id": "P1", "rule_id": "x", "severity": "low", "risk_score": 70.0}
    b = {"run_id": "r", "record_id": "P2", "rule_id": "x", "severity": "high", "risk_score": 65.0}
    c = {"run_id": "r", "record_id": "P0", "rule_id": "x", "severity": "medium", "risk_score": 65.0}
    assert order_queue([b, c, a]) == [a, b, c]
    assert queue_key(a) < queue_key(b) < queue_key(c)
