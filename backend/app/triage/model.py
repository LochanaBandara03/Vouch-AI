"""A trained triage model: load a JSON artifact, score a finding's triage features, explain the score.

The model outputs p_confirm, the chance a reviewer approves (confirms) the finding, and it is used
only to order the review queue. It never creates, changes, hides or decides a finding, and the
reasons it supplies say why a finding was ranked where it is, not what the reviewer should decide.

The artifact is plain JSON (see train.py). Scoring is a logistic regression on standardised features:

    z_j      = (x_j - mean_j) / scale_j
    logit    = intercept + sum_j coef_j * z_j
    p        = 1 / (1 + exp(-logit))

so each feature's exact contribution to the logit is coef_j / scale_j * (x_j - mean_j), and the
contributions sum to logit - intercept.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Mapping

from app.rules.financial import DUPLICATE_MATCHES, RULES
from app.triage.reasons import _sigma

FEATURE_SET = "triage-v1"
ARTIFACT_KIND = "vouch-triage-logreg"

# (name, lower clip, upper clip). Values outside are clipped so one extreme amount cannot dominate.
_CONTINUOUS = (
    ("log_amount", 0.0, 20.0),
    ("amount_pct", 0.0, 1.0),
    ("vendor_z", -10.0, 10.0),
    ("approver_z", -10.0, 10.0),
    ("limit_ratio", 0.0, 5.0),
    ("same_amount_before", 0.0, 10.0),
    ("other_rules", 0.0, 10.0),
    ("other_rules_same_payment", 0.0, 10.0),
)
_BINARY = ("vendor_new", "bank_change_30d", "sequential_invoices", "duplicate_vendor")
# These are often None (too little history, no limit). None becomes 0 plus a `<name>_missing` flag.
_WITH_MISSING = ("vendor_z", "approver_z", "limit_ratio")


def feature_names() -> list[str]:
    """The triage-v1 columns, in a fixed order. One-hots follow the rules declared today; an artifact
    keeps its own list, so a rule added later scores 0 on that column for older models."""
    names = [f"rule={r}" for r in RULES] + [f"match={m}" for m in DUPLICATE_MATCHES]
    names += [n for n, _, _ in _CONTINUOUS] + list(_BINARY) + [f"{n}_missing" for n in _WITH_MISSING]
    return names


def _num(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None if value is None else float(value)
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(value) else value


def derive(features: Mapping) -> dict[str, float]:
    """triage_features (as saved with the finding) -> the model's numeric columns. Pure."""
    out: dict[str, float] = {}
    for name, value in features.items():
        if name.startswith(("rule=", "match=")):
            out[name] = 1.0 if _num(value) else 0.0
    for name, lo, hi in _CONTINUOUS:
        v = _num(features.get(name))
        out[name] = 0.0 if v is None else min(hi, max(lo, v))
    for name in _BINARY:
        out[name] = 1.0 if _num(features.get(name)) else 0.0
    for name in _WITH_MISSING:
        out[f"{name}_missing"] = 1.0 if _num(features.get(name)) is None else 0.0
    return out


def vectorize(features: Mapping, names: list[str]) -> list[float]:
    derived = derive(features)
    return [derived.get(n, 0.0) for n in names]


@dataclass(frozen=True)
class TriageModel:
    feature_names: list[str]
    means: list[float]
    scales: list[float]
    coefficients: list[float]
    intercept: float
    artifact: dict

    def contributions(self, features: Mapping) -> dict[str, float]:
        """Exact per-feature contribution to the logit: coef / scale * (x - mean). Sums to
        logit - intercept."""
        x = vectorize(features, self.feature_names)
        return {n: c / s * (v - m) for n, v, m, s, c in
                zip(self.feature_names, x, self.means, self.scales, self.coefficients)}

    def logit(self, features: Mapping) -> float:
        return self.intercept + sum(self.contributions(features).values())

    def score(self, features: Mapping) -> float:
        """p_confirm in (0, 1). Reads the features; modifies nothing."""
        z = self.logit(features)
        return 1.0 / (1.0 + math.exp(-z)) if z >= 0 else math.exp(z) / (1.0 + math.exp(z))

    def scores(self, rows: list[Mapping]) -> list[float]:
        """p_confirm for many feature dicts (same values as score() row by row)."""
        return [self.score(r) for r in rows]

    def score_finding(self, finding: Mapping) -> float | None:
        """p_confirm from a finding's saved triage_features, None when it has none (the queue then
        puts it after scored findings, in risk_score order)."""
        feats = finding.get("triage_features")
        return self.score(feats) if feats else None


def load(artifact: Mapping | str):
    """Load an artifact (dict or JSON text) as a TriageModel (logistic) or a GBMTriageModel (XGBoost or
    LightGBM). Raises ValueError on a wrong kind, feature set or shape."""
    art = json.loads(artifact) if isinstance(artifact, str) else dict(artifact)
    from app.triage.gbm import ENGINE_OF_KIND, load_gbm
    if art.get("kind") in ENGINE_OF_KIND:
        if art.get("feature_set") != FEATURE_SET:
            raise ValueError(f"feature set {art.get('feature_set')!r} is not {FEATURE_SET!r}")
        return load_gbm(art)
    if art.get("kind") != ARTIFACT_KIND:
        raise ValueError(f"not a triage artifact: kind={art.get('kind')!r}")
    if art.get("feature_set") != FEATURE_SET:
        raise ValueError(f"feature set {art.get('feature_set')!r} is not {FEATURE_SET!r}")
    names = list(art["feature_names"])
    cols = [list(map(float, art[k])) for k in ("means", "scales", "coefficients")]
    if any(len(c) != len(names) for c in cols):
        raise ValueError("artifact columns differ in length")
    if any(s <= 0 for s in cols[1]):
        raise ValueError("artifact has a non-positive scale")
    return TriageModel(names, cols[0], cols[1], cols[2], float(art["intercept"]), art)


# --- reasons ------------------------------------------------------------------------------------

_SIGNAL_TEXT = {
    "vendor_new": None,   # filled from features (needs the age)
    "bank_change_30d": None,
    "sequential_invoices": "vendor's invoice numbers run consecutively, so it may bill no one else",
    "duplicate_vendor": "vendor shares a bank account or name with another vendor record",
}


def _describe(name: str, x: float, f: Mapping) -> str | None:
    """Plain text for one model column at value x, from the finding's own features. None when the
    column is an indicator that is off (an absent signal is not a reason)."""
    if name.startswith("rule="):
        return f"this is a {name[5:]} finding" if x else None
    if name.startswith("match="):
        return f"the duplicate match is {name[6:]}" if x else None
    if name in ("vendor_z", "approver_z"):
        whose = "this vendor's" if name == "vendor_z" else "the approver's"
        z, median = _num(f.get(name)), _num(f.get(name.replace("_z", "_median")))
        if z is None:
            return None
        if median is not None:
            return _sigma(z, median, whose)
        return f"amount is {abs(z):.1f} sigma {'above' if z > 0 else 'below'} {whose} median"
    if name == "vendor_z_missing":
        return "this vendor has fewer than 5 other payments to compare against" if x else None
    if name == "approver_z_missing":
        return "the approver has fewer than 5 other payments to compare against" if x else None
    if name == "limit_ratio":
        ratio, limit = _num(f.get("limit_ratio")), _num(f.get("approval_limit"))
        if ratio is None or not limit:
            return None
        if ratio > 1:
            return f"amount is {ratio:.2f} times the approver's limit of {limit:,.2f}"
        return f"amount is {ratio:.0%} of the approver's limit of {limit:,.2f}"
    if name == "limit_ratio_missing":
        return "the approver has no recorded approval limit" if x else None
    if name == "amount_pct":
        return f"amount is at or above {x:.0%} of this dataset's payments"
    if name == "log_amount":
        return f"amount is {math.expm1(x):,.2f}" if x else None
    if name == "same_amount_before":
        n = int(x)
        return f"vendor was paid this exact amount {n} time{'s' if n != 1 else ''} before" if n else None
    if name == "other_rules":
        n = int(x)
        return f"{n} other rule{'s' if n != 1 else ''} also matched this payment or vendor" if n else None
    if name == "other_rules_same_payment":
        n = int(x)
        return f"{n} other rule{'s' if n != 1 else ''} also matched this payment" if n else None
    if name == "vendor_new":
        age = _num(f.get("vendor_age_days"))
        return (f"vendor was created {age:.0f} days before the payment" if age is not None
                else "vendor was created shortly before the payment") if x else None
    if name == "bank_change_30d":
        gap = _num(f.get("bank_change_days"))
        return (f"vendor's bank details changed {gap:.1f} days before the payment" if gap is not None
                else "vendor's bank details changed shortly before the payment") if x else None
    if name in _SIGNAL_TEXT:
        return _SIGNAL_TEXT[name] if x else None
    return None


def model_reasons(model: TriageModel, features: Mapping, top: int = 3, min_logit: float = 0.1,
                  contrib: Mapping | None = None) -> list[str]:
    """Up to `top` reasons the model ranked this finding higher, largest contribution first. Only
    contributions that raise the rank and are at least `min_logit` are used, and only those with a
    plain-text description. Wording is about rank, never about what the reviewer will decide.
    Pass `contrib` when the contributions are already computed."""
    if contrib is None:
        contrib = model.contributions(features)
    derived = derive(features)
    out = []
    for name, c in sorted(contrib.items(), key=lambda kv: (-kv[1], kv[0])):
        if c < min_logit or len(out) >= top:
            break
        text = _describe(name, derived.get(name, 0.0), features)
        if text:
            out.append(f"ranked higher because {text}")
    return out
