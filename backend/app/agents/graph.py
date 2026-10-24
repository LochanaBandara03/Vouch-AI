"""The audit workflow: planner -> detector -> compliance -> (request_review -> review_gate) -> reporter."""
from __future__ import annotations

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.agents.compliance import citations_for, load_policy
from app.agents.explain import explain
from app.agents.planner import plan_audit
from app.agents.reporter import write_report
from app.agents.state import AuditState
from app.rules.financial import run_rules
from app.services.store import Store


def build_graph(store: Store, checkpointer, llm=None, embedder=None, index=None):
    def planner(state: AuditState):
        run_id, org_id = state["run_id"], state["org_id"]
        store.set_status(run_id, "planning", "planner")
        checks, reason = plan_audit(llm, state.get("scope"))
        store.save_plan(run_id, {"checks": checks, "reason": reason})
        store.add_step(run_id, org_id, "planner", "plan", {"checks": checks, "reason": reason})
        return {"checks": checks, "plan_reason": reason}

    def detector(state: AuditState):
        run_id, org_id = state["run_id"], state["org_id"]
        store.set_status(run_id, "detecting", "detector")
        frames = store.load_frames(state["dataset_id"], org_id)
        store.add_step(run_id, org_id, "detector", "load", {"rows": {t: len(df) for t, df in frames.items()}})
        findings = []
        for rule_id in state["checks"]:  # one step per rule, so the run page can show live progress
            found = run_rules(frames, [rule_id])
            store.add_step(run_id, org_id, "detector", "rule", {"rule_id": rule_id, "findings": len(found)})
            findings.extend(found)
        for f in findings:
            f["explanation"] = explain(f)
        store.save_findings(run_id, org_id, findings)
        review = sum(f["requires_review"] for f in findings)
        store.add_step(run_id, org_id, "detector", "detect",
                       {"findings": len(findings), "review_required": review})
        return {"findings_count": len(findings), "review_required": review}

    def compliance(state: AuditState):
        run_id, org_id = state["run_id"], state["org_id"]
        policy = load_policy()
        findings = store.findings_for_run(run_id)
        refs = {f["id"]: citations_for(f, index, org_id, embedder, policy) for f in findings}
        store.save_policy_refs(run_id, refs)
        store.add_step(run_id, org_id, "compliance", "cite",
                       {"findings": len(refs), "cited": sum(bool(v) for v in refs.values())})
        return {}

    def route_after_compliance(state: AuditState):
        return "request_review" if state["review_required"] > 0 else "reporter"

    def request_review(state: AuditState):
        # Side effects live here, not in review_gate: a resumed node re-runs
        # from its first line, so anything before interrupt() would run twice.
        store.set_status(state["run_id"], "awaiting_review", "review_gate")
        store.add_step(state["run_id"], state["org_id"], "review_gate", "Paused",
                       {"pending": state["review_required"]})
        return {}

    def review_gate(state: AuditState):
        interrupt({"run_id": state["run_id"], "pending": state["review_required"]})
        store.add_step(state["run_id"], state["org_id"], "review_gate", "Resumed")
        return {}

    def reporter(state: AuditState):
        run_id, org_id = state["run_id"], state["org_id"]
        store.set_status(run_id, "reporting", "reporter")
        summary = store.summary(run_id)
        store.add_step(run_id, org_id, "reporter", "summarise", {"model": llm is not None})
        report = write_report(llm, summary, store.top_findings(run_id) if llm is not None else [])
        store.add_step(run_id, org_id, "reporter", "report", summary)
        store.complete(run_id, summary, report)
        return {"summary": summary}

    g = StateGraph(AuditState)
    g.add_node("planner", planner)
    g.add_node("detector", detector)
    g.add_node("compliance", compliance)
    g.add_node("request_review", request_review)
    g.add_node("review_gate", review_gate)
    g.add_node("reporter", reporter)
    g.add_edge(START, "planner")
    g.add_edge("planner", "detector")
    g.add_edge("detector", "compliance")
    g.add_conditional_edges("compliance", route_after_compliance, ["request_review", "reporter"])
    g.add_edge("request_review", "review_gate")
    g.add_edge("review_gate", "reporter")
    g.add_edge("reporter", END)
    return g.compile(checkpointer=checkpointer)
