"""Trained triage models: storage, activation and rescoring. Every query is scoped by org_id.

A model is saved inactive. Only an admin activates it, and activating one deactivates the org's
current one in the same transaction. The model only orders the review queue (p_confirm) and adds
reason text; it never creates, changes or decides a finding."""
from __future__ import annotations

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from app.triage.model import load, model_reasons

# Every reason model_reasons writes starts with this, which is how a rescore replaces the old ones.
# Only these are removed; triage reasons and the reviewer-prior line (triage.prior) are kept.
MODEL_REASON_PREFIX = "ranked higher because "

SUMMARY_COLUMNS = ("id, org_id, feature_set, train_until, n_labels, n_rejected, beats_baseline, is_active, "
                   "metrics, created_at, created_by, activated_at, activated_by")

LABELS_SQL = (
    "select rule_id, record_id, run_id, evidence, triage_features, status, review_mode, reviewed_at, "
    "risk_score, severity from findings where org_id = %s and status in ('approved', 'rejected')")


def labelled_rows(pool: ConnectionPool, org_id) -> list[dict]:
    """Approved and rejected findings of one org, any review_mode (readiness counts the exclusions)."""
    with pool.connection() as conn:
        return conn.execute(LABELS_SQL, (org_id,)).fetchall()


def insert_model(pool: ConnectionPool, org_id, user_id, result: dict) -> dict:
    """Save a trained result (train.train output with trained True) as an inactive model."""
    artifact, metrics = result["artifact"], result["metrics"]
    with pool.connection() as conn:
        return conn.execute(
            "insert into risk_models (org_id, artifact, metrics, feature_set, train_until, n_labels, n_rejected, "
            "beats_baseline, is_active, created_by) values (%s, %s, %s, %s, %s, %s, %s, %s, false, %s) "
            f"returning {SUMMARY_COLUMNS}",
            (org_id, Jsonb(artifact), Jsonb(metrics), artifact.get("feature_set"), result["train_until"],
             result["n_labels"], result["n_rejected"], bool(metrics.get("beats_baseline")), user_id)).fetchone()


def list_models(pool: ConnectionPool, org_id, with_artifact: bool = False) -> list[dict]:
    columns = SUMMARY_COLUMNS + (", artifact" if with_artifact else "")
    with pool.connection() as conn:
        return conn.execute(
            f"select {columns} from risk_models where org_id = %s order by created_at desc, id", (org_id,)).fetchall()


def get_model(pool: ConnectionPool, org_id, model_id, with_artifact: bool = False) -> dict | None:
    columns = SUMMARY_COLUMNS + (", artifact" if with_artifact else "")
    with pool.connection() as conn:
        return conn.execute(
            f"select {columns} from risk_models where id = %s and org_id = %s", (model_id, org_id)).fetchone()


def active_model(pool: ConnectionPool, org_id, with_artifact: bool = True) -> dict | None:
    columns = SUMMARY_COLUMNS + (", artifact" if with_artifact else "")
    with pool.connection() as conn:
        return conn.execute(
            f"select {columns} from risk_models where org_id = %s and is_active", (org_id,)).fetchone()


def has_active_model(pool: ConnectionPool, org_id) -> bool:
    with pool.connection() as conn:
        return conn.execute(
            "select 1 as active from risk_models where org_id = %s and is_active limit 1", (org_id,)).fetchone() is not None


def _without_model_reasons(reasons) -> list:
    return [r for r in (reasons or []) if not (isinstance(r, str) and r.startswith(MODEL_REASON_PREFIX))]


def activate(pool: ConnectionPool, org_id, model_id, user_id) -> dict | None:
    """Make one model the org's active model and rescore the org's pending_review findings with it.
    One transaction: the previous active model is deactivated, the chosen one activated, p_confirm and
    risk_model_id written, and the model's reasons appended to risk_reasons (old model reasons replaced,
    the rest kept). Returns the model summary plus `rescored`, or None when the model is not in the org.
    Raises ValueError when the artifact cannot be loaded; nothing is changed then."""
    with pool.connection() as conn, conn.transaction():
        row = conn.execute(
            "select id, artifact from risk_models where id = %s and org_id = %s for update",
            (model_id, org_id)).fetchone()
        if row is None:
            return None
        model = load(row["artifact"])
        conn.execute("update risk_models set is_active = false where org_id = %s and is_active and id <> %s",
                     (org_id, model_id))
        summary = conn.execute(
            "update risk_models set is_active = true, activated_at = now(), activated_by = %s "
            f"where id = %s and org_id = %s returning {SUMMARY_COLUMNS}", (user_id, model_id, org_id)).fetchone()
        pending = conn.execute(
            "select id, triage_features, risk_reasons from findings where org_id = %s and status = 'pending_review' "
            "and exists (select 1 from audit_runs r where r.id = findings.run_id and r.status = 'awaiting_review')",
            (org_id,)).fetchall()
        updates = []
        for f in pending:
            p = model.score_finding(f)
            reasons = _without_model_reasons(f["risk_reasons"])
            if p is not None:
                reasons += model_reasons(model, f["triage_features"])
            updates.append((p, model_id if p is not None else None, Jsonb(reasons), f["id"], org_id))
        if updates:
            with conn.cursor() as cur:
                cur.executemany(
                    "update findings set p_confirm = %s, risk_model_id = %s, risk_reasons = %s "
                    "where id = %s and org_id = %s and status = 'pending_review'", updates)
    return {**summary, "rescored": len(updates)}


def deactivate(pool: ConnectionPool, org_id, user_id=None) -> bool:
    """Turn the org's model off. Pending findings lose p_confirm, risk_model_id and the model's reasons, so the
    queue is back to the fixed order. Returns False when no model was active."""
    with pool.connection() as conn, conn.transaction():
        row = conn.execute(
            "update risk_models set is_active = false where org_id = %s and is_active returning id",
            (org_id,)).fetchone()
        if row is None:
            return False
        pending = conn.execute(
            "select id, risk_reasons from findings where org_id = %s and status = 'pending_review'",
            (org_id,)).fetchall()
        updates = [(Jsonb(_without_model_reasons(f["risk_reasons"])), f["id"], org_id) for f in pending]
        with conn.cursor() as cur:
            if updates:
                cur.executemany(
                    "update findings set p_confirm = null, risk_model_id = null, risk_reasons = %s "
                    "where id = %s and org_id = %s and status = 'pending_review'", updates)
    return True


# Findings columns the API returns. p_confirm and risk_model_id are left out on purpose: they order the
# queue inside the database and are not shown to the UI.
FINDING_COLUMNS = ("id, run_id, org_id, rule_id, severity, record_type, record_id, evidence, explanation, "
                   "confidence, requires_review, status, reviewed_by, reviewed_at, review_note, policy_refs, "
                   "risk_score, risk_reasons, triage_features, review_mode")
