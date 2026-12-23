"""Statistical layer (ROADMAP D): an Isolation Forest outlier rule and a Benford population test.

Both are deterministic code. The forest has a fixed seed, so the same frames give the same findings.
No LLM is involved.

payment_outlier (a rule, registered in financial.RULES)
    One row per payment, features computed only from the uploaded frames (FEATURES below).
    IsolationForest(n_estimators=200, contamination=0.01, random_state=42), fitted on the payments in
    payment_id order. Skipped, with a note, under 300 payments.
    Anomaly score s = -score_samples (higher is stranger). The forest's contamination threshold t is
    -offset_; a payment is an outlier when s > t. Confidence is a linear map of s from t (0.5) to the
    run's most extreme score (1.0). requires_review when confidence >= 0.8. Severity medium.
    Evidence carries the three features with the largest |z| against all payments and a sentence built
    from them. The detector (and run_rules) drop an outlier whose payment a deterministic rule already
    flagged in the same run (dedupe_outliers): outliers add coverage, they must not double-count.

benford (a population test, never a finding)
    First-two-digit test on payment amounts of 10 or more. Mean absolute deviation (MAD) between the
    observed and Benford proportions of the 90 digit pairs 10..99, classified with Nigrini's bands
    (close <= 0.0012, acceptable <= 0.0018, marginal <= 0.0022, else nonconforming). The first-digit MAD
    and its bands (0.006, 0.012, 0.015) are reported alongside. Skipped, with a note, under 1,000 amounts.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from app.rules.base import Finding, Frames, _evidence, _finding

RULE_ID = "payment_outlier"
MIN_PAYMENTS = 300
N_ESTIMATORS = 200
CONTAMINATION = 0.01
SEED = 42
REVIEW_CONFIDENCE = 0.8
TOP_FEATURES = 3
GAP_CAP_DAYS = 365.0
MODEL = f"IsolationForest(n_estimators={N_ESTIMATORS}, contamination={CONTAMINATION}, random_state={SEED})"

# Feature columns, in a fixed order. Missing values are filled with the column median (0 if all missing).
FEATURES = (
    "log_amount",                 # log1p(amount)
    "hour",                       # hour of paid_at, with minutes as a fraction
    "weekday",                    # 0 Monday .. 6 Sunday
    "weekend",                    # 1 on Saturday or Sunday
    "vendor_age_days",            # days from the vendor's created_at to the payment
    "vendor_payments",            # the vendor's payment count in the dataset
    "vendor_amount_log_ratio",    # log(amount / the vendor's median amount)
    "days_since_vendor_payment",  # days since the previous payment to the same vendor, capped at 365
                                  # (a vendor's first payment has none: median-filled)
    "limit_share",                # amount / the approver's approval limit
    "creator_payments",           # the creator's payment count in the dataset
    "invoice_po_variance",        # (invoice - PO) / PO where the chain exists, else 0
)

_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _naive(ts: pd.Series) -> pd.Series:
    """Timestamps as tz-naive UTC, so database (tz-aware) and CSV (naive) values can be subtracted."""
    ts = pd.to_datetime(ts)
    return ts.dt.tz_convert("UTC").dt.tz_localize(None) if ts.dt.tz is not None else ts


def payment_features(frames: Frames) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(features, context), both indexed by payment_id in payment_id order. `features` holds FEATURES,
    filled and numeric; `context` holds the raw values used to word the explanation."""
    p = frames["payments"].drop_duplicates("payment_id").copy()
    p["payment_id"] = p["payment_id"].astype(str)
    p = p.sort_values("payment_id").reset_index(drop=True)
    amount = pd.to_numeric(p["amount"], errors="coerce").astype(float)
    paid_local = pd.to_datetime(p["paid_at"])
    paid = _naive(p["paid_at"])

    x = pd.DataFrame(index=p.index)
    x["log_amount"] = np.log1p(amount.clip(lower=0))
    x["hour"] = paid_local.dt.hour + paid_local.dt.minute / 60
    x["weekday"] = paid_local.dt.day_of_week.astype(float)
    x["weekend"] = (paid_local.dt.day_of_week >= 5).astype(float)

    vendors = frames.get("vendors")
    created = pd.Series(np.nan, index=p.index)
    if vendors is not None and len(vendors) and "created_at" in vendors:
        v = vendors.drop_duplicates("vendor_id")
        lookup = dict(zip(v["vendor_id"].astype(str), _naive(v["created_at"])))
        created = p["vendor_id"].astype(str).map(lookup)
        x["vendor_age_days"] = (paid - pd.to_datetime(created)).dt.total_seconds() / 86400
    else:
        x["vendor_age_days"] = np.nan

    by_vendor = p.groupby("vendor_id")
    x["vendor_payments"] = by_vendor["payment_id"].transform("count").astype(float)
    median = amount.groupby(p["vendor_id"]).transform("median")
    ratio = amount / median
    x["vendor_amount_log_ratio"] = np.log(ratio.where((ratio > 0) & np.isfinite(ratio)))

    order = pd.DataFrame({"vendor_id": p["vendor_id"], "paid": paid}).sort_values(["vendor_id", "paid"], kind="stable")
    gaps = order.groupby("vendor_id")["paid"].diff().dt.total_seconds() / 86400
    # A vendor's first payment in the dataset has no previous one. That says nothing about the payment (every
    # vendor has a first one), so it is left missing and filled with the median below, not set to the cap.
    x["days_since_vendor_payment"] = gaps.reindex(p.index).clip(upper=GAP_CAP_DAYS)

    employees = frames.get("employees")
    limits = {}
    if employees is not None and len(employees) and "approval_limit" in employees:
        limits = {str(e): float(lim) for e, lim in zip(employees["employee_id"], employees["approval_limit"])
                  if not pd.isna(lim) and float(lim) > 0}
    limit = p["approved_by"].astype(str).map(limits).astype(float)
    x["limit_share"] = amount / limit

    x["creator_payments"] = p.groupby("created_by")["payment_id"].transform("count").astype(float)

    variance = pd.Series(np.nan, index=p.index)
    invoices, pos = frames.get("invoices"), frames.get("purchase_orders")
    if invoices is not None and pos is not None and len(invoices) and len(pos):
        inv = invoices.drop_duplicates("invoice_id").set_index("invoice_id")
        po_amount = pos.drop_duplicates("po_id").set_index("po_id")["amount"].astype(float)
        inv_amount = p["invoice_id"].map(inv["amount"]).astype(float)
        inv_po = p["invoice_id"].map(inv["po_id"])
        ordered = inv_po.map(po_amount).astype(float)
        variance = (inv_amount - ordered) / ordered.where(ordered > 0)
    x["invoice_po_variance"] = variance.fillna(0.0)

    x = x[list(FEATURES)].replace([np.inf, -np.inf], np.nan)
    for col in FEATURES:
        if x[col].isna().any():
            fill = x[col].median()
            x[col] = x[col].fillna(0.0 if pd.isna(fill) else fill)
    x.index = p["payment_id"]

    context = pd.DataFrame({
        "vendor_id": p["vendor_id"].astype(str).values, "invoice_id": p["invoice_id"].values,
        "amount": amount.values, "paid_at": paid_local.values, "approved_by": p["approved_by"].astype(str).values,
        "created_by": p["created_by"].astype(str).values, "vendor_median": median.values,
        "has_previous": gaps.reindex(p.index).notna().values, "limit": limit.values,
        "variance_known": variance.notna().values,
    }, index=p["payment_id"])
    return x, context


def _feature_text(name: str, value: float, z: float, c: pd.Series) -> str:
    """One feature of one payment, in words, from the payment's own values."""
    if name == "log_amount":
        return f"amount {c['amount']:,.2f} is {'higher' if z > 0 else 'lower'} than most payments in this dataset"
    if name == "hour":
        return f"paid at {pd.Timestamp(c['paid_at']).strftime('%H:%M')}"
    if name == "weekday":
        return f"paid on a {_DAYS[int(value)]}"
    if name == "weekend":
        return "paid at a weekend" if value else "paid on a weekday"
    if name == "vendor_age_days":
        return (f"vendor created {value:.0f} days earlier" if value >= 0
                else f"vendor record created {-value:.0f} days after the payment")
    if name == "vendor_payments":
        n = int(value)
        return f"vendor has {n} payment{'s' if n != 1 else ''} in the dataset"
    if name == "vendor_amount_log_ratio":
        return f"amount is {math.exp(value):.1f} times the vendor's median of {c['vendor_median']:,.2f}"
    if name == "days_since_vendor_payment":
        if not c["has_previous"]:
            return "first payment to this vendor in the dataset"
        return f"{value:.0f} days after the vendor's previous payment"
    if name == "limit_share":
        if pd.isna(c["limit"]):
            return "the approver has no recorded approval limit"
        return f"amount is {value:.0%} of approver {c['approved_by']}'s limit of {c['limit']:,.2f}"
    if name == "creator_payments":
        n = int(value)
        return f"creator {c['created_by']} has {n} payment{'s' if n != 1 else ''} in the dataset"
    if name == "invoice_po_variance":
        if not c["variance_known"]:
            return "no invoice and purchase order chain to compare"
        return f"invoice is {value * 100:+.1f}% against its purchase order"
    return f"{name} is {value:g}"


@dataclass
class OutlierResult:
    findings: list[Finding] = field(default_factory=list)
    note: str | None = None
    payments: int = 0
    threshold: float | None = None


def detect_outliers(frames: Frames) -> OutlierResult:
    """Every Isolation Forest outlier among the payments, before deduplication. Deterministic."""
    payments = frames.get("payments")
    n = 0 if payments is None or "payment_id" not in payments else int(payments["payment_id"].nunique())
    if n < MIN_PAYMENTS:
        return OutlierResult(note=f"Skipped: {n} payments, the outlier model needs at least {MIN_PAYMENTS}.",
                             payments=n)
    from sklearn.ensemble import IsolationForest

    x, context = payment_features(frames)
    values = x.to_numpy(dtype=float)
    forest = IsolationForest(n_estimators=N_ESTIMATORS, contamination=CONTAMINATION, random_state=SEED)
    forest.fit(values)
    score = -forest.score_samples(values)
    threshold = float(-forest.offset_)
    top = float(score.max())
    mean, std = values.mean(axis=0), values.std(axis=0)
    z = np.divide(values - mean, std, out=np.zeros_like(values), where=std > 0)

    flagged = [i for i in np.argsort(-score, kind="stable") if score[i] > threshold]
    findings = []
    for i in flagged:
        pid = x.index[i]
        conf = 1.0 if top <= threshold else 0.5 + 0.5 * (score[i] - threshold) / (top - threshold)
        conf = round(min(1.0, max(0.5, conf)), 3)
        picks = sorted(range(len(FEATURES)), key=lambda j: (-abs(z[i, j]), j))[:TOP_FEATURES]
        c = context.loc[pid]
        feats = [{"feature": FEATURES[j], "value": round(float(values[i, j]), 4), "z": round(float(z[i, j]), 2),
                  "text": _feature_text(FEATURES[j], float(values[i, j]), float(z[i, j]), c)} for j in picks]
        reason = "; ".join(f["text"] for f in feats)
        invoice = c["invoice_id"]
        findings.append(_finding(RULE_ID, "medium", "payment", pid, _evidence(
            payment_id=pid, vendor_id=c["vendor_id"], invoice_id=None if pd.isna(invoice) else str(invoice),
            amount=round(float(c["amount"]), 2), paid_at=pd.Timestamp(c["paid_at"]),
            anomaly_score=round(float(score[i]), 4), threshold=round(threshold, 4), confidence=conf,
            features=feats, reason=reason, payments=n, model=MODEL),
            confidence=conf, requires_review=conf >= REVIEW_CONFIDENCE))
    return OutlierResult(findings=findings, payments=n, threshold=round(threshold, 4))


def payment_outlier(frames: Frames) -> list[Finding]:
    """The rule registered in RULES: every outlier, before deduplication against other rules."""
    return detect_outliers(frames).findings


def skip_note(frames: Frames) -> str | None:
    """The step note when the outlier model does not run, else None. Cheap: counts payments only."""
    payments = frames.get("payments")
    n = 0 if payments is None or "payment_id" not in payments else int(payments["payment_id"].nunique())
    return None if n >= MIN_PAYMENTS else f"Skipped: {n} payments, the outlier model needs at least {MIN_PAYMENTS}."


def flagged_records(findings: list[Finding]) -> tuple[set[str], set[str]]:
    """(payment ids, invoice ids) already flagged by a non-statistical finding: a payment finding's record,
    any evidence.payment_id, evidence.payment_ids (vendor findings) and evidence.part_ids (split payments),
    and the record of an invoice finding."""
    payments, invoices = set(), set()
    for f in findings:
        if f.get("rule_id") == RULE_ID:
            continue
        ev = f.get("evidence") or {}
        if f.get("record_type") == "payment":
            payments.add(str(f["record_id"]))
        if f.get("record_type") == "invoice":
            invoices.add(str(f["record_id"]))
        if isinstance(ev.get("payment_id"), str):
            payments.add(ev["payment_id"])
        for key in ("payment_ids", "part_ids"):
            payments.update(str(v) for v in ev.get(key) or [])
    return payments, invoices


def dedupe_outliers(outliers: list[Finding], findings: list[Finding]) -> tuple[list[Finding], int]:
    """Outliers whose payment (or its invoice) is not already flagged by a deterministic finding, and
    how many were dropped."""
    payments, invoices = flagged_records(findings)
    kept = [o for o in outliers
            if o["record_id"] not in payments and (o["evidence"].get("invoice_id") or "") not in invoices]
    return kept, len(outliers) - len(kept)


# --- Benford population test --------------------------------------------------------------------

BENFORD_MIN = 1000
BENFORD_FLOOR = 10.0
F2_BANDS = ((0.0012, "close"), (0.0018, "acceptable"), (0.0022, "marginal"))
F1_BANDS = ((0.006, "close"), (0.012, "acceptable"), (0.015, "marginal"))
CLASS_TEXT = {"close": "close conformity", "acceptable": "acceptable conformity",
              "marginal": "marginal conformity", "nonconforming": "nonconformity"}
TOP_EXCESS = 5


def _classify(mad: float, bands) -> str:
    return next((name for limit, name in bands if mad <= limit), "nonconforming")


def first_two_digits(amounts) -> np.ndarray:
    """Leading two digits (10..99) of each positive amount, via scientific notation so 0.1 + 0.2 style
    float error does not move a digit."""
    return np.array([int(f"{a:.6e}"[0] + f"{a:.6e}"[2]) for a in amounts], dtype=int)


def benford(frames: Frames) -> dict:
    """First-two-digit Benford test on payment amounts of 10 or more. A population result, not a finding.
    Keys: test, status (done or skipped), n, and when done mad, class, first_digit_mad, first_digit_class,
    bands, top_excess (the five digit pairs most over their Benford share); note when skipped."""
    payments = frames.get("payments")
    amounts = (pd.to_numeric(payments["amount"], errors="coerce").dropna().astype(float)
               if payments is not None and len(payments) else pd.Series(dtype=float))
    amounts = amounts[amounts >= BENFORD_FLOOR]
    n = int(len(amounts))
    base = {"test": "benford_first_two_digits", "n": n, "min_payments": BENFORD_MIN}
    if n < BENFORD_MIN:
        return {**base, "status": "skipped",
                "note": f"Skipped: {n} payments of 10 or more, the Benford test needs at least {BENFORD_MIN:,}."}
    digits = first_two_digits(amounts.to_numpy())
    pairs = np.arange(10, 100)
    expected = np.log10(1 + 1 / pairs)
    counts = np.array([(digits == d).sum() for d in pairs])
    observed = counts / n
    mad = float(np.abs(observed - expected).mean())

    first = digits // 10
    e1 = np.log10(1 + 1 / np.arange(1, 10))
    o1 = np.array([(first == d).mean() for d in range(1, 10)])
    mad1 = float(np.abs(o1 - e1).mean())

    excess = observed - expected
    order = sorted(range(len(pairs)), key=lambda i: (-excess[i], pairs[i]))[:TOP_EXCESS]
    top = [{"digits": int(pairs[i]), "count": int(counts[i]), "observed": round(float(observed[i]), 4),
            "expected": round(float(expected[i]), 4), "excess": round(float(excess[i]), 4)} for i in order]
    # The MAD a perfectly Benford population of this size would show from sampling alone (normal
    # approximation to each bin). Nigrini's bands do not scale with n, so near 1,000 amounts this alone is
    # above the marginal band; read the class with it.
    sampling = float(np.mean(np.sqrt(2 / np.pi * expected * (1 - expected) / n)))
    return {**base, "status": "done", "mad": round(mad, 5), "class": _classify(mad, F2_BANDS),
            "sampling_mad": round(sampling, 5),
            "first_digit_mad": round(mad1, 4), "first_digit_class": _classify(mad1, F1_BANDS),
            "bands": {"first_two": [b for b, _ in F2_BANDS], "first": [b for b, _ in F1_BANDS]},
            "top_excess": top}


def population_line(result: dict | None) -> str | None:
    """One plain sentence for the report, using only numbers in the result. None when there is no result."""
    if not result:
        return None
    if result.get("status") == "done":
        return (f"Benford first-two-digit test on {result['n']:,} payments of 10 or more: MAD {result['mad']:.4f}, "
                f"{CLASS_TEXT[result['class']]} (population test, not a finding).")
    if result.get("status") == "skipped":
        return (f"Benford first-two-digit test skipped: {result['n']:,} payments of 10 or more, "
                f"it needs at least {result.get('min_payments', BENFORD_MIN):,}.")
    return "Benford first-two-digit test did not run."
