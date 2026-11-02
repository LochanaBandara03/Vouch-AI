"""Synthetic procure-to-pay data with injected anomalies, hard negatives and an answer key.

    python generate.py --pos 600 --seed 42 --out out/
    python generate.py --pos 600 --seed 42 --hard --out out/    # adds hard negatives
    python generate.py --pos 6000 --scale 10 --hard --out out_10x/    # 10x the data and 10x the anomalies

Writes one CSV per table plus two private files that are never uploaded:
labels.csv (the real anomalies) and negatives.csv (legitimate records that look suspicious).
"""
from __future__ import annotations

import argparse
import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

ROLES = [("clerk", 5_000, 10), ("manager", 25_000, 8), ("director", 100_000, 5), ("cfo", 500_000, 2)]
DEPARTMENTS = ["Procurement", "Finance", "Operations", "IT", "Facilities"]
COUNTRIES = ["US", "UK", "DE", "IN", "SG", "AE"]
YEAR = 2025
DUPLICATE_WINDOW_DAYS = 7

# rule_id -> how many to plant by default
DEFAULT_COUNTS = {
    "duplicate_payment": 8,
    "invoice_po_mismatch": 8,
    "segregation_of_duties": 8,
    "approval_limit_breach": 8,
    "off_hours_posting": 8,
    "unrecorded_payment": 6,
    "ghost_vendor": 5,
    "split_payment": 5,
    "round_amount": 6,
    "bank_change_before_payment": 6,
    "approval_log_mismatch": 10,
    "approval_after_payment": 6,
    "employee_vendor_match": 3,
}

# Legitimate records that stress the rules. Planted only when asked for (see HARD_DEFAULTS).
#   month_end_weekend_postings  the off-hours rule flags them; Finance posts at close, so reviewers reject
#   repeat_orders               the duplicate rule flags them; genuine repeat purchases, reviewers reject
#   within_tolerance_variance   invoice 3-4.5% over the PO; the mismatch rule must stay quiet
#   instalments                 one invoice paid in 2-3 parts; no rule should flag them
#   at_limit_approvals          amount exactly equals the approver's limit; not a breach
#   recurring_rent              identical monthly payments; the duplicate window must not catch them
#   late_evening_logins         background noise in audit_logs
#   delegated_approvals         the log shows a delegate approving, and says so; not a log mismatch
#   legitimate_bank_changes     a vendor bank change with no payment in the next 3 days
# at_limit_approvals also records an expected-flagged look-alike for round_amount: an approval
# limit is a round number, and the rule is not tuned to hide that.
NEGATIVE_KINDS = (
    "month_end_weekend_postings", "repeat_orders", "within_tolerance_variance",
    "instalments", "at_limit_approvals", "recurring_rent", "late_evening_logins",
    "delegated_approvals", "legitimate_bank_changes",
)
HARD_DEFAULTS = {
    "month_end_weekend_postings": 8, "repeat_orders": 5, "within_tolerance_variance": 20,
    "instalments": 6, "at_limit_approvals": 6, "recurring_rent": 12, "late_evening_logins": 15,
    "delegated_approvals": 8, "legitimate_bank_changes": 10,
}

RECORD_TYPES = {
    "duplicate_payment": "payment", "invoice_po_mismatch": "invoice",
    "segregation_of_duties": "payment", "approval_limit_breach": "payment",
    "off_hours_posting": "journal_entry", "unrecorded_payment": "payment",
    "ghost_vendor": "payment", "split_payment": "payment", "round_amount": "payment",
    "bank_change_before_payment": "payment", "approval_log_mismatch": "payment",
    "approval_after_payment": "payment", "employee_vendor_match": "vendor",
}


@dataclass
class Dataset:
    frames: dict[str, pd.DataFrame]
    labels: pd.DataFrame      # real anomalies: anomaly_id, rule_id, record_type, record_id, note
    negatives: pd.DataFrame   # legitimate look-alikes: kind, rule_id, record_type, record_id, expected, note
    planted: dict[str, int]   # what was actually planted, by rule and by negative kind
    population: pd.DataFrame | None = None  # population tests: test, fabricated, eligible, expected_class, note


def _business_time(rng: random.Random, day: datetime) -> datetime:
    """Move `day` to the next weekday and pick a time between 09:00 and 16:59."""
    day = day.replace(hour=0, minute=0, second=0, microsecond=0)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day + timedelta(hours=rng.randint(9, 16), minutes=rng.randint(0, 59))


AMOUNT_MU = 8.0       # median amount e**8, about 2,981
AMOUNT_SIGMA = 1.3    # was 0.9; widened so clean data passes the Benford population test (see DATASET.md)
AMOUNT_RANGE = (200.0, 60_000.0)

# Population-level option (--fabricated N): invented amounts drawn uniformly from this range, each on its
# own clean chain. Invented numbers crowd the high first digits; the Benford test should catch them.
FABRICATED_RANGE = (5_000.0, 9_999.99)


def _amount(rng: random.Random) -> float:
    """A lognormal amount. Values outside AMOUNT_RANGE are moved by powers of ten, not clipped: clipping
    piles amounts on 200 and 60,000 and breaks the leading-digit distribution, a power of ten keeps the
    leading digits, and neither draws extra random numbers."""
    value = rng.lognormvariate(AMOUNT_MU, AMOUNT_SIGMA)
    low, high = AMOUNT_RANGE
    while value < low:
        value *= 10
    while value > high:
        value /= 10
    value = round(value, 2)
    return value + 0.37 if value == int(value) else value


def generate(pos: int = 600, seed: int = 42) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """Clean data with the default anomalies and no hard negatives."""
    data = build(pos, seed)
    return data.frames, data.labels


def build(pos: int = 600, seed: int = 42, counts: dict[str, int] | None = None,
          negatives: dict[str, int] | None = None, fabricated: int = 0) -> Dataset:
    """`fabricated` plants that many invented amounts (FABRICATED_RANGE) on their own clean chains. They are
    a population anomaly, not a record one: no label, and Dataset.population records the expected class."""
    if fabricated < 0:
        raise ValueError("fabricated must be 0 or more")
    counts = {**DEFAULT_COUNTS, **(counts or {})}
    neg = {kind: 0 for kind in NEGATIVE_KINDS}
    neg.update(negatives or {})
    unknown = (set(counts) - set(DEFAULT_COUNTS)) | (set(neg) - set(NEGATIVE_KINDS))
    if unknown:
        raise ValueError(f"unknown anomaly or negative kinds: {sorted(unknown)}")
    rng = random.Random(seed)

    employees = []
    for role, limit, count in ROLES:
        for _ in range(count):
            n = len(employees) + 1
            employees.append({
                "employee_id": f"E{n:03d}", "name": f"Employee {n}",
                "department": rng.choice(DEPARTMENTS), "role": role, "approval_limit": limit,
            })
    by_id = {e["employee_id"]: e for e in employees}
    creators = [e["employee_id"] for e in employees if e["role"] in ("clerk", "manager")]
    finance = [e["employee_id"] for e in employees if e["department"] == "Finance"] or creators

    def approver_for(amount: float, creator: str) -> str:
        ok = [e["employee_id"] for e in employees
              if e["approval_limit"] >= amount and e["employee_id"] != creator]
        return rng.choice(ok)

    vendors = [{
        "vendor_id": f"V{n:03d}", "name": f"Vendor {n} Ltd", "country": rng.choice(COUNTRIES),
        "bank_account": f"{rng.randint(10**9, 10**10 - 1)}",
        "created_at": datetime(YEAR - 1, rng.randint(1, 12), rng.randint(1, 28)),
    } for n in range(1, 61)]

    purchase_orders, invoices, payments, journal = [], [], [], []

    def invoice_number() -> str:
        """The vendor's own invoice number: zero-padded, so a re-keyed copy can drop or add zeros."""
        return f"{rng.randint(100, 9999):06d}"

    def add_journal(pay: dict) -> None:
        journal.append({"entry_id": f"JE{len(journal) + 1:05d}", "payment_id": pay["payment_id"],
                        "account": "AP-2000", "debit": pay["amount"], "credit": 0.0,
                        "posted_at": pay["paid_at"] + timedelta(minutes=rng.randint(5, 60)),
                        "posted_by": rng.choice(finance)})

    start = datetime(YEAR, 1, 1)
    for n in range(1, pos + 1):
        amount = _amount(rng)
        created_at = _business_time(rng, start + timedelta(days=rng.randint(0, 330)))
        creator = rng.choice(creators)
        vendor = rng.choice(vendors)["vendor_id"]
        po_id, inv_id, pay_id = f"PO{n:05d}", f"INV{n:05d}", f"PAY{n:05d}"
        invoice_date = created_at + timedelta(days=rng.randint(3, 20))
        paid_at = _business_time(rng, invoice_date + timedelta(days=rng.randint(10, 30)))
        purchase_orders.append({"po_id": po_id, "vendor_id": vendor, "created_by": creator,
                                "amount": amount, "created_at": created_at})
        invoices.append({"invoice_id": inv_id, "invoice_number": invoice_number(), "po_id": po_id,
                         "vendor_id": vendor, "amount": amount, "invoice_date": invoice_date.date()})
        payments.append({"payment_id": pay_id, "invoice_id": inv_id, "vendor_id": vendor,
                         "amount": amount, "paid_at": paid_at, "created_by": creator,
                         "approved_by": approver_for(amount, creator)})
        add_journal(payments[-1])

    po_idx = {p["po_id"]: n for n, p in enumerate(purchase_orders)}
    inv_idx = {i["invoice_id"]: n for n, i in enumerate(invoices)}
    je_idx = {j["payment_id"]: n for n, j in enumerate(journal)}

    def new_chain(vendor: str, amount: float, creator: str, paid_at: datetime) -> dict:
        """A complete, legitimate PO -> invoice -> payment -> journal chain."""
        n = len(purchase_orders) + 1
        po_id, inv_id = f"PO{n:05d}", f"INV{len(invoices) + 1:05d}"
        created_at = _business_time(rng, paid_at - timedelta(days=rng.randint(30, 45)))
        invoice_date = created_at + timedelta(days=rng.randint(3, 20))
        purchase_orders.append({"po_id": po_id, "vendor_id": vendor, "created_by": creator,
                                "amount": amount, "created_at": created_at})
        invoices.append({"invoice_id": inv_id, "invoice_number": invoice_number(), "po_id": po_id,
                         "vendor_id": vendor, "amount": amount, "invoice_date": invoice_date.date()})
        pay = {"payment_id": f"PAY{len(payments) + 1:05d}", "invoice_id": inv_id, "vendor_id": vendor,
               "amount": amount, "paid_at": paid_at, "created_by": creator,
               "approved_by": approver_for(amount, creator)}
        payments.append(pay)
        add_journal(pay)
        return pay

    def set_amount(p: dict, amount: float, po: bool) -> None:
        invoice = invoices[inv_idx[p["invoice_id"]]]
        invoice["amount"] = amount
        if po:
            purchase_orders[po_idx[invoice["po_id"]]]["amount"] = amount
        p["amount"] = amount
        journal[je_idx[p["payment_id"]]]["debit"] = amount

    # Each anomaly and negative goes into a different clean payment, so labels never overlap.
    free = list(range(len(payments)))
    rng.shuffle(free)

    def take(count: int, where=lambda p: True) -> list[dict]:
        picked = [i for i in free if where(payments[i])][:count]
        for i in picked:
            free.remove(i)
        return [payments[i] for i in picked]

    labels: list[tuple[str, str, str, str]] = []
    negs: list[tuple[str, str, str, str, str, str]] = []

    def label(rule: str, rtype: str, rid: str, note: str):
        labels.append((rule, rtype, rid, note))

    def negative(kind: str, rule: str, rtype: str, rid: str, expected: str, note: str):
        negs.append((kind, rule, rtype, rid, expected, note))

    # Pools that need a specific amount are drawn first.
    breach = take(counts["approval_limit_breach"], lambda p: p["amount"] > 5_000)
    sod = take(counts["segregation_of_duties"], lambda p: p["amount"] <= 25_000)
    dup = take(counts["duplicate_payment"])
    mismatch = take(counts["invoice_po_mismatch"])
    offhours = take(counts["off_hours_posting"])
    unrecorded = take(counts["unrecorded_payment"])
    split = take(counts["split_payment"])
    rounds = take(counts["round_amount"])
    at_limit = take(neg["at_limit_approvals"])
    variance = take(neg["within_tolerance_variance"])
    instal = take(neg["instalments"], lambda p: p["amount"] >= 1_000)
    repeat = take(neg["repeat_orders"])
    weekend = take(neg["month_end_weekend_postings"])

    # Duplicate mix: a copy within days, the same invoice keyed again under a varied number, and the
    # same invoice paid again over a week later (outside the 7-day window).
    for n, p in enumerate(dup):
        kind = ("same", "same", "rekeyed", "late")[n % 4]
        if kind == "late":
            paid_at = _business_time(rng, p["paid_at"] + timedelta(days=rng.randint(9, 12)))
        elif kind == "rekeyed":
            paid_at = _business_time(rng, p["paid_at"] + timedelta(days=rng.randint(8, 25)))
        else:
            while True:  # stay inside the rule's window even after skipping a weekend
                paid_at = _business_time(rng, p["paid_at"] + timedelta(days=rng.randint(1, 5)))
                if paid_at - p["paid_at"] <= timedelta(days=DUPLICATE_WINDOW_DAYS - 0.5):
                    break
        new = {**p, "payment_id": f"PAY{len(payments) + 1:05d}", "paid_at": paid_at}
        if kind == "rekeyed":
            original = invoices[inv_idx[p["invoice_id"]]]
            number = original["invoice_number"]
            varied = rng.choice([str(int(number)), f"0{number}", f"{number[:3]}-{number[3:]}"])
            invoices.append({**original, "invoice_id": f"INV{len(invoices) + 1:05d}", "invoice_number": varied,
                             "invoice_date": (paid_at - timedelta(days=rng.randint(1, 5))).date()})
            new["invoice_id"] = invoices[-1]["invoice_id"]
            note = "invoice keyed again under a varied number"
        else:
            note = "copy of an earlier payment" if kind == "same" else "same invoice paid again over a week later"
        payments.append(new)
        add_journal(new)
        label("duplicate_payment", "payment", new["payment_id"], note)

    for p in mismatch:
        factor = 1 + rng.uniform(0.12, 0.40)
        amount = round(p["amount"] * factor, 2)
        invoices[inv_idx[p["invoice_id"]]]["amount"] = amount
        p["amount"] = amount
        journal[je_idx[p["payment_id"]]]["debit"] = amount
        p["approved_by"] = approver_for(amount, p["created_by"])
        label("invoice_po_mismatch", "invoice", p["invoice_id"], f"invoice inflated {factor - 1:.0%}")

    for p in sod:
        boss = rng.choice([e["employee_id"] for e in employees
                           if e["role"] in ("manager", "director") and e["approval_limit"] >= p["amount"]])
        p["created_by"] = p["approved_by"] = boss
        label("segregation_of_duties", "payment", p["payment_id"], "creator approved own payment")

    for p in breach:
        low = [e["employee_id"] for e in employees
               if e["approval_limit"] < p["amount"] and e["employee_id"] != p["created_by"]]
        p["approved_by"] = rng.choice(low)
        label("approval_limit_breach", "payment", p["payment_id"],
              f"approver limit {by_id[p['approved_by']]['approval_limit']}")

    for p in offhours:
        entry = journal[je_idx[p["payment_id"]]]
        day = p["paid_at"].replace(hour=0, minute=0)
        if rng.random() < 0.5:
            day += timedelta(days=(5 - day.weekday()) % 7 or 7)  # next Saturday
            entry["posted_at"] = day + timedelta(hours=rng.randint(9, 15), minutes=rng.randint(0, 59))
        else:
            entry["posted_at"] = day + timedelta(hours=rng.randint(22, 28),  # 28 = 04:xx next day
                                                 minutes=rng.randint(0, 59))
        label("off_hours_posting", "journal_entry", entry["entry_id"], "posted out of hours")

    for p in split:
        # One invoice paid in two parts within a few days. Each part fits the manager's limit,
        # the invoice does not, and the parts add up to the invoice so it is not a double payment.
        boss = rng.choice([e for e in employees if e["role"] == "manager" and e["employee_id"] != p["created_by"]])
        total = round(rng.uniform(26_000, 40_000), 2)
        first = round(total * rng.uniform(0.40, 0.60), 2)
        set_amount(p, first, po=False)
        invoices[inv_idx[p["invoice_id"]]]["amount"] = total
        purchase_orders[po_idx[invoices[inv_idx[p["invoice_id"]]]["po_id"]]]["amount"] = total
        p["approved_by"] = boss["employee_id"]
        part = {**p, "payment_id": f"PAY{len(payments) + 1:05d}", "amount": round(total - first, 2),
                "paid_at": _business_time(rng, p["paid_at"] + timedelta(days=rng.randint(1, 3)))}
        payments.append(part)
        add_journal(part)
        label("split_payment", "payment", part["payment_id"], "invoice paid in two parts under the limit")

    for p in rounds:
        amount = float(rng.randint(6, 22) * 1000)
        set_amount(p, amount, po=True)
        p["approved_by"] = approver_for(amount, p["created_by"])
        label("round_amount", "payment", p["payment_id"], "exact round sum")

    # Hard negatives. They run before the unrecorded pops, which shift journal positions.
    for p in at_limit:
        boss = rng.choice([e for e in employees
                           if e["role"] in ("clerk", "manager") and e["employee_id"] != p["created_by"]])
        set_amount(p, float(boss["approval_limit"]), po=True)
        p["approved_by"] = boss["employee_id"]
        negative("at_limit_approvals", "approval_limit_breach", "payment", p["payment_id"],
                 "clean", "amount equals the approver's limit")
        negative("at_limit_approvals", "round_amount", "payment", p["payment_id"],
                 "flagged", "an approval limit is a round number")

    for p in variance:
        set_amount(p, round(p["amount"] * (1 + rng.uniform(0.03, 0.045)), 2), po=False)
        p["approved_by"] = approver_for(p["amount"], p["created_by"])
        negative("within_tolerance_variance", "invoice_po_mismatch", "invoice", p["invoice_id"],
                 "clean", "invoice 3-4.5% over the PO, inside the 5% tolerance")

    for p in instal:
        total = p["amount"]
        first = round(total * rng.uniform(0.30, 0.50), 2)
        second = round(total * rng.uniform(0.20, 0.30), 2) if rng.random() < 0.5 else 0.0
        parts = [first, second, round(total - first - second, 2)] if second else [first, round(total - first, 2)]
        approver = approver_for(total, p["created_by"])  # the limit covers the whole invoice
        set_amount(p, parts[0], po=False)
        invoices[inv_idx[p["invoice_id"]]]["amount"] = total
        p["approved_by"] = approver
        negative("instalments", "approval_limit_breach", "payment", p["payment_id"],
                 "clean", "first instalment of one invoice")
        paid_at = p["paid_at"]
        for part in parts[1:]:
            paid_at = _business_time(rng, paid_at + timedelta(days=rng.randint(14, 30)))
            more = {**p, "payment_id": f"PAY{len(payments) + 1:05d}", "amount": part, "paid_at": paid_at}
            payments.append(more)
            add_journal(more)
            negative("instalments", "approval_limit_breach", "payment", more["payment_id"],
                     "clean", "later instalment of one invoice")

    for p in repeat:
        while True:
            paid_at = _business_time(rng, p["paid_at"] + timedelta(days=rng.randint(2, 5)))
            if paid_at - p["paid_at"] <= timedelta(days=DUPLICATE_WINDOW_DAYS - 0.5):
                break
        again = new_chain(p["vendor_id"], p["amount"], rng.choice(creators), paid_at)
        negative("repeat_orders", "duplicate_payment", "payment", again["payment_id"],
                 "flagged", "genuine repeat order on its own PO and invoice")

    for p in weekend:
        entry = journal[je_idx[p["payment_id"]]]
        paid = p["paid_at"]
        month_end = (paid.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        close = month_end - timedelta(days=(month_end.weekday() - 5) % 7)  # last Saturday of the month
        if close.date() <= paid.date():
            close += timedelta(days=7)
        entry["posted_at"] = close.replace(hour=rng.randint(9, 15), minute=rng.randint(0, 59))
        entry["posted_by"] = rng.choice(finance)
        negative("month_end_weekend_postings", "off_hours_posting", "journal_entry", entry["entry_id"],
                 "flagged", "Finance posts at month-end close")

    if neg["recurring_rent"]:
        landlord = rng.choice(vendors)["vendor_id"]
        clerk = rng.choice(creators)
        for month in range(1, min(neg["recurring_rent"], 12) + 1):
            rent = new_chain(landlord, 12_000.00, clerk, _business_time(rng, datetime(YEAR, month, 1)))
            negative("recurring_rent", "duplicate_payment", "payment", rent["payment_id"],
                     "clean", "fixed monthly rent")
            negative("recurring_rent", "round_amount", "payment", rent["payment_id"],
                     "clean", "round but repeating, so not a round-sum payment")

    for p in unrecorded:
        journal.pop(next(n for n, j in enumerate(journal) if j["payment_id"] == p["payment_id"]))
        label("unrecorded_payment", "payment", p["payment_id"], "no journal entry")

    for g in range(counts["ghost_vendor"]):
        vid = f"V{61 + g:03d}"
        created = _business_time(rng, datetime(YEAR, rng.randint(6, 11), rng.randint(1, 28)))
        vendors.append({"vendor_id": vid, "name": f"Vendor {61 + g} Ltd", "country": rng.choice(COUNTRIES),
                        "bank_account": f"{rng.randint(10**9, 10**10 - 1)}", "created_at": created})
        amount = _amount(rng)
        creator = rng.choice(creators)
        paid_at = _business_time(rng, created + timedelta(days=rng.randint(2, 15)))
        pay = {"payment_id": f"PAY{len(payments) + 1:05d}", "invoice_id": None, "vendor_id": vid,
               "amount": amount, "paid_at": paid_at, "created_by": creator,
               "approved_by": approver_for(amount, creator)}
        payments.append(pay)
        add_journal(pay)
        label("ghost_vendor", "payment", pay["payment_id"], "vendor has no purchase orders")

    # Drawn late so every record built above stays as it was. Each planted vendor has its own PO chain.
    for e in employees:
        e["bank_account"] = f"{rng.randint(10**9, 10**10 - 1)}"
    for _ in range(counts["employee_vendor_match"]):
        n = len(vendors) + 1
        vendors.append({"vendor_id": f"V{n:03d}", "name": f"Vendor {n} Ltd", "country": rng.choice(COUNTRIES),
                        "bank_account": rng.choice(employees)["bank_account"],
                        "created_at": datetime(YEAR - 1, rng.randint(1, 12), rng.randint(1, 28))})
        for _pay in range(rng.randint(1, 3)):
            new_chain(vendors[-1]["vendor_id"], _amount(rng), rng.choice(creators),
                      _business_time(rng, datetime(YEAR, rng.randint(2, 11), rng.randint(1, 28))))
        label("employee_vendor_match", "vendor", vendors[-1]["vendor_id"], "vendor paid into an employee's bank account")

    # Fabricated amounts: drawn only when asked for, so data without the option is unchanged.
    for _ in range(fabricated):
        amount = round(rng.uniform(*FABRICATED_RANGE), 2)
        amount = amount + 0.37 if amount == int(amount) else amount
        new_chain(rng.choice(vendors[:60])["vendor_id"], amount, rng.choice(creators),
                  _business_time(rng, datetime(YEAR, rng.randint(1, 12), rng.randint(1, 28))))

    # Log-based anomalies and negatives are drawn last, once every payment exists, so a planted
    # bank change cannot be followed by an unplanned payment to the same vendor.
    vendor_by_id = {v["vendor_id"]: v for v in vendors}
    by_vendor: dict[str, list[dict]] = {}
    for q in payments:
        by_vendor.setdefault(q["vendor_id"], []).append(q)

    def isolated(p: dict) -> bool:
        return all(q is p or abs(q["paid_at"] - p["paid_at"]) > timedelta(days=4) for q in by_vendor[p["vendor_id"]])

    def account() -> str:
        return f"{rng.randint(10**9, 10**10 - 1)}"

    bank_changes: list[dict] = []
    for p in take(counts["bank_change_before_payment"], isolated):
        bank_changes.append({"vendor": p["vendor_id"], "user": rng.choice(creators),
                             "ts": p["paid_at"] - timedelta(hours=rng.randint(2, 60), minutes=rng.randint(0, 59))})
        label("bank_change_before_payment", "payment", p["payment_id"], "paid soon after a bank detail change")

    for _ in range(neg["legitimate_bank_changes"]):
        for _attempt in range(100):
            vendor = rng.choice(vendors[:60])["vendor_id"]
            ts = _business_time(rng, datetime(YEAR, rng.randint(1, 12), rng.randint(1, 28)))
            if not any(ts <= q["paid_at"] <= ts + timedelta(days=3.5) for q in by_vendor.get(vendor, [])):
                break
        bank_changes.append({"vendor": vendor, "user": rng.choice(creators), "ts": ts})
        negative("legitimate_bank_changes", "bank_change_before_payment", "vendor", vendor,
                 "clean", "bank change with no payment in the next 3 days")

    approver_in_log: dict[str, tuple[str, str]] = {}   # payment id -> (user, detail) shown by the approve entry
    not_in_log: set[str] = set()
    approved_at: dict[str, datetime] = {}
    others = [e["employee_id"] for e in employees]
    missing = (counts["approval_log_mismatch"] + 1) // 2
    for p in take(missing):
        not_in_log.add(p["payment_id"])
        label("approval_log_mismatch", "payment", p["payment_id"], "approval missing from the log")
    for p in take(counts["approval_log_mismatch"] - missing):
        approver_in_log[p["payment_id"]] = (rng.choice([e for e in others if e != p["approved_by"]]), "")
        label("approval_log_mismatch", "payment", p["payment_id"], "log shows another approver")
    for p in take(counts["approval_after_payment"]):
        approved_at[p["payment_id"]] = p["paid_at"] + timedelta(days=rng.randint(1, 5), minutes=rng.randint(0, 300))
        label("approval_after_payment", "payment", p["payment_id"], "approved after payment")
    delegated = take(neg["delegated_approvals"])
    for p in delegated:
        delegate = rng.choice([e for e in others if e != p["approved_by"]])
        approver_in_log[p["payment_id"]] = (delegate, f"delegated by {p['approved_by']}")
        negative("delegated_approvals", "approval_log_mismatch", "payment", p["payment_id"],
                 "clean", "documented delegation in the log")

    # Renumber payments and entries in time order so IDs reveal nothing about what was planted.
    pay_map = {p["payment_id"]: f"PAY{n:05d}" for n, p in
               enumerate(sorted(payments, key=lambda p: (p["paid_at"], p["payment_id"])), 1)}
    for p in payments:
        p["payment_id"] = pay_map[p["payment_id"]]
    payments.sort(key=lambda p: p["payment_id"])
    for j in journal:
        j["payment_id"] = pay_map[j["payment_id"]]
    journal.sort(key=lambda j: j["payment_id"])
    je_map = {}
    for n, j in enumerate(journal, 1):
        je_map[j["entry_id"]] = j["entry_id"] = f"JE{n:05d}"

    def remap(rtype: str, rid: str) -> str:
        return {"payment": pay_map, "journal_entry": je_map}.get(rtype, {}).get(rid, rid)

    logs = []
    old_id = {new: old for old, new in pay_map.items()}
    for p in payments:
        old = old_id[p["payment_id"]]
        logs.append({"log_id": "", "ts": p["paid_at"] - timedelta(hours=1), "user_id": p["created_by"],
                     "action": "payment_create", "entity_type": "payment", "entity_id": p["payment_id"], "detail": ""})
        if old in not_in_log:
            continue
        user, detail = approver_in_log.get(old, (p["approved_by"], ""))
        logs.append({"log_id": "", "ts": approved_at.get(old, p["paid_at"] - timedelta(minutes=30)),
                     "user_id": user, "action": "payment_approve", "entity_type": "payment",
                     "entity_id": p["payment_id"], "detail": detail})
    for change in bank_changes:
        logs.append({"log_id": "", "ts": change["ts"], "user_id": change["user"], "action": "vendor_bank_change",
                     "entity_type": "vendor", "entity_id": change["vendor"],
                     "detail": f"bank account {account()} -> {vendor_by_id[change['vendor']]['bank_account']}"})
    for _ in range(neg["late_evening_logins"]):
        user = rng.choice(finance)
        day = start + timedelta(days=rng.randint(0, 360))
        logs.append({"log_id": "",
                     "ts": day + timedelta(hours=rng.randint(19, 23), minutes=rng.randint(0, 59)),
                     "user_id": user, "action": "login", "entity_type": "session", "entity_id": user,
                     "detail": ""})
    logs.sort(key=lambda r: r["ts"])
    for n, row in enumerate(logs, 1):
        row["log_id"] = f"LOG{n:06d}"

    frames = {
        "employees": pd.DataFrame(employees), "vendors": pd.DataFrame(vendors),
        "purchase_orders": pd.DataFrame(purchase_orders), "invoices": pd.DataFrame(invoices),
        "payments": pd.DataFrame(payments), "journal_entries": pd.DataFrame(journal),
        "audit_logs": pd.DataFrame(logs),
    }
    for col in ("created_at",):
        frames["vendors"][col] = pd.to_datetime(frames["vendors"][col])
        frames["purchase_orders"][col] = pd.to_datetime(frames["purchase_orders"][col])
    frames["payments"]["paid_at"] = pd.to_datetime(frames["payments"]["paid_at"])
    frames["journal_entries"]["posted_at"] = pd.to_datetime(frames["journal_entries"]["posted_at"])
    frames["invoices"]["invoice_date"] = pd.to_datetime(frames["invoices"]["invoice_date"])
    frames["audit_logs"]["ts"] = pd.to_datetime(frames["audit_logs"]["ts"])

    answer_key = pd.DataFrame(
        [(f"A{n:03d}", rule, rtype, remap(rtype, rid), note) for n, (rule, rtype, rid, note) in enumerate(labels, 1)],
        columns=["anomaly_id", "rule_id", "record_type", "record_id", "note"],
    )
    negatives_key = pd.DataFrame(
        [(kind, rule, rtype, remap(rtype, rid), expected, note) for kind, rule, rtype, rid, expected, note in negs],
        columns=["kind", "rule_id", "record_type", "record_id", "expected", "note"],
    )
    planted = {rule: int((answer_key["rule_id"] == rule).sum()) for rule in DEFAULT_COUNTS}
    # Units, not rows: an instalment plan is one unit however many payments it has.
    planted.update({
        "at_limit_approvals": len(at_limit), "within_tolerance_variance": len(variance),
        "instalments": len(instal), "repeat_orders": len(repeat),
        "month_end_weekend_postings": len(weekend),
        "recurring_rent": min(neg["recurring_rent"], 12),
        "late_evening_logins": neg["late_evening_logins"],
        "delegated_approvals": len(delegated), "legitimate_bank_changes": neg["legitimate_bank_changes"],
        "fabricated": fabricated,
    })
    eligible = int((frames["payments"]["amount"] >= BENFORD_FLOOR).sum())
    if eligible < BENFORD_MIN:
        expected, note = "skipped", f"fewer than {BENFORD_MIN:,} payments of 10 or more"
    elif fabricated:
        expected, note = "nonconforming", f"{fabricated} invented amounts from {FABRICATED_RANGE[0]:,.0f} to {FABRICATED_RANGE[1]:,.2f}"
    else:
        expected, note = "close or acceptable", "no fabricated amounts"
    population = pd.DataFrame([("benford_first_two_digits", fabricated, eligible, expected, note)],
                              columns=["test", "fabricated", "eligible_payments", "expected_class", "note"])
    return Dataset(frames, answer_key, negatives_key, planted, population)


# The Benford test's own limits (backend/app/rules/statistical.py), repeated so the generator stays standalone.
BENFORD_FLOOR = 10.0
BENFORD_MIN = 1000


def write(data: Dataset, out: Path) -> None:
    """Upload tables plus private files: labels.csv, negatives.csv, and population.csv when amounts were
    fabricated. The upload reads only its own table names, so the private files are never loaded."""
    out.mkdir(parents=True, exist_ok=True)
    for name, df in data.frames.items():
        df.to_csv(out / f"{name}.csv", index=False)
    data.labels.to_csv(out / "labels.csv", index=False)
    data.negatives.to_csv(out / "negatives.csv", index=False)
    if data.population is not None and int(data.population["fabricated"].sum()):
        data.population.to_csv(out / "population.csv", index=False)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pos", type=int, default=600)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--hard", action="store_true", help="plant hard negatives")
    parser.add_argument("--scale", type=int, default=1,
                        help="multiply the planted anomalies and hard negatives, to keep their density when --pos grows")
    parser.add_argument("--fabricated", type=int, default=0,
                        help="plant N invented amounts (5,000-9,999.99) for the Benford test; writes population.csv")
    parser.add_argument("--out", default="out")
    args = parser.parse_args()

    counts = {rule: n * args.scale for rule, n in DEFAULT_COUNTS.items()}
    negatives = {kind: n * args.scale for kind, n in HARD_DEFAULTS.items()} if args.hard else None
    data = build(args.pos, args.seed, counts=counts, negatives=negatives, fabricated=args.fabricated)
    write(data, Path(args.out))
    rows = sum(len(d) for d in data.frames.values())
    extra = f", {args.fabricated} fabricated amounts (population.csv)" if args.fabricated else ""
    print(f"wrote {rows} rows, {len(data.labels)} labels and {len(data.negatives)} negatives{extra} to {args.out}/")


if __name__ == "__main__":
    main()
