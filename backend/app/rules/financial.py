"""Deterministic audit rules.

Each rule takes the dataset frames and returns findings with evidence. To add a
rule, write a function and register it in RULES, then add an explanation
template in agents/explain.py.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta
from typing import Callable

import pandas as pd

Frames = dict[str, pd.DataFrame]
Finding = dict

DUPLICATE_WINDOW = timedelta(days=7)
MISMATCH_TOLERANCE = 0.05


def _evidence(**values) -> dict:
    """JSON-safe evidence: timestamps become ISO strings, numpy scalars become Python."""
    return json.loads(json.dumps(values, default=lambda v: v.isoformat() if hasattr(v, "isoformat") else v.item()))


def _finding(rule_id: str, severity: str, record_type: str, record_id: str, evidence: dict) -> Finding:
    return {
        "rule_id": rule_id,
        "severity": severity,
        "record_type": record_type,
        "record_id": str(record_id),
        "evidence": evidence,
        "confidence": 1.0,
        "requires_review": severity == "high",
    }


def duplicate_payment(f: Frames) -> list[Finding]:
    out = []
    payments = f["payments"].sort_values("paid_at")
    for (vendor, amount), group in payments.groupby(["vendor_id", "amount"]):
        rows = group.to_dict("records")
        for prev, cur in zip(rows, rows[1:]):
            gap = cur["paid_at"] - prev["paid_at"]
            if gap <= DUPLICATE_WINDOW:
                out.append(_finding("duplicate_payment", "high", "payment", cur["payment_id"], _evidence(
                    payment_id=cur["payment_id"], original_payment_id=prev["payment_id"],
                    vendor_id=vendor, amount=amount, paid_at=cur["paid_at"],
                    original_paid_at=prev["paid_at"], days_apart=round(gap.total_seconds() / 86400, 1),
                )))
    return out


def segregation_of_duties(f: Frames) -> list[Finding]:
    p = f["payments"]
    return [
        _finding("segregation_of_duties", "high", "payment", r.payment_id, _evidence(
            payment_id=r.payment_id, created_by=r.created_by, approved_by=r.approved_by, amount=r.amount))
        for r in p[p["created_by"] == p["approved_by"]].itertuples()
    ]


def approval_limit_breach(f: Frames) -> list[Finding]:
    merged = f["payments"].merge(
        f["employees"][["employee_id", "approval_limit"]],
        left_on="approved_by", right_on="employee_id", how="inner",
    )
    return [
        _finding("approval_limit_breach", "high", "payment", r.payment_id, _evidence(
            payment_id=r.payment_id, approved_by=r.approved_by, amount=r.amount,
            approval_limit=r.approval_limit))
        for r in merged[merged["amount"] > merged["approval_limit"]].itertuples()
    ]


def ghost_vendor(f: Frames) -> list[Finding]:
    p = f["payments"]
    known = set(f["purchase_orders"]["vendor_id"])
    return [
        _finding("ghost_vendor", "high", "payment", r.payment_id, _evidence(
            payment_id=r.payment_id, vendor_id=r.vendor_id, amount=r.amount))
        for r in p[~p["vendor_id"].isin(known)].itertuples()
    ]


def invoice_po_mismatch(f: Frames) -> list[Finding]:
    merged = f["invoices"].merge(
        f["purchase_orders"][["po_id", "amount"]], on="po_id", suffixes=("_inv", "_po"))
    merged["variance"] = (merged["amount_inv"] - merged["amount_po"]) / merged["amount_po"]
    return [
        _finding("invoice_po_mismatch", "medium", "invoice", r.invoice_id, _evidence(
            invoice_id=r.invoice_id, po_id=r.po_id, invoice_amount=r.amount_inv,
            po_amount=r.amount_po, variance_pct=round(r.variance * 100, 1)))
        for r in merged[merged["variance"].abs() > MISMATCH_TOLERANCE].itertuples()
    ]


def unrecorded_payment(f: Frames) -> list[Finding]:
    p = f["payments"]
    recorded = set(f["journal_entries"]["payment_id"])
    return [
        _finding("unrecorded_payment", "medium", "payment", r.payment_id, _evidence(
            payment_id=r.payment_id, amount=r.amount, paid_at=r.paid_at))
        for r in p[~p["payment_id"].isin(recorded)].itertuples()
    ]


def off_hours_posting(f: Frames) -> list[Finding]:
    j = f["journal_entries"]
    ts = j["posted_at"]
    weekend = ts.dt.day_of_week >= 5
    night = (ts.dt.hour >= 22) | (ts.dt.hour < 5)
    return [
        _finding("off_hours_posting", "low", "journal_entry", r.entry_id, _evidence(
            entry_id=r.entry_id, payment_id=r.payment_id, posted_at=r.posted_at,
            reason="weekend" if r.posted_at.day_of_week >= 5 else "night"))
        for r in j[weekend | night].itertuples()
    ]


@dataclass(frozen=True)
class Rule:
    id: str
    description: str
    severity: str
    run: Callable[[Frames], list[Finding]]


RULES: dict[str, Rule] = {r.id: r for r in [
    Rule("duplicate_payment", "Same vendor and amount paid within 7 days", "high", duplicate_payment),
    Rule("segregation_of_duties", "Payment created and approved by the same person", "high", segregation_of_duties),
    Rule("approval_limit_breach", "Payment above the approver's approval limit", "high", approval_limit_breach),
    Rule("ghost_vendor", "Payment to a vendor with no purchase orders", "high", ghost_vendor),
    Rule("invoice_po_mismatch", "Invoice differs from its purchase order by more than 5%", "medium", invoice_po_mismatch),
    Rule("unrecorded_payment", "Payment with no journal entry", "medium", unrecorded_payment),
    Rule("off_hours_posting", "Journal posted at a weekend or between 22:00 and 04:59", "low", off_hours_posting),
]}


def run_rules(frames: Frames, checks: list[str] | None = None) -> list[Finding]:
    findings: list[Finding] = []
    for rule_id in checks or RULES:
        if rule_id in RULES:
            findings.extend(RULES[rule_id].run(frames))
    return findings
