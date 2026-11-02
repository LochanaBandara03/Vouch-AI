"""Shared helpers for rule modules (financial.py, statistical.py). No rule lives here."""
from __future__ import annotations

import json

import pandas as pd

Frames = dict[str, pd.DataFrame]
Finding = dict


def _evidence(**values) -> dict:
    """JSON-safe evidence: timestamps become ISO strings, numpy scalars become Python."""
    return json.loads(json.dumps(values, default=lambda v: v.isoformat() if hasattr(v, "isoformat") else v.item()))


def _finding(rule_id: str, severity: str, record_type: str, record_id: str, evidence: dict,
             confidence: float = 1.0, requires_review: bool | None = None) -> Finding:
    """A finding. Deterministic rules keep confidence 1.0 and go to review when high severity; a
    statistical rule passes its own confidence and review decision."""
    return {
        "rule_id": rule_id,
        "severity": severity,
        "record_type": record_type,
        "record_id": str(record_id),
        "evidence": evidence,
        "confidence": float(confidence),
        "requires_review": severity == "high" if requires_review is None else bool(requires_review),
    }
