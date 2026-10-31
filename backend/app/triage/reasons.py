"""Plain-English reasons a finding sits where it does in the queue, built from its triage features
only, so they work with no model. Like explain.py, numbers come straight from the features."""
from __future__ import annotations

from typing import Mapping

Z_THRESHOLD = 3.5        # Iglewicz and Hoaglin's cut-off for a modified z-score outlier
NEAR_LIMIT = 0.9
TOP_SHARE = 0.9


def _sigma(z: float, median: float, whose: str) -> str:
    side = "above" if z > 0 else "below"
    return f"amount is {abs(z):.1f} sigma {side} {whose} median of {median:,.2f}"


def reasons(features: Mapping) -> list[str]:
    out = []
    z, median = features.get("vendor_z"), features.get("vendor_median")
    if z is not None and median is not None and abs(z) >= Z_THRESHOLD:
        out.append(_sigma(z, median, "this vendor's"))
    z, median = features.get("approver_z"), features.get("approver_median")
    if z is not None and median is not None and abs(z) >= Z_THRESHOLD:
        out.append(_sigma(z, median, "the approver's"))
    ratio, limit = features.get("limit_ratio"), features.get("approval_limit")
    if ratio is not None and limit:
        if ratio > 1:
            out.append(f"amount is {ratio:.2f} times the approver's limit of {limit:,.2f}")
        elif ratio >= NEAR_LIMIT:
            out.append(f"amount is {ratio:.0%} of the approver's limit of {limit:,.2f}")
    pct = features.get("amount_pct")
    if pct is not None and pct >= TOP_SHARE:
        out.append(f"amount is in the top {max(1, round((1 - pct) * 100))}% of this dataset's payments")
    if features.get("vendor_new"):
        out.append(f"vendor was created {features['vendor_age_days']:.0f} days before the payment")
    if features.get("bank_change_30d"):
        out.append(f"vendor's bank details changed {features['bank_change_days']:.1f} days before the payment")
    if features.get("sequential_invoices"):
        out.append("vendor's invoice numbers run consecutively, so it may bill no one else")
    if features.get("duplicate_vendor"):
        out.append("vendor shares a bank account or name with another vendor record")
    if n := features.get("same_amount_before"):
        out.append(f"vendor was paid this exact amount {n} time{'s' if n != 1 else ''} before")
    if n := features.get("other_rules_same_payment"):
        out.append(f"{n} other rule{'s' if n != 1 else ''} also flag{'' if n != 1 else 's'} this payment")
    return out
