"""Synthetic triage dataset: reviewer decisions on findings, in the triage-v1 feature format.

Each row is one finding a reviewer has approved (confirmed) or rejected, with the features the app
saves in findings.triage_features. to_labels() turns rows into the dicts train() reads, so the
notebook and the app use one definition of the features.

The decisions come from a hidden reviewer rule (REVIEWER_LOGIT below): it has interactions and
thresholds, so a tree model can find patterns a linear model cannot. Then 5% of decisions are
flipped, as a noisy reviewer would. The rule is written by hand, so these labels test whether the
methods can learn a pattern. They say nothing about accuracy on real audit decisions.

Needs the backend on sys.path (the rules and feature definitions are imported from app).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from app.rules.financial import DUPLICATE_MATCHES, RULES

FLIP_RATE = 0.05
START = pd.Timestamp("2025-01-01", tz="UTC")
DAYS = 365

# How often each rule fires (relative weights).
RULE_WEIGHT = {"invoice_po_mismatch": 1.4, "unrecorded_payment": 1.4, "employee_vendor_match": 0.4,
               "ghost_vendor": 0.6, "split_payment": 0.7, "segregation_of_duties": 0.8}

# The hidden reviewer's log-odds of confirming a finding, by rule (0 when not listed).
REVIEWER_LOGIT = {"ghost_vendor": 1.0, "employee_vendor_match": 1.2, "duplicate_payment": 0.8,
                  "approval_limit_breach": 0.7, "bank_change_before_payment": 0.8,
                  "segregation_of_duties": 0.6, "split_payment": 0.5, "round_amount": -1.0,
                  "off_hours_posting": -0.8, "payment_outlier": -0.2}
INTERCEPT = 1.2       # tuned so about 79% of decisions are confirmations, 21% rejections


def _sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-z))


def generate(n: int = 100_000, seed: int = 42) -> pd.DataFrame:
    """n finding decisions, sorted by reviewed_at. One row per finding; columns are the raw features
    plus record_id, run_id, rule_id, severity, reviewed_at, status (approved or rejected)."""
    rng = np.random.default_rng(seed)
    rules = list(RULES)
    w = np.array([RULE_WEIGHT.get(r, 1.0) for r in rules])
    rule = np.array(rules)[rng.choice(len(rules), size=n, p=w / w.sum())]
    severity = np.array([RULES[r].severity for r in rule])

    match = np.where(rule == "duplicate_payment", rng.choice(DUPLICATE_MATCHES, size=n), None)

    amount = np.exp(rng.normal(8.0, 1.3, n))
    log_amount = np.round(np.log1p(amount), 4)
    amount_pct = np.round(pd.Series(amount).rank(pct=True).to_numpy(), 4)

    vendor_new = rng.random(n) < 0.07
    bank_change_30d = rng.random(n) < np.where(vendor_new, 0.15, 0.03)
    sequential = rng.random(n) < 0.02
    duplicate_vendor = rng.random(n) < 0.02

    vendor_z = np.round(rng.normal(0, 1.2, n), 3)
    vendor_z[rng.random(n) < 0.12] = np.nan                  # too little vendor history
    approver_z = np.round(rng.normal(0, 1, n), 3)
    approver_z[rng.random(n) < 0.10] = np.nan
    limit_ratio = np.round(np.exp(rng.normal(-0.6, 0.6, n)), 4)
    limit_ratio[rng.random(n) < 0.08] = np.nan               # no approval limit recorded

    same_amount_before = rng.poisson(0.3, n)
    other_rules = np.minimum(rng.poisson(0.4, n), 10)
    other_rules_same_payment = np.minimum(other_rules, rng.poisson(0.2, n))

    # The hidden reviewer: rule, amount, vendor and approver history, approval-limit breach,
    # interactions and thresholds.
    z = np.array([REVIEWER_LOGIT.get(r, 0.0) for r in rule]) + INTERCEPT
    z = z + 0.35 * (log_amount - 8.0)
    z = z + 0.3 * np.clip(np.nan_to_num(vendor_z), -3, 3)
    z = z + 0.2 * np.clip(np.nan_to_num(approver_z), -3, 3)
    z = z + 1.5 * np.maximum(np.nan_to_num(limit_ratio, nan=0.0) - 1.0, 0.0)
    z = z + 0.6 * np.minimum(other_rules, 3) + 0.4 * (same_amount_before > 0)
    z = z + 1.6 * (vendor_new & bank_change_30d)                               # interaction
    z = z + 1.2 * (sequential & duplicate_vendor)                              # interaction
    z = z + 1.0 * ((amount_pct > 0.9) & (np.nan_to_num(approver_z, nan=0.0) > 1.0))  # interaction
    z = z + 0.4 * (duplicate_vendor & (rule == "ghost_vendor"))                # interaction
    real = rng.random(n) < _sigmoid(z)
    flipped = rng.random(n) < FLIP_RATE
    confirmed = real ^ flipped

    offsets = np.sort(rng.uniform(0, DAYS * 86400, n))
    reviewed_at = START + pd.to_timedelta(offsets, unit="s")

    df = pd.DataFrame({
        "record_id": [f"P{i:06d}" for i in range(n)],
        "run_id": [f"run-{i // 500:04d}" for i in range(n)],
        "rule_id": rule, "severity": severity, "match": match,
        "log_amount": log_amount, "amount_pct": amount_pct,
        "vendor_z": vendor_z, "approver_z": approver_z, "limit_ratio": limit_ratio,
        "same_amount_before": same_amount_before, "other_rules": other_rules,
        "other_rules_same_payment": other_rules_same_payment,
        "vendor_new": vendor_new.astype(int), "bank_change_30d": bank_change_30d.astype(int),
        "sequential_invoices": sequential.astype(int), "duplicate_vendor": duplicate_vendor.astype(int),
        "reviewed_at": reviewed_at,
        "status": np.where(confirmed, "approved", "rejected"),
    })
    return df


def _clean(value):
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    return value


def triage_features(row: pd.Series) -> dict:
    """The triage-v1 feature dict for one row, with the keys app.triage.features saves."""
    feats = {f"rule={r}": int(row["rule_id"] == r) for r in RULES}
    feats.update({f"match={m}": int(row["match"] == m) for m in DUPLICATE_MATCHES})
    for name in ("log_amount", "amount_pct", "vendor_z", "approver_z", "limit_ratio",
                 "same_amount_before", "other_rules", "other_rules_same_payment",
                 "vendor_new", "bank_change_30d", "sequential_invoices", "duplicate_vendor"):
        feats[name] = _clean(row[name])
    return feats


def to_labels(df: pd.DataFrame) -> list[dict]:
    """Rows in the shape train() reads (the same shape as the app's labelled findings). risk_score
    is the app's fixed risk score, so train() can compare the model with the current queue order."""
    from app.triage.score import risk_score

    out = []
    for _, row in df.iterrows():
        feats = triage_features(row)
        out.append({
            "rule_id": row["rule_id"], "record_id": row["record_id"], "run_id": row["run_id"],
            "evidence": {"payment_id": row["record_id"]}, "triage_features": feats,
            "status": row["status"], "review_mode": "single",
            "reviewed_at": row["reviewed_at"].isoformat(),
            "severity": row["severity"],
            "risk_score": risk_score({"severity": row["severity"], "confidence": 1.0}, feats),
        })
    return out
