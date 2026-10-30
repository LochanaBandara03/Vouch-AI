"""Uploadable tables and their columns. Kinds: text, num, ts (timestamp), date."""

TABLES: dict[str, dict[str, str]] = {
    "employees": {"employee_id": "text", "name": "text", "department": "text", "role": "text",
                  "approval_limit": "num", "bank_account": "text"},
    "vendors": {"vendor_id": "text", "name": "text", "country": "text", "bank_account": "text",
                "created_at": "ts"},
    "purchase_orders": {"po_id": "text", "vendor_id": "text", "created_by": "text", "amount": "num",
                        "created_at": "ts"},
    "invoices": {"invoice_id": "text", "invoice_number": "text", "po_id": "text", "vendor_id": "text",
                 "amount": "num", "invoice_date": "date"},
    "payments": {"payment_id": "text", "invoice_id": "text", "vendor_id": "text", "amount": "num",
                 "paid_at": "ts", "created_by": "text", "approved_by": "text"},
    "journal_entries": {"entry_id": "text", "payment_id": "text", "account": "text", "debit": "num",
                        "credit": "num", "posted_at": "ts", "posted_by": "text"},
    "audit_logs": {"log_id": "text", "ts": "ts", "user_id": "text", "action": "text",
                   "entity_type": "text", "entity_id": "text", "detail": "text"},
}

# Columns an upload may leave out. They are stored as null, and the rules that need them stay quiet.
OPTIONAL_COLUMNS: dict[str, set[str]] = {"invoices": {"invoice_number"}, "employees": {"bank_account"}}

# Tables every audit needs; audit_logs is optional.
REQUIRED = [t for t in TABLES if t != "audit_logs"]
