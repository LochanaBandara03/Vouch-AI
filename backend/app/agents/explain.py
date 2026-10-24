"""Plain-English explanation for each finding, built from its evidence."""

TEMPLATES = {
    "duplicate_payment": (
        "Payment {payment_id} to vendor {vendor_id} for {amount:,.2f} was made {days_apart} days after "
        "{original_payment_id} for the same amount. It may be a duplicate."),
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
}


def explain(finding: dict) -> str:
    template = TEMPLATES.get(finding["rule_id"])
    if template is None:
        return f"{finding['rule_id']} flagged {finding['record_type']} {finding['record_id']}."
    try:
        return template.format(**finding["evidence"])
    except (KeyError, ValueError):
        return f"{finding['rule_id']} flagged {finding['record_type']} {finding['record_id']}."
