"""Plain-English explanation for each finding, built from its evidence."""

TEMPLATES = {
    "duplicate_payment": {
        "same_amount": (
            "Payment {payment_id} to vendor {vendor_id} for {amount:,.2f} was made {days_apart} days after "
            "{original_payment_id} for the same amount. {reason}"),
        "same_invoice": (
            "Payment {payment_id} ({amount:,.2f}) is a further payment against invoice {invoice_id}, already "
            "paid by {original_payment_id} {days_apart} days earlier. The invoice has now been paid more than "
            "its amount."),
        "rekeyed_invoice": (
            "Payment {payment_id} ({amount:,.2f}) pays invoice {invoice_id}, whose number matches invoice "
            "{original_invoice_id}, already paid by {original_payment_id}. It looks like the same invoice "
            "entered again under a varied number."),
    },
    "segregation_of_duties": (
        "Payment {payment_id} ({amount:,.2f}) was created and approved by the same person, {created_by}."),
    "approval_limit_breach": (
        "Payment {payment_id} ({amount:,.2f}) was approved by {approved_by}, whose approval limit is "
        "{approval_limit:,.2f}."),
    "ghost_vendor": (
        "Payment {payment_id} ({amount:,.2f}) went to vendor {vendor_id}, which has no purchase orders."),
    "invoice_po_mismatch": (
        "Invoice {invoice_id} is {variance_pct}% away from purchase order {po_id} "
        "({invoice_amount:,.2f} against {po_amount:,.2f})."),
    "unrecorded_payment": (
        "Payment {payment_id} ({amount:,.2f}, paid {paid_at}) has no journal entry."),
    "off_hours_posting": (
        "Journal entry {entry_id} for payment {payment_id} was posted at {posted_at} ({reason})."),
    "split_payment": (
        "Payment {payment_id} to vendor {vendor_id} is one of {parts} payments totalling {total:,.2f} within "
        "{span_days} days. Each fits its approver's limit, but together they exceed the highest limit of "
        "{approval_limit:,.2f}."),
    "round_amount": (
        "Payment {payment_id} to vendor {vendor_id} is an exact round sum of {amount:,.2f} and is not part of "
        "a recurring series."),
    "bank_change_before_payment": (
        "Payment {payment_id} ({amount:,.2f}) to vendor {vendor_id} was made {hours_before} hours after the "
        "vendor's bank details were changed by {changed_by}."),
    "approval_log_mismatch": (
        "Payment {payment_id} ({amount:,.2f}) is recorded as approved by {approved_by}, but {reason}."),
    "approval_after_payment": (
        "Payment {payment_id} ({amount:,.2f}) was paid on {paid_at} but its approval was logged "
        "{days_late} days later, on {approved_at}."),
    "employee_vendor_match": (
        "Vendor {vendor_id} is paid into a bank account ending {account_ending}, which is also the account of "
        "employee {employee_id}. The vendor received {payment_count} payments totalling {total_paid:,.2f}."),
    "payment_outlier": (
        "Payment {payment_id} to vendor {vendor_id} ({amount:,.2f}) is unusual compared with the other "
        "{payments} payments in this dataset: {reason}. This is a statistical outlier with confidence "
        "{confidence:.2f}, not a rule breach."),
}


def explain(finding: dict) -> str:
    template = TEMPLATES.get(finding["rule_id"])
    if template is None:
        return f"{finding['rule_id']} flagged {finding['record_type']} {finding['record_id']}."
    if isinstance(template, dict):  # one template per way the rule can match
        template = template.get(finding["evidence"].get("match")) or next(iter(template.values()))
    try:
        return template.format(**finding["evidence"])
    except (KeyError, ValueError):
        return f"{finding['rule_id']} flagged {finding['record_type']} {finding['record_id']}."
