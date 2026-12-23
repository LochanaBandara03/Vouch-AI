"""Train the triage model from reviewer decisions. Pure: the caller supplies the labelled rows and
saves the result; this module never touches the database.

Input rows are reviewed findings with keys rule_id, record_id, run_id, evidence, triage_features,
status, review_mode, reviewed_at, and for the baseline comparison risk_score and severity.

Which labels count
  Only review_mode 'single' with status 'approved' or 'rejected'. 'bulk' (review-all) and null
  (reviewed before the column existed, so bulk cannot be ruled out) are excluded, as are rows with
  no reviewed_at or no triage_features (scored before migration 006, or triage failed).
  The same finding re-detected in a re-uploaded run (same rule_id, record_id and evidence) is one
  label: the latest decision wins.

Readiness gate
  200 usable labels, 30 of the less common decision, and that decision seen in 2 or more rules.

Split
  By reviewed_at: the earlier part trains, the later part tests. After deduplication each finding
  is one row, so a duplicate group cannot sit on both sides; rows that share the cut-off timestamp
  all go to training. The model that is tested is the model that is saved, so train_until is the
  last reviewed_at it saw.

Result
  Saved inactive. An admin activates it after reading the metrics. `beats_baseline` is true only
  when all hold on the test part, compared with the fixed risk_score order:
    (a) at least 30 test labels, at least 10 of them the rarer decision
    (b) average precision higher by at least 0.02
    (c) precision at k strictly higher for at least two of k = 5, 10, 20 and lower for none
  metrics.beats_baseline_reason says which gate failed (or why it passed). Precision at k alone
  passed on pure reviewer noise in the harness: at a 5% reject rate one swap in the top 5 decides it.
  The model orders the queue only (see queue.order_queue_model).
"""
from __future__ import annotations

import json
from typing import Iterable, Mapping

import numpy as np
import pandas as pd

from app.triage import gbm
from app.triage.model import ARTIFACT_KIND, FEATURE_SET, feature_names, load, vectorize
from app.triage.queue import order_queue, order_queue_model

MIN_LABELS = 200
MIN_MINORITY = 30
MIN_MINORITY_RULES = 2
TEST_FRACTION = 0.3
KS = (5, 10, 20)
MIN_TEST_LABELS = 30     # beats_baseline gates on the held-out part
MIN_TEST_MINORITY = 10
MIN_AP_GAIN = 0.02
DECISIONS = ("approved", "rejected")


# --- usable labels ---------------------------------------------------------------------------------

def _when(value) -> pd.Timestamp | None:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    ts = pd.Timestamp(value)
    if pd.isna(ts):
        return None
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def _identity(row: Mapping) -> tuple[str, str, str]:
    evidence = json.dumps(row.get("evidence") or {}, sort_keys=True, default=str)
    return str(row["rule_id"]), str(row["record_id"]), evidence


def _sort_key(row: Mapping) -> tuple:
    return (row["_when"], str(row.get("run_id") or ""), str(row["record_id"]), str(row["rule_id"]),
            json.dumps(row.get("evidence") or {}, sort_keys=True, default=str))


def usable_labels(labels: Iterable[Mapping]) -> tuple[list[dict], dict[str, int]]:
    """Filtered, deduplicated labels in time order (each a shallow copy with `_when`), plus counts of
    what was dropped and why. Input rows are not modified."""
    dropped = {"not_single": 0, "undecided": 0, "no_reviewed_at": 0, "no_features": 0, "duplicates": 0}
    latest: dict[tuple, dict] = {}
    for row in labels:
        if row.get("review_mode") != "single":
            dropped["not_single"] += 1
            continue
        if row.get("status") not in DECISIONS:
            dropped["undecided"] += 1
            continue
        when = _when(row.get("reviewed_at"))
        if when is None:
            dropped["no_reviewed_at"] += 1
            continue
        if not row.get("triage_features"):
            dropped["no_features"] += 1
            continue
        item = {**row, "_when": when}
        key = _identity(row)
        if key in latest:
            dropped["duplicates"] += 1
            if _sort_key(item) <= _sort_key(latest[key]):
                continue
        latest[key] = item
    return sorted(latest.values(), key=_sort_key), dropped


# --- readiness -------------------------------------------------------------------------------------

def _readiness(rows: list[dict], dropped: dict[str, int]) -> dict:
    n = len(rows)
    n_rej = sum(r["status"] == "rejected" for r in rows)
    n_app = n - n_rej
    minority = "rejected" if n_rej <= n_app else "approved"
    n_min = min(n_rej, n_app)
    rules = sorted({r["rule_id"] for r in rows if r["status"] == minority})
    need = {"labels": max(0, MIN_LABELS - n), "minority": max(0, MIN_MINORITY - n_min),
            "rules": max(0, MIN_MINORITY_RULES - len(rules))}
    ready = not any(need.values())
    if ready:
        message = (f"Ready to train: {n} usable labels ({n_app} approved, {n_rej} rejected); "
                   f"{minority} labels cover {len(rules)} rules.")
    else:
        parts = []
        if need["labels"]:
            parts.append(f"needs {need['labels']} more usable labels (has {n} of {MIN_LABELS})")
        if need["minority"]:
            parts.append(f"needs {need['minority']} more {minority} labels (has {n_min} of {MIN_MINORITY})")
        if need["rules"]:
            parts.append(f"needs {minority} labels in {need['rules']} more rule{'s' if need['rules'] != 1 else ''} "
                         f"(has {len(rules)} of {MIN_MINORITY_RULES})")
        message = ("Not ready to train: " + "; ".join(parts) + ". Usable labels are findings reviewed one at a "
                   "time and approved or rejected; review-all decisions do not count.")
    return {"ready": ready, "n_labels": n, "n_approved": n_app, "n_rejected": n_rej,
            "minority_class": minority, "n_minority": n_min, "minority_rules": rules,
            "needed": need, "excluded": dict(dropped), "message": message}


def readiness(labels: Iterable[Mapping]) -> dict:
    """Readiness for the status panel: counts after filtering and deduplication, what is still
    needed, and a plain message."""
    return _readiness(*usable_labels(labels))


# --- metrics ---------------------------------------------------------------------------------------

def _precision_at(ordered: list[Mapping], k: int) -> float | None:
    if not ordered:
        return None
    top = ordered[:k]
    return sum(r["status"] == "approved" for r in top) / len(top)


def _average_precision(ordered: list[Mapping]) -> float | None:
    hits, total = 0, 0.0
    for n, row in enumerate(ordered, 1):
        if row["status"] == "approved":
            hits += 1
            total += hits / n
    return total / hits if hits else None


def _gate(n: int, n_app: int, ap_model, ap_base, wins: int, losses: int) -> tuple[bool, str]:
    """beats_baseline needs every gate, checked in this order; the reason names the first that fails."""
    n_rej = n - n_app
    minority, n_min = ("rejected", n_rej) if n_rej <= n_app else ("approved", n_app)
    if n < MIN_TEST_LABELS:
        return False, f"test part has only {n} labels, need {MIN_TEST_LABELS}"
    if n_min < MIN_TEST_MINORITY:
        return False, f"test part has only {n_min} {minority} labels, need {MIN_TEST_MINORITY}"
    if ap_model is None or ap_base is None:
        return False, "average precision is undefined on the test part"
    gain = ap_model - ap_base
    if gain < MIN_AP_GAIN:
        return False, (f"average precision {ap_model:.3f} vs fixed order {ap_base:.3f}: gain {gain:+.3f}, "
                       f"need +{MIN_AP_GAIN:.2f}")
    if wins < 2 or losses > 0:
        return False, (f"precision at k better on {wins} and worse on {losses} of k = "
                       f"{', '.join(map(str, KS))}; need 2 better and none worse")
    return True, (f"average precision {ap_model:.3f} vs {ap_base:.3f} (gain {gain:+.3f}); precision at k "
                  f"better on {wins} of {len(KS)}, worse on none")


def _evaluate(test: list[dict]) -> dict:
    baseline = order_queue(test)
    model = order_queue_model(test)
    pak = {str(k): {"model": _precision_at(model, k), "baseline": _precision_at(baseline, k)} for k in KS}
    wins = sum(v["model"] is not None and v["model"] > v["baseline"] for v in pak.values())
    losses = sum(v["model"] is not None and v["model"] < v["baseline"] for v in pak.values())
    n_app = sum(r["status"] == "approved" for r in test)
    ap = {"model": _average_precision(model), "baseline": _average_precision(baseline)}
    beats, why = _gate(len(test), n_app, ap["model"], ap["baseline"], wins, losses)
    return {
        "precision_at_k": pak,
        "average_precision": ap,
        "wins": wins, "losses": losses,
        "beats_baseline": beats,
        "beats_baseline_reason": why,
        "approved_rate": n_app / len(test) if test else None,
    }


def _counts(rows: list[dict]) -> dict:
    return {"labels": len(rows), "approved": sum(r["status"] == "approved" for r in rows),
            "rejected": sum(r["status"] == "rejected" for r in rows),
            "rules": sorted({r["rule_id"] for r in rows})}


# --- training --------------------------------------------------------------------------------------

def _split(rows: list[dict], test_fraction: float, split_at) -> int:
    if split_at is not None:
        cut_at = _when(split_at)
        return sum(r["_when"] < cut_at for r in rows)
    n = len(rows)
    cut = n - max(1, round(n * test_fraction))
    while 0 < cut < n and rows[cut]["_when"] == rows[cut - 1]["_when"]:
        cut += 1                                     # a shared timestamp stays on the training side
    return cut


def _not_trained(reason: str, ready: dict) -> dict:
    return {"trained": False, "reason": reason, "artifact": None, "metrics": None,
            "n_labels": ready["n_labels"], "n_rejected": ready["n_rejected"], "train_until": None,
            "readiness": ready}


ENGINES_ALL = ("logreg",) + gbm.ENGINES


def _fit_logistic(X: np.ndarray, y: np.ndarray, names: list[str]) -> dict:
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    scaler = StandardScaler().fit(X)
    clf = LogisticRegression(class_weight="balanced", random_state=0, max_iter=1000)
    clf.fit(scaler.transform(X), y)
    return {
        "kind": ARTIFACT_KIND,
        "feature_names": names,
        "means": [float(v) for v in scaler.mean_],
        "scales": [float(v) for v in scaler.scale_],
        "coefficients": [float(v) for v in clf.coef_[0]],
        "intercept": float(clf.intercept_[0]),
    }


def train(labels: Iterable[Mapping], *, test_fraction: float = TEST_FRACTION, split_at=None,
          engine: str = "logreg", params: Mapping | None = None) -> dict:
    """Train on the earlier labels, test on the later ones. Returns
    {trained, reason, artifact, metrics, n_labels, n_rejected, train_until, readiness}.
    `split_at` (a timestamp) overrides `test_fraction`: labels reviewed before it train.
    `engine` is 'logreg' (default), 'xgboost' or 'lightgbm'. `params` override that engine's
    DEFAULT_PARAMS (the notebook passes its tuned values here). The input rows are not modified."""
    if engine not in ENGINES_ALL:
        raise ValueError(f"engine must be one of {ENGINES_ALL}, got {engine!r}")
    rows, dropped = usable_labels(labels)
    ready = _readiness(rows, dropped)
    if not ready["ready"]:
        return _not_trained(ready["message"], ready)

    cut = _split(rows, test_fraction, split_at)
    train_rows, test_rows = rows[:cut], rows[cut:]
    if not test_rows:
        return _not_trained("No labels fall after the split, so the model cannot be tested.", ready)
    if len({r["status"] for r in train_rows}) < 2:
        return _not_trained("The training part has only one decision (all approved or all rejected).", ready)

    names = feature_names()
    X = np.array([vectorize(r["triage_features"], names) for r in train_rows], dtype=float)
    y = np.array([1 if r["status"] == "approved" else 0 for r in train_rows])
    train_until = train_rows[-1]["_when"].isoformat()
    if engine == "logreg":
        artifact = _fit_logistic(X, y, names)
    else:
        est = gbm.fit(engine, X, y, names, params)
        artifact = gbm.artifact_fields(engine, est, names, params)
    artifact.update({
        "feature_set": FEATURE_SET,
        "target": "1 = approved (confirmed), 0 = rejected",
        "use": "orders the review queue only",
        "train_until": train_until,
        "n_train": len(train_rows),
        "n_test": len(test_rows),
        "beats_baseline": False,
    })
    model = load(artifact)
    probs = model.scores([r["triage_features"] for r in test_rows])
    scored = [{**r, "p_confirm": p} for r, p in zip(test_rows, probs)]
    metrics = {"engine": engine, "train": _counts(train_rows), "test": _counts(test_rows), **_evaluate(scored)}
    artifact["beats_baseline"] = metrics["beats_baseline"]
    return {"trained": True, "reason": None, "artifact": artifact, "metrics": metrics,
            "n_labels": ready["n_labels"], "n_rejected": ready["n_rejected"], "train_until": train_until,
            "readiness": ready}
