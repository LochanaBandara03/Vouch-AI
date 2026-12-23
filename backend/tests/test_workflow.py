import sys
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "data_gen"))

from generate import generate  # noqa: E402

from app.agents.graph import build_graph  # noqa: E402
from app.rules.financial import RULES, is_statistical  # noqa: E402
from app.services.lifecycle import check_transition  # noqa: E402
from app.services.store import status_for, summarize  # noqa: E402


class FakeStore:
    def __init__(self, frames):
        self.frames = frames
        self.status = "queued"
        self.findings: list[dict] = []
        self.steps: list[tuple[str, str]] = []
        self.report = None

    def set_status(self, run_id, status, step=None):
        check_transition(self.status, status)
        self.status = status

    def add_step(self, run_id, org_id, agent, action, detail=None):
        self.steps.append((agent, action))

    def load_frames(self, dataset_id, org_id):
        return self.frames

    def save_plan(self, run_id, plan):
        pass

    def save_findings(self, run_id, org_id, findings):
        self.findings = [{**f, "id": f"f{i}", "status": status_for(f)} for i, f in enumerate(findings)]

    def summary(self, run_id):
        return summarize(self.findings)

    def top_findings(self, run_id, n=5):
        return self.findings[:n]

    def complete(self, run_id, summary, report):
        check_transition(self.status, "completed")
        self.status, self.report = "completed", report

    def findings_for_run(self, run_id):
        return [{"id": f["id"], "rule_id": f["rule_id"], "explanation": f.get("explanation")} for f in self.findings]

    def save_policy_refs(self, run_id, refs):
        self.policy_refs = refs

    def challenge_candidates(self, run_id, org_id):
        return [dict(f) for f in self.findings if f["status"] == "pending_review"]

    def save_challenges(self, run_id, org_id, rows):
        self.challenges = {r["finding_id"]: r for r in rows}


@pytest.fixture
def setup():
    frames, labels = generate(pos=300, seed=7)
    store = FakeStore(frames)
    graph = build_graph(store, InMemorySaver())
    state = {"run_id": "r1", "dataset_id": "d1", "org_id": "o1", "scope": None}
    config = {"configurable": {"thread_id": "r1"}}
    return store, graph, state, config, labels


@pytest.mark.extras_off
def test_default_detector_runs_rules_and_triage_only(setup):
    store, graph, state, config, labels = setup
    graph.invoke(state, config)

    assert not [f for f in store.findings if is_statistical(f["rule_id"])]
    assert ("statistics", "benford") not in store.steps
    assert len([f for f in store.findings]) == len(labels)
    assert all("risk_score" in f for f in store.findings)  # triage features still attached


def test_pauses_for_review_then_completes(setup):
    store, graph, state, config, labels = setup
    graph.invoke(state, config)

    assert graph.get_state(config).next == ("review_gate",)
    assert store.status == "awaiting_review"
    # Labelled anomalies come from the deterministic rules. The statistical layer may add unlabelled outliers.
    rule_findings = [f for f in store.findings if not is_statistical(f["rule_id"])]
    assert len(rule_findings) == len(labels)

    pending = [f for f in store.findings if f["status"] == "pending_review"]
    assert pending
    for f in pending[:2]:
        f["status"] = "rejected"
    for f in pending[2:]:
        f["status"] = "approved"

    store.set_status("r1", "resuming")  # what the resume route's claim does before the graph runs
    graph.invoke(Command(resume={"reviewed": True}), config)

    assert graph.get_state(config).next == ()
    assert store.status == "completed"
    assert store.report
    assert summarize(store.findings)["rejected"] == 2
    assert store.steps.count(("review_gate", "Paused")) == 1
    assert store.steps.count(("review_gate", "Resumed")) == 1


def test_logs_live_progress_steps(setup):
    store, graph, state, config, _ = setup
    graph.invoke(state, config)

    assert store.steps.count(("detector", "load")) == 1
    assert store.steps.count(("detector", "rule")) == len(RULES)
    order = [s for s in store.steps if s[0] == "detector"]
    assert order[0] == ("detector", "load") and order[-1] == ("detector", "detect")


def test_skips_review_when_nothing_high_risk(setup):
    store, graph, state, _, _ = setup
    frames = {**store.frames, "payments": store.frames["payments"].iloc[0:0]}
    quiet = FakeStore(frames)
    quiet_graph = build_graph(quiet, InMemorySaver())
    config = {"configurable": {"thread_id": "r2"}}

    quiet_graph.invoke(state, config)

    assert quiet_graph.get_state(config).next == ()
    assert quiet.status == "completed"
    assert ("review_gate", "Paused") not in quiet.steps


def test_compliance_cites_every_finding_before_review(setup):
    store, graph, state, config, _ = setup
    graph.invoke(state, config)

    assert store.steps.index(("compliance", "cite")) < store.steps.index(("review_gate", "Paused"))
    assert set(store.policy_refs) == {f["id"] for f in store.findings}
    assert all(store.policy_refs[f["id"]] for f in store.findings)


def test_challenge_advises_on_every_pending_finding_before_review(setup):
    store, graph, state, config, _ = setup
    graph.invoke(state, config)

    steps = store.steps
    assert steps.index(("compliance", "cite")) < steps.index(("challenge", "advise")) < steps.index(("review_gate", "Paused"))
    pending = {f["id"] for f in store.findings if f["status"] == "pending_review"}
    assert set(store.challenges) == pending
    assert {r["recommendation"] for r in store.challenges.values()} == {"unsure"}  # no model: always unsure


def test_active_gbm_model_scores_every_finding(setup):
    """The workflow loads the org's active triage model. An XGBoost artifact sets p_confirm and the model id
    on every finding; the queue order and the review pause are unchanged."""
    from app.triage.train import train as train_model
    from triage_dataset import generate as generate_decisions, to_labels

    decisions = generate_decisions(n=3000, seed=5)
    artifact = train_model(to_labels(decisions), engine="xgboost",
                           split_at=decisions.reviewed_at.iloc[2100].isoformat())["artifact"]
    store, graph, state, config, _ = setup
    store.active_risk_model = lambda org_id: {"id": "model-1", "artifact": artifact}

    graph.invoke(state, config)

    assert store.findings
    assert all(f["risk_model_id"] == "model-1" for f in store.findings)
    assert all(0.0 < f["p_confirm"] < 1.0 for f in store.findings)
    assert store.status == "awaiting_review"   # the model never changes whether a review is needed
