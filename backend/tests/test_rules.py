"""Edge cases for the rules that the seeded answer key does not isolate."""
import pandas as pd

from app.agents.explain import explain
from app.rules.financial import (
    _invoice_key, approval_after_payment, approval_log_mismatch, bank_change_before_payment, duplicate_payment,
    employee_vendor_match, round_amount, split_payment,
)

EMPLOYEES = pd.DataFrame([
    {"employee_id": "E1", "approval_limit": 25_000.0},
    {"employee_id": "E2", "approval_limit": 100_000.0},
])


def payments(*rows):
    cols = ["payment_id", "invoice_id", "vendor_id", "amount", "paid_at", "created_by", "approved_by"]
    df = pd.DataFrame(rows, columns=cols)
    df["paid_at"] = pd.to_datetime(df["paid_at"])
    return df


def logs(*rows):
    df = pd.DataFrame(rows, columns=["log_id", "ts", "user_id", "action", "entity_type", "entity_id", "detail"])
    df["ts"] = pd.to_datetime(df["ts"])
    return df


def invoices(*rows):
    return pd.DataFrame(rows, columns=["invoice_id", "invoice_number", "vendor_id", "amount"])


def test_invoice_keys_ignore_case_separators_and_leading_zeros():
    assert _invoice_key("001234") == _invoice_key("1234") == _invoice_key("001-234") == "1234"
    assert _invoice_key("ab-12") == "AB12"
    assert _invoice_key(None) == _invoice_key(float("nan")) == ""


def test_duplicate_reports_the_strongest_match_once_per_payment():
    p = payments(("P1", "I1", "V1", 900.10, "2025-03-03 10:00", "C1", "E1"),
                 ("P2", "I1", "V1", 900.10, "2025-03-05 10:00", "C1", "E1"),   # same invoice, in window
                 ("P3", "I2", "V2", 500.10, "2025-03-03 10:00", "C1", "E1"),
                 ("P4", "I3", "V2", 500.10, "2025-03-25 10:00", "C1", "E1"),   # re-keyed, out of window
                 ("P5", "I4", "V3", 300.10, "2025-03-03 10:00", "C1", "E1"),
                 ("P6", "I4", "V3", 300.10, "2025-03-28 10:00", "C1", "E1"))   # same invoice, late
    i = invoices(("I1", "000777", "V1", 900.10), ("I2", "004410", "V2", 500.10),
                 ("I3", "4410", "V2", 500.10), ("I4", "000900", "V3", 300.10))
    found = {f["record_id"]: f["evidence"]["match"] for f in duplicate_payment({"payments": p, "invoices": i})}
    assert found == {"P2": "same_invoice", "P4": "rekeyed_invoice", "P6": "same_invoice"}


def test_duplicate_leaves_instalments_that_add_up_to_the_invoice():
    p = payments(("P1", "I1", "V1", 400.00, "2025-03-03 10:00", "C1", "E1"),
                 ("P2", "I1", "V1", 600.10, "2025-03-25 10:00", "C1", "E1"))
    i = invoices(("I1", "000777", "V1", 1000.10))
    assert duplicate_payment({"payments": p, "invoices": i}) == []
    assert duplicate_payment({"payments": p, "invoices": i.drop(columns="invoice_number")}) == []


def same_amount_case(second_invoice: dict, second_po: dict | None = None, second_invoice_id="I2"):
    """P1 pays I1 on PO1; P2, two days later, pays the same vendor the same amount on `second_invoice_id`."""
    p = payments(("P1", "I1", "V1", 900.10, "2025-03-03 10:00", "C1", "E1"),
                 ("P2", second_invoice_id, "V1", 900.10, "2025-03-05 10:00", "C1", "E1"))
    i = pd.DataFrame([{"invoice_id": "I1", "invoice_number": "000777", "po_id": "PO1", "vendor_id": "V1",
                       "amount": 900.10, "invoice_date": "2025-02-10"},
                      {"invoice_id": "I2", "invoice_number": "000912", "po_id": "PO2", "vendor_id": "V1",
                       "amount": 900.10, "invoice_date": "2025-02-14", **second_invoice}])
    i["invoice_date"] = pd.to_datetime(i["invoice_date"])
    po = pd.DataFrame([{"po_id": "PO1", "vendor_id": "V1", "amount": 900.10},
                       {"po_id": "PO2", "vendor_id": "V1", "amount": 900.10, **(second_po or {})}])
    found = duplicate_payment({"payments": p, "invoices": i, "purchase_orders": po})
    assert [f["record_id"] for f in found] == ["P2"] and found[0]["evidence"]["match"] == "same_amount"
    return found[0]


def test_same_amount_on_its_own_invoice_and_po_is_kept_as_an_unreviewed_repeat_order():
    f = same_amount_case({})
    assert (f["severity"], f["requires_review"], f["evidence"]["link"]) == ("medium", False, None)
    assert (f["evidence"]["invoice_id"], f["evidence"]["original_invoice_id"]) == ("I2", "I1")
    assert "repeat order" in explain(f)


def test_same_amount_tied_to_one_bill_stays_high():
    cases = {
        "missing_invoice": same_amount_case({}, second_invoice_id=None),
        "missing_po": same_amount_case({"po_id": None}),
        "same_po": same_amount_case({"po_id": "PO1"}),
        "same_invoice_date": same_amount_case({"invoice_date": "2025-02-10"}),
    }
    for link, f in cases.items():
        assert (f["severity"], f["requires_review"], f["evidence"]["link"]) == ("high", True, link), link
        assert f["evidence"]["reason"] in explain(f)
    assert cases["missing_invoice"]["evidence"]["invoice_id"] is None


def test_same_amount_on_one_po_that_covers_both_invoices_is_a_repeat_order():
    f = same_amount_case({"po_id": "PO1"}, second_po=None)
    # PO1 orders 900.10 and is billed 1,800.20: over-billed, so high. A PO big enough for both is not.
    assert f["evidence"]["link"] == "same_po"
    p = payments(("P1", "I1", "V1", 900.10, "2025-03-03 10:00", "C1", "E1"),
                 ("P2", "I2", "V1", 900.10, "2025-03-05 10:00", "C1", "E1"))
    i = pd.DataFrame([{"invoice_id": "I1", "po_id": "PO1", "vendor_id": "V1", "amount": 900.10},
                      {"invoice_id": "I2", "po_id": "PO1", "vendor_id": "V1", "amount": 900.10}])
    po = pd.DataFrame([{"po_id": "PO1", "vendor_id": "V1", "amount": 1_800.20}])
    [f] = duplicate_payment({"payments": p, "invoices": i, "purchase_orders": po})
    assert (f["severity"], f["evidence"]["link"]) == ("medium", None)


def test_same_amount_stays_high_when_documents_cannot_be_checked():
    p = payments(("P1", "I1", "V1", 900.10, "2025-03-03 10:00", "C1", "E1"),
                 ("P2", "I2", "V1", 900.10, "2025-03-05 10:00", "C1", "E1"))
    [f] = duplicate_payment({"payments": p})
    assert (f["severity"], f["evidence"]["link"]) == ("high", "missing_invoice")
    no_po_column = invoices(("I1", "000777", "V1", 900.10), ("I2", "000912", "V1", 900.10))
    [f] = duplicate_payment({"payments": p, "invoices": no_po_column})
    assert (f["severity"], f["evidence"]["link"]) == ("high", "missing_po")


def test_equal_instalments_of_one_invoice_are_not_queued():
    p = payments(("P1", "I1", "V1", 500.05, "2025-03-03 10:00", "C1", "E1"),
                 ("P2", "I1", "V1", 500.05, "2025-03-05 10:00", "C1", "E1"))
    i = pd.DataFrame([{"invoice_id": "I1", "po_id": "PO1", "vendor_id": "V1", "amount": 1_000.10}])
    [f] = duplicate_payment({"payments": p, "invoices": i})
    assert (f["severity"], f["requires_review"], f["evidence"]["link"]) == ("medium", False, None)


def test_employee_vendor_match_needs_a_shared_account_and_a_payment():
    employees = pd.DataFrame([{"employee_id": "E1", "approval_limit": 5_000.0, "bank_account": "111"},
                              {"employee_id": "E2", "approval_limit": 5_000.0, "bank_account": None}])
    vendors = pd.DataFrame([{"vendor_id": "V1", "bank_account": "111"}, {"vendor_id": "V2", "bank_account": "111"},
                            {"vendor_id": "V3", "bank_account": "222"}])
    p = payments(("P1", "I1", "V1", 100.10, "2025-03-03 10:00", "C1", "E1"),
                 ("P2", "I2", "V3", 100.10, "2025-03-03 10:00", "C1", "E1"))
    found = employee_vendor_match({"employees": employees, "vendors": vendors, "payments": p})
    assert [(f["record_type"], f["record_id"], f["evidence"]["employee_id"]) for f in found] == [("vendor", "V1", "E1")]
    old_upload = employees.drop(columns="bank_account")
    assert employee_vendor_match({"employees": old_upload, "vendors": vendors, "payments": p}) == []


def test_split_flags_the_part_that_crosses_the_limit_once():
    p = payments(("P1", "I1", "V1", 15_000.10, "2025-03-03 10:00", "C1", "E1"),
                 ("P2", "I1", "V1", 14_000.20, "2025-03-05 10:00", "C1", "E1"),
                 ("P3", "I1", "V1", 1_000.30, "2025-03-06 10:00", "C1", "E1"))
    found = split_payment({"payments": p, "employees": EMPLOYEES})
    assert [f["record_id"] for f in found] == ["P2"]
    assert found[0]["evidence"]["part_ids"] == ["P1", "P2"]


def test_split_ignores_parts_outside_the_window_and_approvers_whose_limit_covers_the_total():
    late = payments(("P1", "I1", "V1", 15_000.10, "2025-03-03 10:00", "C1", "E1"),
                    ("P2", "I1", "V1", 14_000.20, "2025-03-20 10:00", "C1", "E1"))
    covered = payments(("P1", "I1", "V1", 15_000.10, "2025-03-03 10:00", "C1", "E2"),
                       ("P2", "I1", "V1", 14_000.20, "2025-03-05 10:00", "C1", "E2"))
    assert split_payment({"payments": late, "employees": EMPLOYEES}) == []
    assert split_payment({"payments": covered, "employees": EMPLOYEES}) == []


def test_split_leaves_an_exact_repeat_to_the_duplicate_rule():
    p = payments(("P1", "I1", "V1", 15_000.10, "2025-03-03 10:00", "C1", "E1"),
                 ("P2", "I1", "V1", 15_000.10, "2025-03-05 10:00", "C1", "E1"))
    assert split_payment({"payments": p, "employees": EMPLOYEES}) == []


def test_round_amount_skips_recurring_charges():
    rent = [(f"R{m}", f"I{m}", "V9", 12_000.0, f"2025-{m:02d}-01 10:00", "C1", "E1") for m in range(1, 4)]
    p = payments(*rent, ("P1", "I9", "V1", 7_000.0, "2025-05-01 10:00", "C1", "E1"),
                 ("P2", "I8", "V1", 7_000.5, "2025-05-02 10:00", "C1", "E1"))
    assert [f["record_id"] for f in round_amount({"payments": p})] == ["P1"]


def test_log_rules_are_silent_without_audit_logs():
    p = payments(("P1", "I1", "V1", 100.10, "2025-03-03 10:00", "C1", "E1"))
    for rule in (bank_change_before_payment, approval_log_mismatch, approval_after_payment):
        assert rule({"payments": p}) == []
        assert rule({"payments": p, "audit_logs": logs()}) == []


def test_approval_log_mismatch_accepts_documented_delegation_only():
    p = payments(("P1", "I1", "V1", 100.10, "2025-03-03 10:00", "C1", "E1"),
                 ("P2", "I2", "V1", 200.10, "2025-03-03 11:00", "C1", "E1"),
                 ("P3", "I3", "V1", 300.10, "2025-03-03 12:00", "C1", "E1"),
                 ("P4", "I4", "V1", 400.10, "2025-03-03 13:00", "C1", "E1"))
    l = logs(("L1", "2025-03-03 09:30", "E1", "payment_approve", "payment", "P1", ""),
             ("L2", "2025-03-03 10:30", "E2", "payment_approve", "payment", "P2", "delegated by E1"),
             ("L3", "2025-03-03 11:30", "E2", "payment_approve", "payment", "P3", ""))
    found = {f["record_id"]: f["evidence"]["reason"] for f in approval_log_mismatch({"payments": p, "audit_logs": l})}
    assert found == {"P3": "the system log shows E2 approving it", "P4": "the system log has no approval for it"}


def test_approval_after_payment_and_bank_change_windows():
    p = payments(("P1", "I1", "V1", 100.10, "2025-03-03 10:00", "C1", "E1"),
                 ("P2", "I2", "V2", 200.10, "2025-03-10 10:00", "C1", "E1"))
    l = logs(("L1", "2025-03-05 10:00", "E1", "payment_approve", "payment", "P1", ""),
             ("L2", "2025-03-10 09:30", "E1", "payment_approve", "payment", "P2", ""),
             ("L3", "2025-03-02 10:00", "E9", "vendor_bank_change", "vendor", "V1", ""),
             ("L4", "2025-03-01 10:00", "E9", "vendor_bank_change", "vendor", "V2", ""))
    frames = {"payments": p, "audit_logs": l}
    late = approval_after_payment(frames)
    assert [f["record_id"] for f in late] == ["P1"] and late[0]["evidence"]["days_late"] == 2.0
    bank = bank_change_before_payment(frames)
    assert [f["record_id"] for f in bank] == ["P1"] and bank[0]["evidence"]["hours_before"] == 24.0
