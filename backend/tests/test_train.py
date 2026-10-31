"""Triage model training, scoring and model queue order. Fakes only, no database."""
import copy
import json
import math
import random
from datetime import datetime, timedelta, timezone

import pytest

from app.triage.model import derive, feature_names, load, model_reasons, vectorize
from app.triage.queue import order_queue, order_queue_model, queue_key
from app.triage.train import MIN_LABELS, MIN_MINORITY, _evaluate, readiness, train, usable_labels

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
RULES = ("duplicate_payment", "ghost_vendor", "approval_limit_breach")


def row(i, status, rule="duplicate_payment", mode="single", when=None, run="run1", rng=None, **extra):
    """One reviewed finding. Approved rows have larger vendor z-scores, so there is something to learn;
    risk_score is random, so the fixed order knows nothing."""
    rng = rng or random.Random(i)
    z = rng.gauss(5.0 if status == "approved" else 0.5, 1.5)
    feats = {f"rule={r}": int(r == rule) for r in RULES}
    feats.update(vendor_z=round(z, 3), vendor_median=1000.0, amount_pct=round(rng.random(), 4),
                 limit_ratio=round(rng.uniform(0.2, 1.5), 4), approval_limit=10_000.0,
                 approver_z=None, same_amount_before=0, vendor_new=0)
    return {"rule_id": rule, "record_id": f"P{i:05d}", "run_id": run, "severity": "high",
            "evidence": {"payment_id": f"P{i:05d}", "amount": 1000.0 + i},
            "triage_features": feats, "status": status, "review_mode": mode,
            "reviewed_at": when or T0 + timedelta(hours=i), "risk_score": round(rng.uniform(40, 100), 2), **extra}


def dataset(n=300, n_rejected=60, rules=RULES, seed=0):
    rng = random.Random(seed)
    rejected = set(rng.sample(range(n), n_rejected))
    return [row(i, "rejected" if i in rejected else "approved", rule=rules[i % len(rules)], rng=rng)
            for i in range(n)]


# --- readiness gate --------------------------------------------------------------------------------

def test_readiness_gate_counts_and_shortfalls():
    short = readiness(dataset(n=MIN_LABELS - 1, n_rejected=40))
    assert not short["ready"] and short["needed"] == {"labels": 1, "minority": 0, "rules": 0}
    assert "needs 1 more usable labels (has 199 of 200)" in short["message"]

    few = readiness(dataset(n=MIN_LABELS, n_rejected=MIN_MINORITY - 1))
    assert few["needed"] == {"labels": 0, "minority": 1, "rules": 0}
    assert few["minority_class"] == "rejected" and "needs 1 more rejected labels (has 29 of 30)" in few["message"]

    rows = dataset(n=MIN_LABELS, n_rejected=0)
    for r in rows[:MIN_MINORITY]:
        r.update(status="rejected", rule_id="ghost_vendor")
    one_rule = readiness(rows)
    assert one_rule["needed"] == {"labels": 0, "minority": 0, "rules": 1}
    assert one_rule["minority_rules"] == ["ghost_vendor"]

    ok = readiness(dataset(n=MIN_LABELS, n_rejected=MIN_MINORITY))
    assert ok["ready"] and ok["n_labels"] == 200 and ok["n_rejected"] == 30 and ok["message"].startswith("Ready")


def test_minority_can_be_approved():
    ready = readiness(dataset(n=250, n_rejected=220))
    assert ready["minority_class"] == "approved" and ready["n_minority"] == 30 and ready["ready"]


def test_bulk_null_undecided_and_featureless_rows_are_excluded():
    base = dataset(n=210, n_rejected=40)
    noise = ([row(1000 + i, "rejected", mode="bulk") for i in range(50)]
             + [row(2000 + i, "rejected", mode=None) for i in range(30)]
             + [row(3000 + i, "pending_review") for i in range(5)]
             + [row(4000 + i, "approved", triage_features={}) for i in range(4)]
             + [row(5000 + i, "approved", reviewed_at=None) for i in range(3)])
    with_noise = readiness(base + noise)
    clean = readiness(base)
    assert (with_noise["n_labels"], with_noise["n_rejected"]) == (clean["n_labels"], clean["n_rejected"]) == (210, 40)
    assert with_noise["excluded"] == {"not_single": 80, "undecided": 5, "no_reviewed_at": 3, "no_features": 4,
                                      "duplicates": 0}
    a, b = train(base + noise), train(base)
    assert a["artifact"] == b["artifact"] and a["metrics"] == b["metrics"]


def test_dedup_keeps_the_latest_decision_across_reruns():
    first = row(1, "approved", run="run-a", when=T0)
    again = {**copy.deepcopy(first), "run_id": "run-b", "status": "rejected", "reviewed_at": T0 + timedelta(days=3)}
    other_evidence = {**copy.deepcopy(first), "run_id": "run-c", "evidence": {"payment_id": "P00001", "amount": 5.0}}
    rows, dropped = usable_labels([again, first, other_evidence])
    assert dropped["duplicates"] == 1 and len(rows) == 2
    kept = next(r for r in rows if r["evidence"] == first["evidence"])
    assert kept["status"] == "rejected" and kept["run_id"] == "run-b"


def test_no_training_label_after_train_until():
    labels = dataset()
    result = train(labels)
    until = datetime.fromisoformat(result["train_until"])
    rows, _ = usable_labels(labels)
    n_before = sum(r["_when"] <= until for r in rows)
    assert result["artifact"]["n_train"] == result["metrics"]["train"]["labels"] == n_before
    assert result["artifact"]["n_test"] == len(rows) - n_before > 0

    cut = T0 + timedelta(hours=250)
    split = train(labels, split_at=cut)
    assert datetime.fromisoformat(split["train_until"]) < cut
    assert split["metrics"]["train"]["labels"] == 250


def test_rows_sharing_the_cutoff_timestamp_stay_together():
    labels = dataset()
    same = T0 + timedelta(hours=205)
    for r in labels[205:215]:
        r["reviewed_at"] = same                                 # the 70% cut (index 210) lands inside
    result = train(labels)
    assert datetime.fromisoformat(result["train_until"]) == same
    assert result["artifact"]["n_train"] == 215


def test_training_is_deterministic_and_ignores_input_order():
    labels = dataset()
    a = train(labels)
    shuffled = labels[:]
    random.Random(5).shuffle(shuffled)
    b = train(copy.deepcopy(shuffled))
    assert a["trained"] and a["artifact"] == b["artifact"] and a["metrics"] == b["metrics"]


def test_training_does_not_modify_the_input():
    labels = dataset()
    before = copy.deepcopy(labels)
    train(labels)
    readiness(labels)
    assert labels == before


def test_not_trained_path_says_what_is_missing():
    result = train(dataset(n=120, n_rejected=10))
    assert result["trained"] is False and result["artifact"] is None and result["train_until"] is None
    assert result["n_labels"] == 120 and result["n_rejected"] == 10
    assert "needs 80 more usable labels" in result["reason"]
    assert "needs 20 more rejected labels" in result["reason"]


# --- artifact, scoring and contributions -----------------------------------------------------------

def test_artifact_round_trips_through_json_and_scores_identically():
    result = train(dataset())
    art = result["artifact"]
    text = json.dumps(art)
    assert json.loads(text) == art
    direct, from_text = load(art), load(text)
    assert set(art) >= {"feature_set", "feature_names", "means", "scales", "coefficients", "intercept",
                        "beats_baseline", "train_until"}
    for r in dataset(n=50, n_rejected=10, seed=9):
        assert direct.score(r["triage_features"]) == from_text.score(r["triage_features"])


def test_contributions_sum_to_logit_minus_intercept():
    model = load(train(dataset())["artifact"])
    for r in dataset(n=40, n_rejected=10, seed=3):
        f = r["triage_features"]
        total = sum(model.contributions(f).values())
        assert total == pytest.approx(model.logit(f) - model.intercept, abs=1e-12)
        assert model.score(f) == pytest.approx(1 / (1 + math.exp(-model.logit(f))))


def test_model_learns_the_planted_signal_and_beats_the_random_baseline():
    result = train(dataset())
    model = load(result["artifact"])
    coef = dict(zip(model.feature_names, model.coefficients))
    assert coef["vendor_z"] > 0
    assert result["metrics"]["beats_baseline"] and result["artifact"]["beats_baseline"]


def test_scoring_and_reasons_do_not_modify_the_finding():
    model = load(train(dataset())["artifact"])
    finding = row(7, "approved", status_note="x")
    finding["status"] = "pending_review"
    before = copy.deepcopy(finding)
    model.score_finding(finding)
    model.score(finding["triage_features"])
    model.contributions(finding["triage_features"])
    model_reasons(model, finding["triage_features"])
    assert finding == before
    assert model.score_finding({**finding, "triage_features": {}}) is None


def test_reasons_use_ranked_wording_only():
    model = load(train(dataset())["artifact"])
    feats = {**row(3, "approved")["triage_features"], "vendor_z": 9.2}
    text = model_reasons(model, feats)
    assert text and text[0] == "ranked higher because amount is 9.2 sigma above this vendor's median of 1,000.00"
    for r in dataset(n=60, n_rejected=20, seed=4):
        for line in model_reasons(model, r["triage_features"]):
            assert line.startswith("ranked higher because ")
            assert not any(w in line.lower() for w in ("likely", "reject", "flag", "predict", "confirm"))


def test_vectorize_handles_missing_values_and_unknown_columns():
    names = feature_names()
    d = derive({"vendor_z": None, "limit_ratio": 9.0, "rule=ghost_vendor": 1})
    assert d["vendor_z"] == 0.0 and d["vendor_z_missing"] == 1.0
    assert d["limit_ratio"] == 5.0 and d["limit_ratio_missing"] == 0.0       # clipped
    assert vectorize({}, ["no_such_column"]) == [0.0]
    assert len(vectorize({}, names)) == len(names) and len(set(names)) == len(names)


def test_load_rejects_a_wrong_artifact():
    art = train(dataset())["artifact"]
    for bad in ({**art, "kind": "other"}, {**art, "feature_set": "v0"}, {**art, "means": art["means"][:-1]}):
        with pytest.raises(ValueError):
            load(bad)


# --- beats_baseline rule ---------------------------------------------------------------------------

def _ranked(statuses, p):
    """Test rows whose fixed (risk_score) order is the list order; p is the model's p_confirm."""
    return [{"run_id": "r", "record_id": f"P{i:03d}", "rule_id": "x", "severity": "high",
             "risk_score": float(1000 - i), "status": s, "p_confirm": q} for i, (s, q) in enumerate(zip(statuses, p))]


def _perfect(statuses):
    """The model puts every approved row first."""
    return _ranked(statuses, [0.9 if s == "approved" else 0.1 for s in statuses])


def test_beats_baseline_passes_when_every_gate_holds():
    m = _evaluate(_perfect(["rejected"] * 10 + ["approved"] * 30))
    assert (m["wins"], m["losses"]) == (3, 0)
    assert m["average_precision"]["model"] - m["average_precision"]["baseline"] >= 0.02
    assert m["beats_baseline"] and m["beats_baseline_reason"].startswith("average precision")
    # wins at 5 and 10, ties at 20 still counts
    statuses = ["rejected"] * 10 + ["approved"] * 20
    p = [0.5] * 30
    p[10:20] = [0.9] * 10
    tie = _evaluate(_ranked(statuses, p))
    assert (tie["wins"], tie["losses"]) == (2, 0) and tie["beats_baseline"]


def test_gate_a_too_few_test_labels():
    """A perfect reordering of 20 rows passed the old rule; 20 < 30 now fails."""
    m = _evaluate(_perfect(["rejected"] * 10 + ["approved"] * 10))
    assert (m["wins"], m["losses"]) == (2, 0)
    assert not m["beats_baseline"]
    assert m["beats_baseline_reason"] == "test part has only 20 labels, need 30"


def test_gate_a_too_few_minority_labels():
    """Noise shape from the harness: few rejects, all at the top of the fixed order. The model moving
    them down wins every k (it passed the old rule) but 5 rejects is too few to tell."""
    m = _evaluate(_perfect(["rejected"] * 5 + ["approved"] * 45))
    assert (m["wins"], m["losses"]) == (3, 0) and not m["beats_baseline"]
    assert m["beats_baseline_reason"] == "test part has only 5 rejected labels, need 10"
    flipped = _evaluate(_perfect(["approved"] * 4 + ["rejected"] * 40))
    assert flipped["beats_baseline_reason"] == "test part has only 4 approved labels, need 10"


def test_gate_b_average_precision_gain_too_small():
    """Two rejects at the top of the fixed order moved just below rank 20: precision at k wins on all
    three k (the old rule passed), but over 300 rows the AP gain is only about 0.016."""
    statuses = ["rejected"] * 2 + ["approved"] * 268 + ["rejected"] * 30
    p = [0.9] * 22 + [0.4] * 278
    p[0] = p[1] = 0.45
    m = _evaluate(_ranked(statuses, p))
    gain = m["average_precision"]["model"] - m["average_precision"]["baseline"]
    assert (m["wins"], m["losses"]) == (3, 0) and 0 < gain < 0.02
    assert not m["beats_baseline"] and "need +0.02" in m["beats_baseline_reason"]


def test_gate_c_precision_at_k_must_not_lose():
    """A large AP gain does not pass when the model is worse at the very top."""
    statuses = ["approved"] * 5 + ["rejected"] * 20 + ["approved"] * 35
    p = [0.9] * 60
    p[5] = 0.95                                            # one reject to the top, the rest after the approved
    for i in range(6, 25):
        p[i] = 0.1
    m = _evaluate(_ranked(statuses, p))
    assert m["average_precision"]["model"] - m["average_precision"]["baseline"] >= 0.02
    assert m["losses"] >= 1 and not m["beats_baseline"]
    assert m["beats_baseline_reason"].startswith("precision at k better on")
    same = _evaluate(_ranked(statuses, [1 - i / 100 for i in range(60)]))   # the fixed order itself
    assert same["wins"] == 0 and not same["beats_baseline"]


def test_train_reports_the_gate_reason():
    m = train(dataset())["metrics"]
    assert isinstance(m["beats_baseline_reason"], str) and m["beats_baseline_reason"]
    small = train(dataset(), split_at=T0 + timedelta(hours=290))["metrics"]   # 10 test labels
    assert not small["beats_baseline"] and small["beats_baseline_reason"].startswith("test part has only 10 labels")


# --- queue order with a model ----------------------------------------------------------------------

def test_model_queue_orders_by_p_confirm_then_the_fixed_key():
    a = {"run_id": "r", "record_id": "P1", "rule_id": "x", "severity": "low", "risk_score": 10.0, "p_confirm": 0.9}
    b = {"run_id": "r", "record_id": "P2", "rule_id": "x", "severity": "high", "risk_score": 90.0, "p_confirm": 0.4}
    c = {"run_id": "r", "record_id": "P3", "rule_id": "x", "severity": "high", "risk_score": 80.0, "p_confirm": 0.4}
    d = {"run_id": "r", "record_id": "P4", "rule_id": "x", "severity": "high", "risk_score": 99.0, "p_confirm": None}
    e = {"run_id": "r", "record_id": "P5", "rule_id": "x", "severity": "high", "risk_score": 50.0}
    assert order_queue_model([e, d, c, b, a]) == [a, b, c, d, e]
    assert order_queue([e, d, c, b, a]) == sorted([a, b, c, d, e], key=queue_key) == [d, b, c, e, a]
    no_model = [{k: v for k, v in f.items() if k != "p_confirm"} for f in (a, b, c, d, e)]
    assert order_queue_model(no_model) == order_queue(no_model)        # no p_confirm: the fixed order
