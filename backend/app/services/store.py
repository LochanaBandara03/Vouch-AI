"""All agent database access goes through the Store protocol, so the graph can
be tested without a database."""
from __future__ import annotations

from collections import Counter
from typing import Protocol

import pandas as pd
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from app.services.lifecycle import IllegalTransition, sources_for
from app.services.tables import TABLES


def status_for(finding: dict) -> str:
    return "pending_review" if finding["requires_review"] else "open"


def _amount(evidence: dict) -> float:
    value = evidence.get("amount", evidence.get("invoice_amount"))
    return float(value) if value is not None else 0.0


def summarize(rows: list[dict], records: int = 0) -> dict:
    """Counts for the report. Every flagged finding is either confirmed, rejected as a
    false positive, or open (needs no review)."""
    confirmed = [r for r in rows if r["status"] == "approved"]
    rejected = [r for r in rows if r["status"] == "rejected"]
    by_rule = {}
    for rule in sorted({r["rule_id"] for r in rows}):
        mine = [r for r in rows if r["rule_id"] == rule]
        by_rule[rule] = {
            "flagged": len(mine),
            "confirmed": sum(r["status"] == "approved" for r in mine),
            "rejected": sum(r["status"] == "rejected" for r in mine),
        }
    return {
        "records": records,
        "flagged": len(rows),
        "confirmed": len(confirmed),
        "rejected": len(rejected),
        "open": len(rows) - len(confirmed) - len(rejected),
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
                "explanation, confidence, requires_review, status) "
                "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [(run_id, org_id, f["rule_id"], f["severity"], f["record_type"], f["record_id"],
                  Jsonb(f["evidence"]), f.get("explanation"), f["confidence"], f["requires_review"],
                  status_for(f)) for f in findings])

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
                "where run_id = %s and status <> 'rejected' "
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
