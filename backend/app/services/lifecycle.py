"""Run status lifecycle: the statuses, the moves between them, and the sets the API and UI rely on."""
from __future__ import annotations

STATUSES = (
    "queued", "planning", "detecting", "awaiting_review",
    "resuming", "reporting", "completed", "failed",
)
TERMINAL = frozenset({"completed", "failed"})
ACTIVE = frozenset({"queued", "planning", "detecting", "resuming", "reporting"})
COUNTED_STATUSES = frozenset({"awaiting_review", "resuming", "reporting", "completed"})

# Finding statuses. Only pending_review holds a run in awaiting_review (see runs.claim_resume).
# 'suppressed' is neither open nor confirmed: the finding was saved but matched a reviewer suppression.
FINDING_STATUSES = ("open", "pending_review", "approved", "rejected", "suppressed")
HOLDS_RUN = frozenset({"pending_review"})
NOT_OPEN = frozenset({"approved", "rejected", "suppressed"})

_MOVES = {
    "queued": {"planning"},
    "planning": {"detecting"},
    "detecting": {"awaiting_review", "reporting"},
    "awaiting_review": {"resuming"},
    "resuming": {"reporting"},
    "reporting": {"completed"},
}
TRANSITIONS: dict[str, frozenset[str]] = {
    s: frozenset(_MOVES.get(s, set()) | (set() if s in TERMINAL else {"failed"})) for s in STATUSES
}


class IllegalTransition(Exception):
    pass


def check_transition(current: str | None, target: str) -> None:
    if target not in TRANSITIONS.get(current, frozenset()):
        raise IllegalTransition(f"{current} -> {target}")


def sources_for(target: str) -> list[str]:
    return [s for s in STATUSES if target in TRANSITIONS[s]]


def with_flags(run: dict) -> dict:
    return {**run, "active": run["status"] in ACTIVE, "findings_counted": run["status"] in COUNTED_STATUSES}
