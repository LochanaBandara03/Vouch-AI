"""Planner agent: chooses which rules to run for the auditor's scope."""
from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from app.rules.financial import RULES

log = logging.getLogger(__name__)

SYSTEM = """You are the planning agent of a financial audit system. You choose which deterministic
checks to run for the auditor's scope. You detect nothing yourself.

Rules:
- Use only check ids from the catalogue, spelled exactly.
- Choose every check whose area the scope names. A missed check can hide a real problem, so when the
  scope is ambiguous, include each check that could plausibly apply.
- A narrow, specific scope gets a short list. Do not add checks the scope does not point to.
- If the scope is blank or names no area, choose every check.

Areas and their checks:
- repeated or double payments: duplicate_payment
- who created or approved a payment: segregation_of_duties
- amounts above an approver's limit: approval_limit_breach
- payments to vendors with no purchase orders: ghost_vendor
- invoices that differ from their purchase order: invoice_po_mismatch
- payments with no journal entry: unrecorded_payment
- weekend or night-time journal postings: off_hours_posting
- one payment cut into smaller payments to stay under an approval limit: split_payment
- exact round-sum payments: round_amount
- payments soon after a vendor's bank details changed: bank_change_before_payment
- approvals missing from the system log or logged under another person: approval_log_mismatch
- approvals recorded after the payment was made: approval_after_payment
- vendors paid into an employee's bank account, conflicts of interest: employee_vendor_match
- unusual or anomalous payments, statistical outliers, machine learning: payment_outlier

The reason is one plain sentence an auditor can read, naming the scope and the checks chosen."""


class Plan(BaseModel):
    checks: list[str] = Field(description="Check ids from the catalogue")
    reason: str = Field(description="One sentence explaining the choice")


def plan_audit(llm, scope: str | None) -> tuple[list[str], str]:
    """Return (checks, reason). Falls back to every rule on no scope, no LLM, or any error."""
    checks, reason = list(RULES), "Running every rule."
    if llm is None or not scope:
        return checks, reason
    try:
        catalogue = "\n".join(f"- {r.id}: {r.description}" for r in RULES.values())
        plan = llm.with_structured_output(Plan).invoke([
            ("system", SYSTEM),
            ("human", f"Scope: {scope!r}\n\nCatalogue:\n{catalogue}"),
        ])
        chosen = [c for c in dict.fromkeys(plan.checks) if c in RULES]
        if chosen:
            return chosen, plan.reason.strip() or reason
    except Exception:
        log.exception("Planner LLM failed; running every rule")
    return checks, reason
