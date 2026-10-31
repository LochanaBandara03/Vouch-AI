"""Reviewer suppressions: "stop flagging things like this one".

A reviewer who rejects a finding may ask to suppress similar ones. A suppression is a rule id plus a
match key taken from the finding's evidence. The detector saves a new finding whose key equals an
active suppression of the same org with status 'suppressed' (never deleted, still visible). Matching
is a pure function; the database helpers sit at the bottom. Every query is scoped by org_id.

Only rules in MATCH_KEYS can be suppressed. Money-movement and fraud-pattern rules (segregation_of_duties,
approval_limit_breach, ghost_vendor, bank_change_before_payment, employee_vendor_match, split_payment, ...)
are deliberately absent, so no flag and no stored row can ever suppress them.

Rules sequential_invoice_numbers and just_under_limit do not exist yet. Add their keys here when they do.
"""
from __future__ import annotations

from typing import Callable

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool


def _amount(value) -> float | None:
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def _repeat_order_only(evidence: dict) -> dict | None:
    """duplicate_payment: only the same_amount look-alike (a likely repeat order) can be suppressed. A
    same_invoice (overpaid invoice) or rekeyed_invoice match is a real duplicate and never has a key, so it
    can neither create a suppression nor be hidden by an old or hand-made row with the same vendor and amount."""
    return _vendor_amount(evidence) if evidence.get("match") == "same_amount" else None


def _vendor_amount(evidence: dict) -> dict | None:
    vendor, amount = evidence.get("vendor_id"), _amount(evidence.get("amount"))
    return {"vendor_id": str(vendor), "amount": amount} if vendor not in (None, "") and amount is not None else None


MATCH_KEYS: dict[str, Callable[[dict], dict | None]] = {
    "duplicate_payment": _repeat_order_only,
    "round_amount": _vendor_amount,
}

NOT_SUPPORTED = "This rule cannot be suppressed. Only duplicate_payment (repeat orders) and round_amount can."
NOT_REPEAT_ORDER = "Only repeat-order matches (same_amount) can be suppressed."
NO_KEY = "The finding does not carry the evidence needed to build a match key."


def match_key(rule_id: str, evidence: dict) -> dict | None:
    """The match key for a finding, or None when the rule cannot be suppressed or the evidence lacks a field."""
    build = MATCH_KEYS.get(rule_id)
    return build(evidence or {}) if build else None


def find_suppression(finding: dict, suppressions: list[dict], org_id) -> dict | None:
    """The first suppression of this org whose rule and key equal the finding's, else None."""
    key = match_key(finding["rule_id"], finding.get("evidence") or {})
    if key is None:
        return None
    for s in suppressions:
        if str(s.get("org_id")) != str(org_id) or s["rule_id"] != finding["rule_id"]:
            continue
        stored = s.get("match") or {}
        if stored == key:
            return s
    return None


def apply_suppressions(findings: list[dict], suppressions: list[dict], org_id) -> int:
    """Mark matching findings suppressed in place (they are saved with status 'suppressed' and need no
    review). Returns how many were marked."""
    marked = 0
    for f in findings:
        s = find_suppression(f, suppressions, org_id)
        if s is not None:
            f.update(suppressed=True, suppression_id=s.get("id"), requires_review=False)
            marked += 1
    return marked


def add_posters(findings: list[dict], frames) -> None:
    """Add `posted_by` to off_hours_posting evidence, from the journal entry. Adds a key only. Not used for
    suppression any more (off_hours_posting is not suppressible); kept because the detector still calls it."""
    j = frames.get("journal_entries")
    if j is None or "posted_by" not in j:
        return
    posters = j.drop_duplicates("entry_id").set_index("entry_id")["posted_by"]
    for f in findings:
        if f["rule_id"] == "off_hours_posting":
            poster = posters.get(f["evidence"].get("entry_id"))
            if poster is not None and poster == poster:  # not NaN
                f["evidence"]["posted_by"] = str(poster)


# Database -------------------------------------------------------------------------------------------

def active_suppressions(pool: ConnectionPool, org_id) -> list[dict]:
    with pool.connection() as conn:
        return conn.execute(
            "select id, org_id, rule_id, match from suppressions where org_id = %s", (org_id,)).fetchall()


def create_from_rejection(pool: ConnectionPool, org_id, user_id, finding: dict, reason: str | None) -> dict:
    """Insert a suppression for a rejected finding. Returns {suppression_created, suppression_id?, suppression_reason?}.
    `finding` has id, run_id, rule_id, evidence. Never raises for an unsupported rule or a duplicate key."""
    rule_id, evidence = finding["rule_id"], dict(finding.get("evidence") or {})
    if rule_id not in MATCH_KEYS:
        return {"suppression_created": False, "suppression_reason": NOT_SUPPORTED}
    if rule_id == "duplicate_payment" and evidence.get("match") != "same_amount":
        return {"suppression_created": False, "suppression_reason": NOT_REPEAT_ORDER}
    key = match_key(rule_id, evidence)
    if key is None:
        return {"suppression_created": False, "suppression_reason": NO_KEY}
    with pool.connection() as conn:
        existing = conn.execute(
            "select id from suppressions where org_id = %s and rule_id = %s and match = %s",
            (org_id, rule_id, Jsonb(key))).fetchone()
        if existing:
            return {"suppression_created": False, "suppression_id": existing["id"],
                    "suppression_reason": "An identical suppression already exists."}
        row = conn.execute(
            "insert into suppressions (org_id, rule_id, match, reason, created_by) "
            "values (%s, %s, %s, %s, %s) returning id",
            (org_id, rule_id, Jsonb(key), reason, user_id)).fetchone()
    return {"suppression_created": True, "suppression_id": row["id"]}


def list_suppressions(pool: ConnectionPool, org_id) -> list[dict]:
    with pool.connection() as conn:
        return conn.execute(
            "select s.id, s.rule_id, s.match, s.reason, s.created_by, p.email as created_by_email, s.created_at, "
            "(select count(*) from findings f where f.org_id = s.org_id and f.suppression_id = s.id) "
            "as suppressed_count "
            "from suppressions s left join profiles p on p.id = s.created_by "
            "where s.org_id = %s order by s.created_at desc, s.id", (org_id,)).fetchall()


def delete_suppression(pool: ConnectionPool, org_id, suppression_id) -> bool:
    """Old findings keep status 'suppressed'; only future audits are affected."""
    with pool.connection() as conn:
        row = conn.execute(
            "delete from suppressions where id = %s and org_id = %s returning id",
            (suppression_id, org_id)).fetchone()
    return row is not None
