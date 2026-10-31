"""Smoothed reviewer reject rate per (rule_id, match) cell. The caller supplies the labelled rows;
this module never queries the database.

Only decisions made one at a time count: a row needs status 'approved' or 'rejected' and
review_mode 'single'. Rows from POST /findings/review-all ('bulk') and rows with no review_mode
(reviewed before the column existed, so bulk cannot be ruled out) are ignored.

    org rate   p0   = (R + 1) / (N + 2)              Beta(1, 1) prior on the org-wide rate
    cell rate  p    = (r + 2 * p0) / (n + 2)         a prior of weight 2 (the weight of Beta(1, 1))
                                                     centred on p0, so sparse cells sit near p0

A cell is shown only with 5 or more labels. The prior supplies reason text; it never hides, ranks
out or decides a finding, and never changes the score, p_confirm or the queue order.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping

MIN_LABELS = 5
PRIOR_WEIGHT = 2.0

Cell = tuple[str, str | None]


@dataclass(frozen=True)
class CellPrior:
    rule_id: str
    match: str | None
    labels: int
    rejected: int
    rate: float
    org_rate: float

    @property
    def shown(self) -> bool:
        return self.labels >= MIN_LABELS


@dataclass(frozen=True)
class PriorTable:
    org_labels: int
    org_rejected: int
    org_rate: float
    cells: dict[Cell, CellPrior]

    def get(self, rule_id: str, match: str | None = None) -> CellPrior:
        return self.cells.get((rule_id, match)) or CellPrior(rule_id, match, 0, 0, self.org_rate, self.org_rate)


def cell_of(row: Mapping) -> Cell:
    match = row.get("match")
    if match is None:
        match = (row.get("evidence") or {}).get("match")
    return row["rule_id"], match


def _counts(row: Mapping) -> bool:
    return row.get("review_mode") == "single" and row.get("status") in ("approved", "rejected")


def reject_priors(rows: Iterable[Mapping]) -> PriorTable:
    tally: dict[Cell, list[int]] = {}
    for row in rows:
        if _counts(row):
            t = tally.setdefault(cell_of(row), [0, 0])
            t[0] += 1
            t[1] += row["status"] == "rejected"
    n_all = sum(t[0] for t in tally.values())
    r_all = sum(t[1] for t in tally.values())
    p0 = (r_all + 1) / (n_all + 2)
    cells = {cell: CellPrior(cell[0], cell[1], n, r, (r + PRIOR_WEIGHT * p0) / (n + PRIOR_WEIGHT), p0)
             for cell, (n, r) in sorted(tally.items(), key=lambda kv: (kv[0][0], kv[0][1] or ""))}
    return PriorTable(n_all, r_all, p0, cells)


# Every prior reason starts with this, which is how a re-run replaces the old line instead of adding one.
PRIOR_REASON_PREFIX = "reviewers rejected "


def prior_reason(cell: CellPrior) -> str | None:
    """Reason text for a shown cell, None otherwise. Raw counts only: the smoothed rate is not shown,
    because next to the counts it reads as a contradiction. A past tally, not a prediction."""
    if not cell.shown:
        return None
    same = (f"same rule and match: {cell.rule_id}, {cell.match}" if cell.match
            else f"same rule: {cell.rule_id}")
    return (f"{PRIOR_REASON_PREFIX}{cell.rejected} of {cell.labels} similar findings reviewed "
            f"one at a time ({same})")


def attach_prior_reasons(findings: list[dict], labels: Iterable[Mapping]) -> int:
    """Append the prior reason to each finding whose (rule_id, match) cell has MIN_LABELS single-review
    labels. Only risk_reasons changes; suppressed findings are skipped. An older prior line is replaced,
    so re-running never duplicates it. Every new list is built before any finding is touched, so an
    error leaves all reasons as they were. Returns how many findings got a line."""
    table = reject_priors(labels)
    updates = []
    for f in findings:
        if f.get("suppressed"):
            updates.append(None)
            continue
        kept = [r for r in (f.get("risk_reasons") or [])
                if not (isinstance(r, str) and r.startswith(PRIOR_REASON_PREFIX))]
        text = prior_reason(table.get(*cell_of(f)))
        updates.append([*kept, text] if text else kept)
    for f, new in zip(findings, updates):
        if new is not None:
            f["risk_reasons"] = new
    return sum(1 for new in updates if new and new[-1].startswith(PRIOR_REASON_PREFIX))
