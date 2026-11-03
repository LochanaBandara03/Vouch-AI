"""All agent database access goes through the Store protocol, so the graph can
be tested without a database."""
from __future__ import annotations

from collections import Counter
from typing import Protocol

import pandas as pd
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from app.services import risk_models, suppressions
from app.services.evidence import PgEvidenceSource
from app.services.lifecycle import IllegalTransition, sources_for
from app.services.tables import TABLES


def status_for(finding: dict) -> str:
    if finding.get("suppressed"):
        return "suppressed"
    return "pending_review" if finding["requires_review"] else "open"


def _amount(evidence: dict) -> float:
    value = evidence.get("amount", evidence.get("invoice_amount"))
    return float(value) if value is not None else 0.0


def summarize(rows: list[dict], records: int = 0) -> dict:
    """Counts for the report. Every flagged finding is either confirmed, rejected as a
    false positive, or open (needs no review)."""
    confirmed = [r for r in rows if r["status"] == "approved"]
    rejected = [r for r in rows if r["status"] == "rejected"]
    suppressed = [r for r in rows if r["status"] == "suppressed"]
    by_rule = {}
    for rule in sorted({r["rule_id"] for r in rows}):
        mine = [r for r in rows if r["rule_id"] == rule]
        by_rule[rule] = {
            "flagged": len(mine),
            "confirmed": sum(r["status"] == "approved" for r in mine),
            "rejected": sum(r["status"] == "rejected" for r in mine),
            "suppressed": sum(r["status"] == "suppressed" for r in mine),
        }
    return {
        "records": records,
        "flagged": len(rows),
        "confirmed": len(confirmed),
        "rejected": len(rejected),
        "suppressed": len(suppressed),
        "open": len(rows) - len(confirmed) - len(rejected) - len(suppressed),
        "value_flagged": sum(_amount(r["evidence"]) for r in rows),
        "value_confirmed": sum(_amount(r["evidence"]) for r in confirmed),
        "by_severity": dict(Counter(r["severity"] for r in rows)),
        "by_rule": by_rule,
    }


class Store(Protocol):
    def set_status(self, run_id: str, status: str, step: str | None = None) -> None: ...
    def add_step(self, run_id: str, org_id: str, agent: str, action: str, detail: dict | None = None) -> None: ...
    def load_frames(self, dataset_id: str, org_id: str) -> dict[str, pd.DataFrame]: ...
    def save_plan(self, run_id: str, plan: dict) -> None: ...
    def save_findings(self, run_id: str, org_id: str, findings: list[dict]) -> None: ...
    def summary(self, run_id: str) -> dict: ...
    def top_findings(self, run_id: str, n: int = 5) -> list[dict]: ...
    def complete(self, run_id: str, summary: dict, report: str) -> None: ...
    def findings_for_run(self, run_id: str) -> list[dict]: ...
    def save_policy_refs(self, run_id: str, refs: dict[str, list[dict]]) -> None: ...
    # Optional: a store without it (a test fake) has no suppressions. See graph.attach_suppressions.
    # def active_suppressions(self, org_id: str) -> list[dict]: ...
    # Optional: a store without it (a test fake) means no active model. See graph.attach_model_scores.
    # def active_risk_model(self, org_id: str) -> dict | None: ...
    # Optional: a store without it (a test fake) means no reviewer prior. See graph.attach_prior.
    # def reviewed_labels(self, org_id: str) -> list[dict]: ...
    # Optional, all three: a store without the first two skips the challenge stage (graph.challenge).
    # Without evidence_source the stage reads load_frames through services.evidence.FrameEvidenceSource.
    # def challenge_candidates(self, run_id: str, org_id: str) -> list[dict]: ...
    # def save_challenges(self, run_id: str, org_id: str, rows: list[dict]) -> None: ...
    # def evidence_source(self, dataset_id: str, org_id: str) -> EvidenceSource: ...


class PgStore:
    def __init__(self, pool: ConnectionPool):
        self.pool = pool

    def set_status(self, run_id, status, step=None):
        with self.pool.connection() as conn:
            moved = conn.execute(
                "update audit_runs set status = %s, current_step = coalesce(%s, current_step), "
                "updated_at = now() where id = %s and status = any(%s)",
                (status, step, run_id, sources_for(status))).rowcount
        if not moved:
            raise IllegalTransition(f"run {run_id} cannot move to {status}")

    def add_step(self, run_id, org_id, agent, action, detail=None):
        with self.pool.connection() as conn:
            conn.execute(
                "insert into agent_steps (run_id, org_id, agent, action, detail) values (%s, %s, %s, %s, %s)",
                (run_id, org_id, agent, action, Jsonb(detail) if detail is not None else None))

    def load_frames(self, dataset_id, org_id):
        frames = {}
        with self.pool.connection() as conn:
            for table, columns in TABLES.items():
                rows = conn.execute(
                    f"select {', '.join(columns)} from {table} where dataset_id = %s and org_id = %s",
                    (dataset_id, org_id)).fetchall()
                df = pd.DataFrame(rows, columns=list(columns))
                for col, kind in columns.items():
                    if kind == "num":
                        df[col] = pd.to_numeric(df[col]).astype(float)
                    elif kind in ("ts", "date"):
                        df[col] = pd.to_datetime(df[col])
                frames[table] = df
        return frames

    def save_plan(self, run_id, plan):
        with self.pool.connection() as conn:
            conn.execute("update audit_runs set plan = %s where id = %s", (Jsonb(plan), run_id))

    def save_findings(self, run_id, org_id, findings):
        with self.pool.connection() as conn, conn.cursor() as cur:
            cur.executemany(
                "insert into findings (run_id, org_id, rule_id, severity, record_type, record_id, evidence, "
                "explanation, confidence, requires_review, status, risk_score, risk_reasons, triage_features, "
                "p_confirm, risk_model_id, suppression_id) "
                "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [(run_id, org_id, f["rule_id"], f["severity"], f["record_type"], f["record_id"],
                  Jsonb(f["evidence"]), f.get("explanation"), f["confidence"], f["requires_review"],
                  status_for(f), float(f.get("risk_score") or 0.0), Jsonb(f.get("risk_reasons") or []),
                  Jsonb(f.get("triage_features") or {}), f.get("p_confirm"), f.get("risk_model_id"),
                  f.get("suppression_id") if f.get("suppressed") else None)
                 for f in findings])

    def active_risk_model(self, org_id):
        """The org's active triage model row (with artifact), or None."""
        return risk_models.active_model(self.pool, org_id)

    def active_suppressions(self, org_id):
        return suppressions.active_suppressions(self.pool, org_id)

    def reviewed_labels(self, org_id):
        """The org's approved and rejected findings, for the reviewer prior (graph.attach_prior)."""
        return reviewed_labels(self.pool, org_id)

    def summary(self, run_id):
        with self.pool.connection() as conn:
            rows = conn.execute(
                "select rule_id, severity, status, evidence from findings where run_id = %s", (run_id,)).fetchall()
            dataset = conn.execute(
                "select d.row_counts from audit_runs r join datasets d on d.id = r.dataset_id where r.id = %s",
                (run_id,)).fetchone()
        records = sum(dataset["row_counts"].values())
        return summarize(rows, records)

    def top_findings(self, run_id, n=5):
        with self.pool.connection() as conn:
            return conn.execute(
                "select rule_id, severity, record_id, status, explanation from findings "
                "where run_id = %s and status not in ('rejected', 'suppressed') "
                "order by case severity when 'high' then 0 when 'medium' then 1 else 2 end, record_id limit %s",
                (run_id, n)).fetchall()

    def complete(self, run_id, summary, report):
        with self.pool.connection() as conn:
            moved = conn.execute(
                "update audit_runs set status = 'completed', current_step = 'completed', summary = %s, "
                "report = %s, updated_at = now() where id = %s and status = any(%s)",
                (Jsonb(summary), report, run_id, sources_for("completed"))).rowcount
        if not moved:
            raise IllegalTransition(f"run {run_id} cannot move to completed")

    def findings_for_run(self, run_id):
        with self.pool.connection() as conn:
            return conn.execute(
                "select id, rule_id, explanation from findings where run_id = %s order by id", (run_id,)).fetchall()

    def save_policy_refs(self, run_id, refs):
        with self.pool.connection() as conn, conn.cursor() as cur:
            cur.executemany(
                "update findings set policy_refs = %s where id = %s and run_id = %s",
                [(Jsonb(cites), finding_id, run_id) for finding_id, cites in refs.items()])

    def challenge_candidates(self, run_id, org_id):
        """The run's pending_review findings, highest risk first, for the challenge stage. Read only."""
        with self.pool.connection() as conn:
            return conn.execute(CHALLENGE_CANDIDATES_SQL, (run_id, org_id)).fetchall()

    def evidence_source(self, dataset_id, org_id):
        return PgEvidenceSource(self.pool, org_id, dataset_id)

    def save_challenges(self, run_id, org_id, rows):
        """Advisory rows only; findings are not touched. The insert selects the finding by id, run and org,
        so a row can only attach to a finding of this run and organisation. Re-running upserts."""
        with self.pool.connection() as conn, conn.cursor() as cur:
            cur.executemany(SAVE_CHALLENGE_SQL, [
                (r["recommendation"], r["reasoning"], Jsonb(r["evidence"]), Jsonb(r["arguments"]), r["mode"],
                 r.get("model"), r.get("guard"), Jsonb(r.get("trace") or {}), r["finding_id"], run_id, org_id)
                for r in rows])


CHALLENGE_CANDIDATES_SQL = (
    "select id, rule_id, severity, record_type, record_id, evidence, explanation, risk_score, status "
    "from findings where run_id = %s and org_id = %s and status = 'pending_review' "
    "order by risk_score desc, id")

SAVE_CHALLENGE_SQL = (
    "insert into finding_challenges (finding_id, run_id, org_id, rule_id, recommendation, reasoning, evidence, "
    "arguments, mode, model, guard, trace) "
    "select f.id, f.run_id, f.org_id, f.rule_id, %s, %s, %s, %s, %s, %s, %s, %s from findings f "
    "where f.id = %s and f.run_id = %s and f.org_id = %s "
    "on conflict (finding_id) do update set recommendation = excluded.recommendation, "
    "reasoning = excluded.reasoning, evidence = excluded.evidence, arguments = excluded.arguments, "
    "mode = excluded.mode, model = excluded.model, guard = excluded.guard, trace = excluded.trace, "
    "created_at = now()")


REVIEWED_LABELS_SQL = (
    "select rule_id, evidence->>'match' as match, status, review_mode from findings "
    "where org_id = %s and status in ('approved', 'rejected')")


def reviewed_labels(pool: ConnectionPool, org_id) -> list[dict]:
    """Reviewed findings of one org, as input for triage.prior.reject_priors. Rows with
    review_mode 'bulk' or null are returned too; the prior ignores them. Reason text only, never ordering."""
    with pool.connection() as conn:
        return conn.execute(REVIEWED_LABELS_SQL, (org_id,)).fetchall()
