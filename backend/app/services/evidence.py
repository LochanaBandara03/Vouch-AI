"""Read-only, org-scoped record lookups for the investigator agent (agents/investigator.py).

A source is bound to one (org_id, dataset_id) when it is made, and every lookup is filtered on both.
It can only read: PgEvidenceSource runs each query inside a read-only transaction, and neither
source has a method that writes. Tables and columns are checked against services/tables.py, so a
lookup can never name an arbitrary table or column.
"""
from __future__ import annotations

import math
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol

import pandas as pd
from psycopg_pool import ConnectionPool

from app.services.tables import TABLES

MAX_ROWS = 500
_ORDER = {"payments": "paid_at", "journal_entries": "posted_at", "audit_logs": "ts",
          "purchase_orders": "created_at", "invoices": "invoice_date"}


class EvidenceSource(Protocol):
    org_id: str
    dataset_id: str

    def rows(self, table: str, column: str, values: list[str], limit: int = MAX_ROWS) -> list[dict]: ...
    def logs_near(self, entity_ids: list[str], start: datetime, end: datetime, limit: int = 50) -> list[dict]: ...


def _check(table: str, column: str) -> list[str]:
    columns = TABLES.get(table)
    if columns is None:
        raise ValueError(f"unknown table {table!r}")
    if columns.get(column) != "text":
        raise ValueError(f"{table}.{column} is not an id column")
    return list(columns)


def _clean(value):
    """Plain Python values: Decimal and numpy numbers to float, pandas timestamps to datetime, NaN to None."""
    if value is None:
        return None
    if isinstance(value, pd.Timestamp):
        return None if pd.isna(value) else value.to_pydatetime()
    if isinstance(value, (datetime, date, str, bool, int)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def _row(row: dict) -> dict:
    return {k: _clean(v) for k, v in row.items()}


class FrameEvidenceSource:
    """The same lookups over in-memory frames, for tests, evaluation, and stores without SQL. The frames
    must already be the ones for (org_id, dataset_id), as Store.load_frames returns them."""

    def __init__(self, frames: dict[str, pd.DataFrame], org_id: str, dataset_id: str):
        self.frames, self.org_id, self.dataset_id = frames, str(org_id), str(dataset_id)

    def rows(self, table, column, values, limit=MAX_ROWS):
        _check(table, column)
        df = self.frames.get(table)
        if df is None or column not in df or not values:
            return []
        hit = df[df[column].astype(str).isin([str(v) for v in values])]
        order = _ORDER.get(table)
        if order in hit:
            hit = hit.sort_values(order, kind="stable")
        return [_row(r) for r in hit.head(limit).to_dict("records")]

    def logs_near(self, entity_ids, start, end, limit=50):
        df = self.frames.get("audit_logs")
        if df is None or len(df) == 0 or not entity_ids:
            return []
        hit = df[df["entity_id"].astype(str).isin([str(e) for e in entity_ids])
                 & (df["ts"] >= pd.Timestamp(start)) & (df["ts"] <= pd.Timestamp(end))]
        return [_row(r) for r in hit.sort_values("ts", kind="stable").head(limit).to_dict("records")]


class PgEvidenceSource:
    """Lookups against Postgres. Every statement filters on dataset_id and org_id and runs in a read-only
    transaction, so a bug here can read too little but never write."""

    def __init__(self, pool: ConnectionPool, org_id: str, dataset_id: str):
        self.pool, self.org_id, self.dataset_id = pool, str(org_id), str(dataset_id)

    def _select(self, sql: str, params: tuple) -> list[dict]:
        with self.pool.connection() as conn, conn.transaction():
            conn.execute("set transaction read only")
            return [_row(r) for r in conn.execute(sql, params).fetchall()]

    def rows(self, table, column, values, limit=MAX_ROWS):
        columns = _check(table, column)
        if not values:
            return []
        order = _ORDER.get(table, column)
        return self._select(
            f"select {', '.join(columns)} from {table} where dataset_id = %s and org_id = %s "
            f"and {column} = any(%s) order by {order} limit %s",
            (self.dataset_id, self.org_id, [str(v) for v in values], int(limit)))

    def logs_near(self, entity_ids, start, end, limit=50):
        if not entity_ids:
            return []
        return self._select(
            f"select {', '.join(TABLES['audit_logs'])} from audit_logs where dataset_id = %s and org_id = %s "
            "and entity_id = any(%s) and ts between %s and %s order by ts limit %s",
            (self.dataset_id, self.org_id, [str(e) for e in entity_ids], start, end, int(limit)))
