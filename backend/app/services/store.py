"""All agent database access goes through the Store protocol, so the graph can
be tested without a database."""
from __future__ import annotations

from collections import Counter
from typing import Protocol

import pandas as pd
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from app.services.tables import TABLES


def status_for(finding: dict) -> str:
    return "pending_review" if finding["requires_review"] else "open"


def summarize(rows: list[dict]) -> dict:
    """Counts for the report. Rejected findings are false positives, not totals."""
    kept = [r for r in rows if r["status"] != "rejected"]
    return {
        "total": len(kept),
        "false_positives": len(rows) - len(kept),
        "approved": sum(r["status"] == "approved" for r in rows),
        "by_severity": dict(Counter(r["severity"] for r in kept)),
        "by_rule": dict(Counter(r["rule_id"] for r in kept)),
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
    def fail(self, run_id: str, error: str) -> None: ...


class PgStore:
    def __init__(self, pool: ConnectionPool):
        self.pool = pool

    def set_status(self, run_id, status, step=None):
        with self.pool.connection() as conn:
            conn.execute(
                "update audit_runs set status = %s, current_step = coalesce(%s, current_step), "
                "updated_at = now() where id = %s", (status, step, run_id))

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
                "select rule_id, severity, status from findings where run_id = %s", (run_id,)).fetchall()
        return summarize(rows)

    def top_findings(self, run_id, n=5):
        with self.pool.connection() as conn:
            return conn.execute(
                "select rule_id, severity, record_id, explanation from findings "
                "where run_id = %s and status <> 'rejected' "
                "order by case severity when 'high' then 0 when 'medium' then 1 else 2 end, record_id limit %s",
                (run_id, n)).fetchall()

    def complete(self, run_id, summary, report):
        with self.pool.connection() as conn:
            conn.execute(
                "update audit_runs set status = 'completed', current_step = 'completed', summary = %s, "
                "report = %s, updated_at = now() where id = %s", (Jsonb(summary), report, run_id))

    def fail(self, run_id, error):
        with self.pool.connection() as conn:
            conn.execute(
                "update audit_runs set status = 'failed', error = %s, updated_at = now() where id = %s",
                (error, run_id))
