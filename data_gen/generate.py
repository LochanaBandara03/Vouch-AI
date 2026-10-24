"""Synthetic procure-to-pay data with injected anomalies and an answer key.

    python generate.py --pos 600 --seed 42 --out out/

Writes one CSV per table plus labels.csv (the private answer key, never uploaded).
"""
from __future__ import annotations

import argparse
import random
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

ROLES = [("clerk", 5_000, 10), ("manager", 25_000, 8), ("director", 100_000, 5), ("cfo", 500_000, 2)]
DEPARTMENTS = ["Procurement", "Finance", "Operations", "IT", "Facilities"]
COUNTRIES = ["US", "UK", "DE", "IN", "SG", "AE"]
YEAR = 2025

# (rule_id, count, record_type)
INJECTIONS = [
    ("duplicate_payment", 8, "payment"),
    ("invoice_po_mismatch", 8, "invoice"),
    ("segregation_of_duties", 8, "payment"),
    ("approval_limit_breach", 8, "payment"),
    ("off_hours_posting", 8, "journal_entry"),
    ("unrecorded_payment", 6, "payment"),
]
GHOST_COUNT = 5


def _business_time(rng: random.Random, day: datetime) -> datetime:
    """Move `day` to the next weekday and pick a time between 09:00 and 16:59."""
    day = day.replace(hour=0, minute=0, second=0, microsecond=0)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day + timedelta(hours=rng.randint(9, 16), minutes=rng.randint(0, 59))


def _amount(rng: random.Random) -> float:
    value = min(max(rng.lognormvariate(8.0, 0.9), 200), 60_000)
    value = round(value, 2)
    return value + 0.37 if value == int(value) else value


def generate(pos: int = 600, seed: int = 42) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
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
        invoices.append({"invoice_id": inv_id, "po_id": po_id, "vendor_id": vendor,
                         "amount": amount, "invoice_date": invoice_date.date()})
        payments.append({"payment_id": pay_id, "invoice_id": inv_id, "vendor_id": vendor,
                         "amount": amount, "paid_at": paid_at, "created_by": creator,
                         "approved_by": approver_for(amount, creator)})
        journal.append({"entry_id": f"JE{n:05d}", "payment_id": pay_id, "account": "AP-2000",
                        "debit": amount, "credit": 0.0,
                        "posted_at": paid_at + timedelta(minutes=rng.randint(5, 60)),
                        "posted_by": rng.choice(finance)})

    pay_idx = {p["payment_id"]: i for i, p in enumerate(payments)}
    inv_idx = {i["invoice_id"]: n for n, i in enumerate(invoices)}
    je_idx = {j["payment_id"]: n for n, j in enumerate(journal)}

    # Each anomaly goes into a different clean payment, so labels never overlap.
    free = list(range(len(payments)))
    rng.shuffle(free)

    def take(count: int, where=lambda p: True) -> list[dict]:
        picked = [i for i in free if where(payments[i])][:count]
        for i in picked:
            free.remove(i)
        return [payments[i] for i in picked]

    labels: list[tuple[str, str, str, str]] = []

    def label(rule: str, rtype: str, rid: str, note: str):
        labels.append((rule, rtype, rid, note))

    # Pools that need a specific amount are drawn first.
    breach = take(8, lambda p: p["amount"] > 5_000)
    sod = take(8, lambda p: p["amount"] <= 25_000)
    dup = take(8)
    mismatch = take(8)
    offhours = take(8)
    unrecorded = take(6)

    for p in dup:
        copy_n = len(payments) + 1
        paid_at = _business_time(rng, p["paid_at"] + timedelta(days=rng.randint(1, 5)))
        new = {**p, "payment_id": f"PAY{copy_n:05d}", "paid_at": paid_at}
        payments.append(new)
        journal.append({"entry_id": f"JE{copy_n:05d}", "payment_id": new["payment_id"],
                        "account": "AP-2000", "debit": p["amount"], "credit": 0.0,
                        "posted_at": paid_at + timedelta(minutes=rng.randint(5, 60)),
                        "posted_by": rng.choice(finance)})
        label("duplicate_payment", "payment", new["payment_id"], f"copy of {p['payment_id']}")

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

    for p in unrecorded:
        journal.pop(next(n for n, j in enumerate(journal) if j["payment_id"] == p["payment_id"]))
        label("unrecorded_payment", "payment", p["payment_id"], "no journal entry")

    for g in range(GHOST_COUNT):
        vid = f"V{61 + g:03d}"
        created = _business_time(rng, datetime(YEAR, rng.randint(6, 11), rng.randint(1, 28)))
        vendors.append({"vendor_id": vid, "name": f"Vendor {61 + g} Ltd", "country": rng.choice(COUNTRIES),
                        "bank_account": f"{rng.randint(10**9, 10**10 - 1)}", "created_at": created})
        amount = _amount(rng)
        creator = rng.choice(creators)
        paid_at = _business_time(rng, created + timedelta(days=rng.randint(2, 15)))
        n = len(payments) + 1
        payments.append({"payment_id": f"PAY{n:05d}", "invoice_id": None, "vendor_id": vid,
                         "amount": amount, "paid_at": paid_at, "created_by": creator,
                         "approved_by": approver_for(amount, creator)})
        journal.append({"entry_id": f"JE{n:05d}", "payment_id": f"PAY{n:05d}", "account": "AP-2000",
                        "debit": amount, "credit": 0.0,
                        "posted_at": paid_at + timedelta(minutes=rng.randint(5, 60)),
                        "posted_by": rng.choice(finance)})
        label("ghost_vendor", "payment", f"PAY{n:05d}", "vendor has no purchase orders")

    logs = []
    for p in payments:
        for action, user, ts in (("payment_create", p["created_by"], p["paid_at"] - timedelta(hours=1)),
                                 ("payment_approve", p["approved_by"], p["paid_at"] - timedelta(minutes=30))):
            logs.append({"log_id": f"LOG{len(logs) + 1:06d}", "ts": ts, "user_id": user, "action": action,
                         "entity_type": "payment", "entity_id": p["payment_id"], "detail": ""})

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
        [(f"A{n:03d}", *row) for n, row in enumerate(labels, 1)],
        columns=["anomaly_id", "rule_id", "record_type", "record_id", "note"],
    )
    return frames, answer_key


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pos", type=int, default=600)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", default="out")
    args = parser.parse_args()

    frames, labels = generate(args.pos, args.seed)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, df in frames.items():
        df.to_csv(out / f"{name}.csv", index=False)
    labels.to_csv(out / "labels.csv", index=False)
    print(f"wrote {sum(len(d) for d in frames.values())} rows and {len(labels)} labels to {out}/")


if __name__ == "__main__":
    main()
