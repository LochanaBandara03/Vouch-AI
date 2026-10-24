"""Planner agent: chooses which rules to run for the auditor's scope."""
from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from app.rules.financial import RULES

log = logging.getLogger(__name__)

SYSTEM = (
    "You are the planning agent of a financial audit system. Given the auditor's scope, "
    "select which deterministic checks to run from the catalogue. Use only ids from the "
    "catalogue. If the scope is vague, choose every check. You do not detect anything "
    "yourself; you only choose."
)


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
