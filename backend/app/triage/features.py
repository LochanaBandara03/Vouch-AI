"""Triage features per finding, from the finding's evidence and the dataset frames only.

Never used: the reviewer, the review note, the record id, raw dates. Intervals in days are derived
from dates and are allowed. Every value is JSON-safe (float, int or None) so the detector can save
the dict with the finding.

Each finding is tied to one anchor payment, which supplies the vendor, the approver and the date:
  payment or journal entry  evidence.payment_id
  invoice                   the first payment against evidence.invoice_id
  vendor                    the largest of the vendor's payments listed in evidence.payment_ids
"""
from __future__ import annotations

import bisect
import re
from dataclasses import dataclass
from typing import Mapping

import numpy as np
import pandas as pd

from app.rules.financial import DUPLICATE_MATCHES, RULES, _account

MIN_HISTORY = 5          # a robust z-score needs at least this many other payments
MAD_SCALE = 1.4826       # MAD to sigma for normal data
MEAN_AD_SCALE = 1.2533   # mean absolute deviation to sigma (sqrt(pi/2)), used when the MAD is 0
NEW_VENDOR_DAYS = 90
BANK_CHANGE_DAYS = 30
SEQUENTIAL_MIN = 5
NAME_SUFFIXES = {"LTD", "LIMITED", "INC", "LLC", "GMBH"}

Frames = dict[str, pd.DataFrame]


def robust_z(x: float | None, history) -> float | None:
    """(x - median) / (1.4826 * MAD) over `history`. None with fewer than 5 values. When the MAD is 0
    (half the history is one amount) the mean absolute deviation stands in; when that is 0 too the
    history is a single amount, so x scores 0 if it equals it and None otherwise."""
    h = np.asarray([v for v in history if v is not None and not pd.isna(v)], dtype=float)
    if x is None or len(h) < MIN_HISTORY:
        return None
    median = float(np.median(h))
    dev = np.abs(h - median)
    mad = float(np.median(dev))
    if mad > 0:
        return round((x - median) / (MAD_SCALE * mad), 3)
    mean_ad = float(dev.mean())
    if mean_ad > 0:
        return round((x - median) / (MEAN_AD_SCALE * mean_ad), 3)
    return 0.0 if x == median else None


def _name_key(name) -> str:
    """Vendor name in upper case, punctuation removed, trailing company suffixes dropped."""
    if name is None or pd.isna(name):
        return ""
    tokens = re.sub(r"[^A-Z0-9 ]", " ", str(name).upper()).split()
    while tokens and tokens[-1] in NAME_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


def sequential_vendors(frames: Frames) -> set[str]:
    """Vendors with 5 or more invoices whose numbers, in date order, rise by exactly 1 each time.
    A score signal, not a finding: the rule of that name (roadmap C) does not exist yet."""
    inv = frames.get("invoices")
    if inv is None or len(inv) == 0 or "invoice_number" not in inv:
        return set()
    order = [c for c in ("invoice_date", "invoice_id") if c in inv]
    out = set()
    for vendor, group in inv.dropna(subset=["invoice_number"]).sort_values(order).groupby("vendor_id"):
        digits = [re.sub(r"\D", "", str(n)) for n in group["invoice_number"]]
        if len(digits) < SEQUENTIAL_MIN or not all(digits):
            continue
        numbers = [int(d) for d in digits]
        if all(b - a == 1 for a, b in zip(numbers, numbers[1:])):
            out.add(vendor)
    return out


def duplicate_vendors(frames: Frames) -> set[str]:
    """Vendor ids that share a bank account or a normalised name with another vendor id.
    A score signal, not a finding: the rule of that name (roadmap C) does not exist yet."""
    vendors = frames.get("vendors")
    if vendors is None or len(vendors) == 0:
        return set()
    out: set[str] = set()
    for column, key in (("bank_account", _account), ("name", _name_key)):
        if column not in vendors:
            continue
        groups: dict[str, set[str]] = {}
        for vendor_id, value in zip(vendors["vendor_id"], vendors[column]):
            if k := key(value):
                groups.setdefault(k, set()).add(vendor_id)
        for ids in groups.values():
            if len(ids) > 1:
                out |= ids
    return out


@dataclass
class Context:
    """Per-dataset lookups, built once per run."""
    payments: pd.DataFrame                 # indexed by payment_id, in (paid_at, payment_id) order
    sorted_amounts: list[float]
    vendor_amounts: dict[str, pd.Series]   # vendor -> amount by payment_id
    approver_amounts: dict[str, pd.Series]
    limits: dict[str, float]
    vendor_created: dict[str, pd.Timestamp]
    bank_changes: dict[str, list[pd.Timestamp]]
    first_payment: dict[str, str]          # invoice -> its first payment
    invoice_vendor: dict[str, str]
    same_amount_before: dict[str, int]
    sequential: set[str]
    duplicate: set[str]


def build_context(frames: Frames) -> Context:
    p = frames["payments"].sort_values(["paid_at", "payment_id"])
    p = p.assign(_before=p.groupby(["vendor_id", "amount"]).cumcount()).set_index("payment_id", drop=False)
    employees = frames.get("employees", pd.DataFrame(columns=["employee_id", "approval_limit"]))
    vendors = frames.get("vendors", pd.DataFrame(columns=["vendor_id", "created_at"]))
    invoices = frames.get("invoices", pd.DataFrame(columns=["invoice_id", "vendor_id"]))
    logs = frames.get("audit_logs")
    changes: dict[str, list[pd.Timestamp]] = {}
    if logs is not None and len(logs):
        for vendor, ts in logs[logs["action"] == "vendor_bank_change"][["entity_id", "ts"]].itertuples(index=False):
            changes.setdefault(vendor, []).append(ts)
    return Context(
        payments=p,
        sorted_amounts=sorted(float(a) for a in p["amount"]),
        vendor_amounts={v: g["amount"] for v, g in p.groupby("vendor_id")},
        approver_amounts={a: g["amount"] for a, g in p.groupby("approved_by")},
        limits={e: float(lim) for e, lim in zip(employees["employee_id"], employees["approval_limit"])
                if not pd.isna(lim)},
        vendor_created={v: c for v, c in zip(vendors["vendor_id"], vendors.get("created_at", [])) if not pd.isna(c)},
        bank_changes={v: sorted(ts) for v, ts in changes.items()},
        first_payment=_first_payments(p),
        invoice_vendor=dict(zip(invoices["invoice_id"], invoices["vendor_id"])),
        same_amount_before=dict(zip(p["payment_id"], p["_before"].astype(int))),
        sequential=sequential_vendors(frames),
        duplicate=duplicate_vendors(frames),
    )


def _first_payments(p: pd.DataFrame) -> dict[str, str]:
    first: dict[str, str] = {}
    for invoice, pid in zip(p["invoice_id"], p["payment_id"]):
        if isinstance(invoice, str) and invoice not in first:
            first[invoice] = pid
    return first


def _anchor(finding: Mapping, ctx: Context) -> str | None:
    ev = finding["evidence"]
    index = ctx.payments.index
    pid = ev.get("payment_id")
    if isinstance(pid, str) and pid in index:
        return pid
    invoice = ev.get("invoice_id")
    if isinstance(invoice, str) and invoice in ctx.first_payment:
        return ctx.first_payment[invoice]
    ids = [i for i in ev.get("payment_ids") or [] if isinstance(i, str) and i in index]
    if not ids and finding["record_type"] == "vendor" and ev.get("vendor_id") in ctx.vendor_amounts:
        ids = list(ctx.vendor_amounts[ev["vendor_id"]].index)
    if ids:
        return min(ids, key=lambda i: (-float(ctx.payments.at[i, "amount"]), i))
    return None


def _num(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(value) else value


def _features(finding: Mapping, ctx: Context) -> tuple[dict, str | None, str | None]:
    ev = finding["evidence"]
    anchor = _anchor(finding, ctx)
    pay = ctx.payments.loc[anchor] if anchor is not None else None
    amount = _num(ev.get("amount"))
    if amount is None:
        amount = _num(ev.get("invoice_amount"))
    if amount is None and pay is not None:
        amount = float(pay["amount"])
    vendor = pay["vendor_id"] if pay is not None else (
        ev.get("vendor_id") or ctx.invoice_vendor.get(ev.get("invoice_id")))
    approver = pay["approved_by"] if pay is not None else None
    paid_at = pay["paid_at"] if pay is not None else None

    out: dict = {f"rule={r}": int(finding["rule_id"] == r) for r in RULES}
    out.update({f"match={m}": int(ev.get("match") == m) for m in DUPLICATE_MATCHES})
    out["log_amount"] = round(float(np.log1p(amount)), 4) if amount is not None and amount >= 0 else None
    out["amount_pct"] = (round(bisect.bisect_right(ctx.sorted_amounts, amount) / len(ctx.sorted_amounts), 4)
                         if amount is not None and ctx.sorted_amounts else None)

    for name, series in (("vendor", ctx.vendor_amounts.get(vendor)), ("approver", ctx.approver_amounts.get(approver))):
        history = series[series.index != anchor] if series is not None else pd.Series(dtype=float)
        out[f"{name}_z"] = robust_z(amount, history.tolist())
        out[f"{name}_median"] = round(float(history.median()), 2) if len(history) else None
        out[f"{name}_history"] = int(len(history))

    limit = ctx.limits.get(approver)
    out["approval_limit"] = limit
    out["limit_ratio"] = round(amount / limit, 4) if amount is not None and limit else None
    out["same_amount_before"] = ctx.same_amount_before.get(anchor, 0) if anchor is not None else 0

    created = ctx.vendor_created.get(vendor)
    age = (paid_at - created).total_seconds() / 86400 if created is not None and paid_at is not None else None
    out["vendor_age_days"] = round(age, 1) if age is not None else None
    out["vendor_new"] = int(age is not None and 0 <= age <= NEW_VENDOR_DAYS)

    before = [ts for ts in ctx.bank_changes.get(vendor, []) if paid_at is not None and ts <= paid_at]
    gap = (paid_at - before[-1]).total_seconds() / 86400 if before else None
    out["bank_change_days"] = round(gap, 1) if gap is not None else None
    out["bank_change_30d"] = int(gap is not None and gap <= BANK_CHANGE_DAYS)

    out["sequential_invoices"] = int(vendor in ctx.sequential)
    out["duplicate_vendor"] = int(vendor in ctx.duplicate)
    return out, anchor, vendor


def build_features(findings: list[Mapping], frames: Frames, ctx: Context | None = None) -> list[dict]:
    """One feature dict per finding, in the same order. Does not modify the findings."""
    ctx = ctx or build_context(frames)
    rows = [_features(f, ctx) for f in findings]
    by_payment: dict[str, set[str]] = {}
    by_vendor: dict[str, set[str]] = {}
    for f, (_, anchor, vendor) in zip(findings, rows):
        if anchor is not None:
            by_payment.setdefault(anchor, set()).add(f["rule_id"])
        if vendor is not None:
            by_vendor.setdefault(vendor, set()).add(f["rule_id"])
    out = []
    for f, (feats, anchor, vendor) in zip(findings, rows):
        same_payment = by_payment.get(anchor, set()) if anchor is not None else set()
        same_vendor = by_vendor.get(vendor, set()) if vendor is not None else set()
        feats["other_rules"] = len((same_payment | same_vendor) - {f["rule_id"]})
        feats["other_rules_same_payment"] = len(same_payment - {f["rule_id"]})
        out.append(feats)
    return out
