import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "data_gen"))

from triage_dataset import generate, to_labels  # noqa: E402

from app.triage.gbm import DEFAULT_PARAMS  # noqa: E402
from app.triage.model import load, model_reasons  # noqa: E402
from app.triage.train import train  # noqa: E402


@pytest.fixture(scope="module")
def labels():
    df = generate(n=3000, seed=5)
    return to_labels(df), df.reviewed_at.iloc[2100].isoformat()


@pytest.mark.parametrize("engine", ["xgboost", "lightgbm"])
def test_trains_saves_and_loads(labels, engine):
    rows, cut = labels
    result = train(rows, engine=engine, split_at=cut)

    assert result["trained"], result["reason"]
    art = result["artifact"]
    assert art["engine"] == engine and art["kind"].startswith("vouch-triage-")
    json.dumps(art)                                    # the artifact is stored as JSON
    model = load(art)
    assert model.engine == engine


@pytest.mark.parametrize("engine", ["xgboost", "lightgbm"])
def test_contributions_sum_to_the_logit(labels, engine):
    rows, cut = labels
    model = load(train(rows, engine=engine, split_at=cut)["artifact"])
    f = rows[-1]["triage_features"]

    contrib = model.contributions(f)
    assert abs(sum(contrib.values()) - model.logit(f)) < 1e-9
    assert 0.0 < model.score(f) < 1.0


@pytest.mark.parametrize("engine", ["xgboost", "lightgbm"])
def test_batch_scores_match_row_by_row(labels, engine):
    rows, cut = labels
    model = load(train(rows, engine=engine, split_at=cut)["artifact"])
    sample = [r["triage_features"] for r in rows[-20:]]

    batch = model.scores(sample)
    single = [model.score(f) for f in sample]
    # XGBoost computes in float32, so the two paths can differ in the 7th decimal place.
    assert batch == pytest.approx(single, abs=1e-6)


@pytest.mark.parametrize("engine", ["xgboost", "lightgbm"])
def test_batch_contributions_match_row_by_row(labels, engine):
    rows, cut = labels
    model = load(train(rows, engine=engine, split_at=cut)["artifact"])
    sample = [r["triage_features"] for r in rows[-20:]]

    for batch, f in zip(model.contributions_many(sample), sample):
        single = model.contributions(f)
        assert batch.keys() == single.keys()
        assert [batch[k] for k in single] == pytest.approx(list(single.values()), abs=1e-6)


@pytest.mark.parametrize("engine", ["xgboost", "lightgbm"])
def test_tuned_params_reach_the_artifact(labels, engine):
    rows, cut = labels
    tuned = {"max_depth": 2} if engine == "xgboost" else {"num_leaves": 7}
    art = train(rows, engine=engine, split_at=cut, params=tuned)["artifact"]

    assert art["params"] == {**DEFAULT_PARAMS[engine], **tuned}


@pytest.mark.parametrize("engine", ["xgboost", "lightgbm"])
def test_same_data_and_params_give_the_same_scores(labels, engine):
    rows, cut = labels
    a = load(train(rows, engine=engine, split_at=cut)["artifact"])
    b = load(train(rows, engine=engine, split_at=cut)["artifact"])
    sample = [r["triage_features"] for r in rows[-10:]]

    assert a.scores(sample) == pytest.approx(b.scores(sample), abs=1e-12)


@pytest.mark.parametrize("engine", ["xgboost", "lightgbm"])
def test_reasons_work_for_gradient_boosting(labels, engine):
    rows, cut = labels
    model = load(train(rows, engine=engine, split_at=cut)["artifact"])
    reasons = model_reasons(model, rows[-1]["triage_features"])

    assert all(text.startswith("ranked higher because") for text in reasons)


def test_unknown_engine_is_rejected(labels):
    rows, cut = labels
    with pytest.raises(ValueError, match="engine must be one of"):
        train(rows, engine="random_forest", split_at=cut)


def test_bad_gbm_artifact_is_rejected(labels):
    rows, cut = labels
    art = dict(train(rows, engine="lightgbm", split_at=cut)["artifact"])
    art["model"] = ""
    with pytest.raises(ValueError):
        load(art)

    wrong_kind = {**art, "kind": "vouch-triage-xgboost"}
    with pytest.raises(ValueError):
        load(wrong_kind)
