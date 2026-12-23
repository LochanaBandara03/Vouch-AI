"""Gradient-boosted triage models (XGBoost and LightGBM): fitting, saving and scoring.

The same code fits the model in the notebook and in train(), so a notebook model and an app model
trained on the same rows and parameters are the same model. Scoring follows the rules in model.py:
the model orders the review queue (p_confirm) and never creates, changes or decides a finding.

A saved artifact keeps the booster as text (XGBoost JSON or LightGBM model string) together with the
feature names, so load() rebuilds the same booster without retraining.

Contributions come from the boosters' own tree-SHAP output (pred_contribs / pred_contrib): one
log-odds number per feature plus a bias. They sum to the logit, which is the same contract the
logistic model follows, so model_reasons() works for every engine.
"""
from __future__ import annotations

import math
from typing import Mapping

import numpy as np
import pandas as pd

ENGINES = ("xgboost", "lightgbm")
KINDS = {"xgboost": "vouch-triage-xgboost", "lightgbm": "vouch-triage-lightgbm"}
ENGINE_OF_KIND = {kind: engine for engine, kind in KINDS.items()}

# Fixed defaults. Notebooks tune these on training data only and pass the winners to train().
DEFAULT_PARAMS = {
    "xgboost": {"n_estimators": 300, "max_depth": 4, "learning_rate": 0.05, "subsample": 0.8,
                "colsample_bytree": 0.8, "min_child_weight": 1},
    "lightgbm": {"n_estimators": 300, "num_leaves": 31, "learning_rate": 0.05, "subsample": 0.8,
                 "subsample_freq": 1, "colsample_bytree": 0.8, "min_child_samples": 20},
}
SEED = 0


def _sigmoid(z: float) -> float:
    """Logistic function that does not overflow for large negative z."""
    return 1.0 / (1.0 + math.exp(-z)) if z >= 0 else math.exp(z) / (1.0 + math.exp(z))


def _check_engine(engine: str) -> None:
    if engine not in ENGINES:
        raise ValueError(f"engine must be one of {ENGINES}, got {engine!r}")


def make_estimator(engine: str, params: Mapping | None = None, scale_pos_weight: float = 1.0):
    """An unfitted sklearn-style classifier with the app's fixed seed and single thread, so fits are
    reproducible. `params` override DEFAULT_PARAMS."""
    _check_engine(engine)
    merged = {**DEFAULT_PARAMS[engine], **dict(params or {})}
    if engine == "xgboost":
        from xgboost import XGBClassifier
        return XGBClassifier(**merged, objective="binary:logistic", tree_method="hist", random_state=SEED,
                             n_jobs=1, scale_pos_weight=scale_pos_weight)
    from lightgbm import LGBMClassifier
    return LGBMClassifier(**merged, random_state=SEED, n_jobs=1, verbose=-1,
                          class_weight={0: 1.0, 1: scale_pos_weight})


def fit(engine: str, X: np.ndarray, y: np.ndarray, names: list[str], params: Mapping | None = None):
    """Fit on X (rows x features, columns in `names` order). Class weight balances the two decisions."""
    positives = float(np.sum(y == 1))
    negatives = float(np.sum(y == 0))
    spw = negatives / positives if positives else 1.0
    est = make_estimator(engine, params, scale_pos_weight=spw)
    est.fit(pd.DataFrame(X, columns=names), y)
    return est


def artifact_fields(engine: str, est, names: list[str], params: Mapping | None = None) -> dict:
    """The engine-specific part of a triage artifact: the booster as text, plus the params used."""
    if engine == "xgboost":
        model = est.get_booster().save_raw(raw_format="json").decode("utf-8")
    else:
        model = est.booster_.model_to_string()
    return {"kind": KINDS[engine], "engine": engine, "feature_names": list(names),
            "params": {**DEFAULT_PARAMS[engine], **dict(params or {})}, "model": model}


class GBMTriageModel:
    """A loaded booster with the same scoring surface as model.TriageModel."""

    def __init__(self, engine: str, booster, names: list[str], artifact: dict):
        self.engine = engine
        self._booster = booster
        self.feature_names = list(names)
        self.artifact = artifact

    def _matrix(self, rows: list[Mapping]) -> np.ndarray:
        from app.triage.model import vectorize
        return np.asarray([vectorize(r, self.feature_names) for r in rows], dtype=float)

    def contributions(self, features: Mapping) -> dict[str, float]:
        """Log-odds contribution of each feature, plus the bias under "_bias". Sums to logit()."""
        x = self._matrix([features])
        if self.engine == "xgboost":
            import xgboost as xgb
            values = self._booster.predict(xgb.DMatrix(x, feature_names=self.feature_names), pred_contribs=True)[0]
        else:
            values = self._booster.predict(x, pred_contrib=True)[0]
        out = {n: float(v) for n, v in zip(self.feature_names, values[:-1])}
        out["_bias"] = float(values[-1])
        return out

    def contributions_many(self, rows: list[Mapping]) -> list[dict[str, float]]:
        """contributions() for many rows in one booster call. Same values row by row."""
        if not rows:
            return []
        X = self._matrix(rows)
        if self.engine == "xgboost":
            import xgboost as xgb
            values = self._booster.predict(xgb.DMatrix(X, feature_names=self.feature_names), pred_contribs=True)
        else:
            values = self._booster.predict(X, pred_contrib=True)
        out = []
        for row in values:
            c = {n: float(v) for n, v in zip(self.feature_names, row[:-1])}
            c["_bias"] = float(row[-1])
            out.append(c)
        return out

    def logit(self, features: Mapping) -> float:
        return sum(self.contributions(features).values())

    def score(self, features: Mapping) -> float:
        """p_confirm in (0, 1). Reads the features; modifies nothing."""
        return _sigmoid(self.logit(features))

    def scores(self, rows: list[Mapping]) -> list[float]:
        """p_confirm for many feature dicts in one booster call. Same values as score() row by row."""
        if not rows:
            return []
        X = self._matrix(rows)
        if self.engine == "xgboost":
            import xgboost as xgb
            margin = self._booster.predict(xgb.DMatrix(X, feature_names=self.feature_names), output_margin=True)
        else:
            margin = self._booster.predict(X, raw_score=True)
        return [_sigmoid(float(z)) for z in margin]

    def score_finding(self, finding: Mapping) -> float | None:
        feats = finding.get("triage_features")
        return self.score(feats) if feats else None


def preload() -> None:
    """Import the booster libraries now, so the first audit does not pay for the import. A library that is
    not installed is skipped: an artifact that needs it still fails in load_gbm, as before."""
    for name in ("xgboost", "lightgbm"):
        try:
            __import__(name)
        except Exception:  # noqa: BLE001
            pass


def load_gbm(artifact: dict) -> GBMTriageModel:
    """Rebuild the booster from a saved artifact. Raises ValueError on a bad artifact."""
    engine = artifact.get("engine")
    if engine not in ENGINES or artifact.get("kind") != KINDS[engine]:
        raise ValueError(f"not a {engine} triage artifact")
    text = artifact.get("model")
    names = list(artifact.get("feature_names") or [])
    if not text or not names:
        raise ValueError("artifact has no model or feature names")
    if engine == "xgboost":
        import xgboost as xgb
        booster = xgb.Booster()
        booster.load_model(bytearray(text, "utf-8"))
    else:
        import lightgbm as lgb
        booster = lgb.Booster(model_str=text)
    return GBMTriageModel(engine, booster, names, artifact)
