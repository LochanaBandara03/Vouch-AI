"""Bill document status lifecycle and allowed transitions."""
from __future__ import annotations

STATUSES = ("uploaded", "extracting", "needs_review", "confirmed", "rejected", "failed")
TERMINAL = frozenset({"confirmed", "rejected"})

_MOVES = {
    "uploaded": {"extracting", "failed"},
    "extracting": {"needs_review", "failed"},
    "needs_review": {"confirmed", "rejected", "extracting"},
    "failed": {"extracting"},
}

TRANSITIONS: dict[str, frozenset[str]] = {
    s: frozenset(_MOVES.get(s, set())) for s in STATUSES
}


class IllegalBillTransition(Exception):
    pass


def check_transition(current: str | None, target: str) -> None:
    if target not in TRANSITIONS.get(current, frozenset()):
        raise IllegalBillTransition(f"{current} -> {target}")
