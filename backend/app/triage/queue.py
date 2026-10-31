"""Review queue order: risk_score desc, then severity, then run_id, record_id and rule_id.

No reviewer-prior tiebreak. Scores are continuous (the amount term), so exact ties are rare and a
prior tiebreak would almost never fire; when it did, it would push findings reviewers often reject
further down, a feedback loop the evaluation cannot measure because the synthetic data has no
reviewer decisions. The prior is shown as reason text instead.

Rows with no risk_score (before migration 006) count as 0, so the order falls back to severity,
then run and record, which is the order the queue had before.

When an admin has activated a trained model, order_queue_model sorts by p_confirm first and uses
this order as the tiebreak (see the note above model_queue_key).
"""
from __future__ import annotations

from typing import Iterable, Mapping

SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2}

# The same order in SQL, for the review-queue query. COLLATE "C" makes text compare by bytes, as
# Python does; uuid order in Postgres matches the lower-case hex string order.
QUEUE_ORDER_SQL = ("risk_score desc, case severity when 'high' then 0 when 'medium' then 1 "
                   "when 'low' then 2 else 3 end, run_id, record_id collate \"C\", rule_id collate \"C\"")


def queue_key(finding: Mapping) -> tuple:
    score = finding.get("risk_score")
    return (-float(score or 0.0), SEVERITY_RANK.get(finding.get("severity"), 3),
            str(finding.get("run_id") or ""), str(finding["record_id"]), str(finding["rule_id"]))


def order_queue(findings: Iterable[Mapping]) -> list[Mapping]:
    return sorted(findings, key=queue_key)


# --- with an active trained model ------------------------------------------------------------------
#
# p_confirm (triage/model.py) is the trained model's estimate that a reviewer approves the finding.
# It is used for ordering only: sort key first, then the fixed order above as the tiebreak. It is
# never shown as a prediction, never hides a finding and never decides one, because a model trained
# on past reviewer decisions can only say which findings resemble ones reviewers confirmed; using
# it for anything more would let past reviewer habits decide new findings. Every pending finding
# still needs a human decision. Findings with no p_confirm (scored before the model was activated,
# or no triage features) go after all scored ones, in the fixed order. With no active model, use
# order_queue / QUEUE_ORDER_SQL unchanged.

MODEL_QUEUE_ORDER_SQL = "p_confirm desc nulls last, " + QUEUE_ORDER_SQL


def model_queue_key(finding: Mapping) -> tuple:
    p = finding.get("p_confirm")
    missing = p is None or p != p          # None or NaN
    return (missing, 0.0 if missing else -float(p), *queue_key(finding))


def order_queue_model(findings: Iterable[Mapping]) -> list[Mapping]:
    """Queue order when a model is active: p_confirm desc (None last), then queue_key."""
    return sorted(findings, key=model_queue_key)
