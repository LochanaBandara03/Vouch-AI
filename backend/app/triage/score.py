"""Fixed-weight risk score, 0 to 100, per finding (ROADMAP section E). Weights live in code and are
not tuned per run.

    severity base       high 60, medium 35, low 15, multiplied by the finding's confidence
                        (1.0 for deterministic rules, so only statistical findings are scaled)
    amount              up to 20: 20 x the share of the dataset's payments at or below the amount
    vendor signals      +10 vendor created within 90 days before the payment
                        +10 vendor bank details changed within 30 days before the payment
                        +5  vendor's invoice numbers are sequential
                        +5  vendor shares a bank account or normalised name with another vendor id
    cap                 100

The score orders the queue and nothing else. It never changes a finding's fields or status.
"""
from __future__ import annotations

from typing import Mapping

from app.triage.features import Context, Frames, build_context, build_features

SEVERITY_POINTS = {"high": 60.0, "medium": 35.0, "low": 15.0}
AMOUNT_POINTS = 20.0
SIGNAL_POINTS = {"vendor_new": 10.0, "bank_change_30d": 10.0, "sequential_invoices": 5.0, "duplicate_vendor": 5.0}
CAP = 100.0


def components(finding: Mapping, features: Mapping) -> dict[str, float]:
    """Points per component, before the cap. The sum is the score."""
    out = {"severity": SEVERITY_POINTS.get(finding["severity"], 0.0) * float(finding.get("confidence", 1.0))}
    pct = features.get("amount_pct")
    out["amount"] = AMOUNT_POINTS * pct if pct is not None else 0.0
    out.update({name: points * bool(features.get(name)) for name, points in SIGNAL_POINTS.items()})
    return out


def risk_score(finding: Mapping, features: Mapping) -> float:
    return round(min(CAP, sum(components(finding, features).values())), 2)


def score_findings(findings: list[Mapping], frames: Frames,
                   ctx: Context | None = None) -> tuple[list[float], list[dict]]:
    """Scores and features for each finding, in the same order. The findings are not modified."""
    features = build_features(findings, frames, ctx or build_context(frames))
    return [risk_score(f, x) for f, x in zip(findings, features)], features
