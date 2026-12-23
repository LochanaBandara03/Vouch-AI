"""Audit rules and the RULES registry.

Each rule takes the dataset frames and returns findings with evidence. The deterministic rules live
in this module; the statistical rule (payment_outlier, a seeded Isolation Forest) lives in
rules/statistical.py. Both are registered in RULES, and only code registered there creates findings.
To add a rule, write a function and register it in RULES, then add an explanation template in
agents/explain.py and a clause with a `Rules:` line in policies/company_policies.md.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta
from typing import Callable

import pandas as pd

from app.rules import statistical
from app.rules.base import Finding, Frames, _evidence, _finding  # noqa: F401  (re-exported for callers)

DUPLICATE_WINDOW = timedelta(days=7)
MISMATCH_TOLERANCE = 0.05


def _invoice_key(number) -> str:
    """A vendor's invoice number with the usual re-keying tricks removed: case, separators, leading zeros."""
    if number is None or pd.isna(number):
        return ""
    return re.sub(r"[^A-Z0-9]", "", str(number).upper()).lstrip("0")


# When one payment matches several ways, the strongest match is the one reported.
DUPLICATE_MATCHES = ("same_invoice", "rekeyed_invoice", "same_amount")
INSTALMENT_TOLERANCE = 0.01   # instalments rounded to cents may differ from the invoice by a cent
REKEY_TOLERANCE = 0.01        # re-keyed invoices must be within 1% of each other


def _id(value) -> str | None:
    """A record id, or None when it is missing (None, NaN, empty)."""
    return None if value is None or pd.isna(value) or str(value) == "" else str(value)


def _same_amount_link(prev: dict, cur: dict, invoices: pd.DataFrame | None,
                      po_amounts: pd.Series | None) -> tuple[str | None, str]:
    """What ties two same-vendor, same-amount payments to one bill, and a sentence saying so.

    The link is None only when each payment is shown to rest on its own invoice and its own purchase
    order, which is how a genuine repeat order is told apart from a bill paid twice. Anything that
    cannot be shown (no invoice table, an invoice not on file, an invoice without a PO) counts as a link,
    so the finding stays high. Two payments on one invoice that do not overpay it are instalments; an
    overpayment is reported as same_invoice instead."""
    if invoices is None:
        return "missing_invoice", "There is no invoice data to show that each payment has its own invoice."
    docs = []
    for p in (prev, cur):
        invoice = _id(p.get("invoice_id"))
        if invoice is None or invoice not in invoices.index:
            return "missing_invoice", f"Payment {p['payment_id']} has no invoice on file."
        docs.append(invoices.loc[invoice])
    if _id(prev["invoice_id"]) == _id(cur["invoice_id"]):
        return None, "Both pay the same invoice without exceeding it, so they look like instalments."
    first, second = docs
    po_first, po_second = _id(first.get("po_id")), _id(second.get("po_id"))
    if po_first is None or po_second is None:
        return "missing_po", "At least one of the two invoices has no purchase order behind it."
    if po_first == po_second:
        billed = float(first["amount"]) + float(second["amount"])
        ordered = po_amounts.get(po_first) if po_amounts is not None else None
        if ordered is None or pd.isna(ordered) or billed > float(ordered) * (1 + MISMATCH_TOLERANCE):
            limit = f" of {float(ordered):,.2f}" if ordered is not None and not pd.isna(ordered) else ""
            return "same_po", (f"Both invoices bill purchase order {po_first}{limit}, together {billed:,.2f}.")
    dates = (first.get("invoice_date"), second.get("invoice_date"))
    if all(d is not None and not pd.isna(d) for d in dates) and pd.Timestamp(dates[0]) == pd.Timestamp(dates[1]):
        return "same_invoice_date", (f"Both invoices are dated {pd.Timestamp(dates[0]).date()} under different "
                                     "invoice numbers.")
    return None, ("Each payment has its own invoice and purchase order, so it may be a genuine repeat order. "
                  "Check that the goods or services were delivered twice.")


def duplicate_payment(f: Frames) -> list[Finding]:
    """Three ways to pay twice, recorded in evidence.match:
    same_invoice    payments on one invoice add up to more than the invoice, whatever the gap
    rekeyed_invoice the same vendor's invoice entered again with a varied number (zeros, dashes, case)
    same_amount     the same vendor and amount within 7 days, on different invoices

    A same_amount match is high only when evidence.link ties the two payments to one bill (an invoice
    or PO missing, one PO over-billed, the same invoice date). When each payment has its own invoice and
    PO it is a likely repeat order: it is kept, at medium severity, so it is visible but not queued."""
    payments = f["payments"].sort_values(["paid_at", "payment_id"])
    invoices = f.get("invoices")
    pos = f.get("purchase_orders")
    docs = invoices.drop_duplicates("invoice_id").set_index("invoice_id") if invoices is not None else None
    po_amounts = (pos.drop_duplicates("po_id").set_index("po_id")["amount"]
                  if pos is not None and {"po_id", "amount"} <= set(pos.columns) else None)
    found: dict[str, tuple[int, Finding]] = {}

    def add(match: str, prev: dict, cur: dict, severity: str = "high", **extra) -> None:
        rank = DUPLICATE_MATCHES.index(match)
        if cur["payment_id"] in found and found[cur["payment_id"]][0] <= rank:
            return
        gap = cur["paid_at"] - prev["paid_at"]
        found[cur["payment_id"]] = (rank, _finding("duplicate_payment", severity, "payment", cur["payment_id"], _evidence(
            payment_id=cur["payment_id"], original_payment_id=prev["payment_id"], vendor_id=cur["vendor_id"],
            amount=cur["amount"], paid_at=cur["paid_at"], original_paid_at=prev["paid_at"],
            days_apart=round(gap.total_seconds() / 86400, 1), match=match, **extra)))

    # A group of one row cannot repeat, so only rows that share vendor and amount are grouped.
    repeats = payments[payments.duplicated(["vendor_id", "amount"], keep=False)]
    for (_vendor, _amount), group in repeats.groupby(["vendor_id", "amount"]):
        rows = group.to_dict("records")
        for prev, cur in zip(rows, rows[1:]):
            if cur["paid_at"] - prev["paid_at"] <= DUPLICATE_WINDOW:
                link, reason = _same_amount_link(prev, cur, docs, po_amounts)
                add("same_amount", prev, cur, "high" if link else "medium", link=link, reason=reason,
                    invoice_id=_id(cur.get("invoice_id")), original_invoice_id=_id(prev.get("invoice_id")))

    if invoices is not None and len(invoices):
        billed = invoices.set_index("invoice_id")["amount"]
        paid_invoices = payments.dropna(subset=["invoice_id"])
        for invoice, group in paid_invoices[paid_invoices.duplicated("invoice_id", keep=False)].groupby("invoice_id"):
            if invoice not in billed.index:
                continue
            rows = group.to_dict("records")
            paid = rows[0]["amount"]
            for cur in rows[1:]:
                paid += cur["amount"]
                if paid > billed[invoice] + INSTALMENT_TOLERANCE:
                    add("same_invoice", rows[0], cur, invoice_id=invoice)

        if "invoice_number" in invoices:
            keyed = invoices.assign(key=invoices["invoice_number"].map(_invoice_key))
            first = {r["invoice_id"]: r for r in payments.dropna(subset=["invoice_id"])
                     .drop_duplicates("invoice_id").to_dict("records")}
            keyed = keyed[keyed["key"] != ""]
            for (_vendor, _key), group in keyed[keyed.duplicated(["vendor_id", "key"], keep=False)].groupby(["vendor_id", "key"]):
                amounts = group.set_index("invoice_id")["amount"]
                ordered = sorted((i for i in amounts.index if i in first), key=lambda i: (first[i]["paid_at"], i))
                for n, cur in enumerate(ordered):
                    for prev in ordered[:n]:
                        if abs(amounts[cur] - amounts[prev]) <= REKEY_TOLERANCE * max(amounts[cur], amounts[prev]):
                            add("rekeyed_invoice", first[prev], first[cur], invoice_id=cur, original_invoice_id=prev)
                            break

    return [found[pid][1] for pid in payments["payment_id"] if pid in found]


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


SPLIT_WINDOW = timedelta(days=7)
BANK_CHANGE_WINDOW = timedelta(days=3)
ROUND_FLOOR = 5_000
ROUND_STEP = 1_000
RECURRING_MONTHS = 3


def split_payment(f: Frames) -> list[Finding]:
    """One invoice paid in parts to one vendor, all approved by one person, within 7 days. Each part
    fits the approver's limit but together they exceed it. The part that crosses the limit is
    flagged, once. Splitting only avoids a limit when one person signs every part of one invoice, so
    unrelated payments to a busy vendor are not grouped (on clean data they land in the same week by
    chance). Exact repeats of an amount are left to duplicate_payment."""
    p = f["payments"].dropna(subset=["invoice_id"]).merge(
        f["employees"][["employee_id", "approval_limit"]], left_on="approved_by", right_on="employee_id", how="inner")
    p = p[p["amount"] <= p["approval_limit"]].sort_values(["paid_at", "payment_id"])
    out = []
    p = p[p.duplicated(["vendor_id", "approved_by", "invoice_id"], keep=False)]  # a lone part is no split
    for (vendor, _approver, _invoice), group in p.groupby(["vendor_id", "approved_by", "invoice_id"]):
        cluster: list = []
        for r in group.itertuples():
            if cluster and r.paid_at - cluster[0].paid_at > SPLIT_WINDOW:
                cluster = []
            if any(c.amount == r.amount for c in cluster):
                continue
            cluster.append(r)
            total = sum(c.amount for c in cluster)
            limit = max(c.approval_limit for c in cluster)
            if len(cluster) >= 2 and total > limit:
                out.append(_finding("split_payment", "high", "payment", r.payment_id, _evidence(
                    payment_id=r.payment_id, vendor_id=vendor, amount=r.amount, total=round(total, 2),
                    approval_limit=limit, parts=len(cluster), part_ids=[c.payment_id for c in cluster],
                    span_days=round((r.paid_at - cluster[0].paid_at).total_seconds() / 86400, 1))))
                cluster = []
    return out


def round_amount(f: Frames) -> list[Finding]:
    """Whole-thousand payments from 5,000 up, unless the vendor is paid that amount in 3 or more months."""
    p = f["payments"]
    months = (p.assign(month=p["paid_at"].dt.to_period("M"))
              .groupby(["vendor_id", "amount"])["month"].nunique())
    round_sum = p[(p["amount"] >= ROUND_FLOOR) & (p["amount"] % ROUND_STEP == 0)]
    return [
        _finding("round_amount", "low", "payment", r.payment_id, _evidence(
            payment_id=r.payment_id, vendor_id=r.vendor_id, amount=r.amount))
        for r in round_sum.itertuples()
        if months.get((r.vendor_id, r.amount), 0) < RECURRING_MONTHS
    ]


def _logs(f: Frames, action: str) -> pd.DataFrame | None:
    """Audit-log rows for one action, or None when the optional audit_logs table is missing or empty."""
    logs = f.get("audit_logs")
    if logs is None or len(logs) == 0:
        return None
    return logs[logs["action"] == action]


def bank_change_before_payment(f: Frames) -> list[Finding]:
    changes = _logs(f, "vendor_bank_change")
    if changes is None:
        return []
    changes = changes[["entity_id", "ts", "user_id"]].rename(
        columns={"entity_id": "vendor_id", "ts": "changed_at", "user_id": "changed_by"})
    m = f["payments"].merge(changes, on="vendor_id")
    m["gap"] = m["paid_at"] - m["changed_at"]
    m = m[(m["gap"] >= timedelta(0)) & (m["gap"] <= BANK_CHANGE_WINDOW)]
    m = m.sort_values("gap").drop_duplicates("payment_id").sort_values(["paid_at", "payment_id"])
    return [
        _finding("bank_change_before_payment", "high", "payment", r.payment_id, _evidence(
            payment_id=r.payment_id, vendor_id=r.vendor_id, amount=r.amount, paid_at=r.paid_at,
            changed_at=r.changed_at, changed_by=r.changed_by, hours_before=round(r.gap.total_seconds() / 3600, 1)))
        for r in m.itertuples()
    ]


def approval_log_mismatch(f: Frames) -> list[Finding]:
    approvals = _logs(f, "payment_approve")
    if approvals is None:
        return []
    logged: dict[str, list[tuple[str, str]]] = {}
    for r in approvals.itertuples():
        logged.setdefault(r.entity_id, []).append((r.user_id, str(r.detail or "")))
    out = []
    for r in f["payments"].itertuples():
        entries = logged.get(r.payment_id, [])
        if any(user == r.approved_by or "delegat" in detail.lower() for user, detail in entries):
            continue
        reason = (f"the system log shows {entries[0][0]} approving it" if entries
                  else "the system log has no approval for it")
        out.append(_finding("approval_log_mismatch", "medium", "payment", r.payment_id, _evidence(
            payment_id=r.payment_id, approved_by=r.approved_by, logged_by=entries[0][0] if entries else None,
            amount=r.amount, reason=reason)))
    return out


def approval_after_payment(f: Frames) -> list[Finding]:
    approvals = _logs(f, "payment_approve")
    if approvals is None:
        return []
    first = approvals.groupby("entity_id")["ts"].min().rename("approved_at")
    m = f["payments"].merge(first, left_on="payment_id", right_index=True)
    m = m[m["approved_at"] > m["paid_at"]]
    return [
        _finding("approval_after_payment", "medium", "payment", r.payment_id, _evidence(
            payment_id=r.payment_id, amount=r.amount, paid_at=r.paid_at, approved_at=r.approved_at,
            days_late=round((r.approved_at - r.paid_at).total_seconds() / 86400, 1)))
        for r in m.itertuples()
    ]


def _account(value) -> str:
    """A bank account with case, spaces and separators removed; empty when missing."""
    if value is None or pd.isna(value):
        return ""
    return re.sub(r"[^A-Z0-9]", "", str(value).upper())


def employee_vendor_match(f: Frames) -> list[Finding]:
    """A paid vendor whose bank account is also an employee's. One finding per vendor."""
    employees, vendors = f["employees"], f.get("vendors")
    if vendors is None or "bank_account" not in employees or "bank_account" not in vendors:
        return []
    staff: dict[str, list[str]] = {}
    for r in employees.itertuples():
        if key := _account(r.bank_account):
            staff.setdefault(key, []).append(r.employee_id)
    paid = {v: g for v, g in f["payments"].sort_values(["paid_at", "payment_id"]).groupby("vendor_id")}
    out = []
    for r in vendors.sort_values("vendor_id").itertuples():
        key = _account(r.bank_account)
        if key not in staff or r.vendor_id not in paid:
            continue
        p = paid[r.vendor_id]
        out.append(_finding("employee_vendor_match", "high", "vendor", r.vendor_id, _evidence(
            vendor_id=r.vendor_id, employee_id=staff[key][0], employee_ids=staff[key], account_ending=key[-4:],
            payment_ids=p["payment_id"].tolist(), payment_count=len(p), total_paid=round(p["amount"].sum(), 2))))
    return out


@dataclass(frozen=True)
class Rule:
    id: str
    description: str
    severity: str
    run: Callable[[Frames], list[Finding]]
    # "deterministic": fixed logic, confidence 1.0. "statistical": a seeded model, confidence below 1.0,
    # run after every deterministic rule and deduplicated against their payments (see run_rules).
    kind: str = "deterministic"


RULES: dict[str, Rule] = {r.id: r for r in [
    Rule("duplicate_payment",
         "Same vendor and amount paid within 7 days, an invoice paid more than once, or one re-keyed under a varied number",
         "high", duplicate_payment),
    Rule("segregation_of_duties", "Payment created and approved by the same person", "high", segregation_of_duties),
    Rule("approval_limit_breach", "Payment above the approver's approval limit", "high", approval_limit_breach),
    Rule("ghost_vendor", "Payment to a vendor with no purchase orders", "high", ghost_vendor),
    Rule("invoice_po_mismatch", "Invoice differs from its purchase order by more than 5%", "medium", invoice_po_mismatch),
    Rule("unrecorded_payment", "Payment with no journal entry", "medium", unrecorded_payment),
    Rule("off_hours_posting", "Journal posted at a weekend or between 22:00 and 04:59", "low", off_hours_posting),
    Rule("split_payment", "Payments to one vendor within 7 days that each fit the approver's limit but together exceed it",
         "high", split_payment),
    Rule("round_amount", "Whole-thousand payment of 5,000 or more that is not a recurring charge", "low", round_amount),
    Rule("bank_change_before_payment", "Payment within 3 days after the vendor's bank details changed",
         "high", bank_change_before_payment),
    Rule("approval_log_mismatch", "Payment approval missing from the system log or logged under someone else",
         "medium", approval_log_mismatch),
    Rule("approval_after_payment", "Payment approval logged after the payment was made", "medium", approval_after_payment),
    Rule("employee_vendor_match", "Paid vendor whose bank account is also an employee's", "high", employee_vendor_match),
    Rule("payment_outlier",
         "Statistical outlier: a payment whose amount, timing, vendor history or share of the approver's limit is "
         "unusual for this dataset (seeded Isolation Forest, confidence below 1.0, needs 300 or more payments)",
         "medium", statistical.payment_outlier, kind="statistical"),
]}


def is_statistical(rule_id: str) -> bool:
    rule = RULES.get(rule_id)
    return rule is not None and rule.kind == "statistical"


def ordered_checks(checks: list[str]) -> list[str]:
    """Known checks, deterministic ones first in the order given, then statistical ones, so a statistical
    rule can be deduplicated against every deterministic finding of the same run."""
    known = [c for c in dict.fromkeys(checks) if c in RULES]
    return [c for c in known if not is_statistical(c)] + [c for c in known if is_statistical(c)]


def run_rules(frames: Frames, checks: list[str] | None = None) -> list[Finding]:
    """Run the checks (every rule when None). Statistical findings on a payment that a deterministic rule
    in this call already flagged are dropped (statistical.dedupe_outliers)."""
    findings: list[Finding] = []
    for rule_id in ordered_checks(list(checks or RULES)):
        found = RULES[rule_id].run(frames)
        if is_statistical(rule_id):
            found, _ = statistical.dedupe_outliers(found, findings)
        findings.extend(found)
    return findings
