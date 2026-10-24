"""The audit workflow: planner -> detector -> (request_review -> review_gate) -> reporter."""
from __future__ import annotations

import logging

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel

from app.agents.explain import explain
from app.agents.state import AuditState
from app.rules.financial import RULES, run_rules
from app.services.store import Store

log = logging.getLogger(__name__)


class Plan(BaseModel):
    checks: list[str]
    reason: str


def build_graph(store: Store, checkpointer, llm=None):
    def planner(state: AuditState):
        run_id, org_id = state["run_id"], state["org_id"]
        store.set_status(run_id, "planning", "planner")
        checks, reason = list(RULES), "Running every rule."
        if llm is not None and state.get("scope"):
            try:
                catalogue = "\n".join(f"- {r.id}: {r.description}" for r in RULES.values())
                plan = llm.with_structured_output(Plan).invoke(
                    f"You plan a financial audit. Auditor's scope: {state['scope']!r}.\n"
                    f"Choose the relevant checks from this catalogue, by id:\n{catalogue}\n"
                    "Give a one-sentence reason.")
                chosen = [c for c in plan.checks if c in RULES]
                if chosen:
                    checks, reason = chosen, plan.reason
            except Exception:
                log.exception("Planner LLM failed; running every rule")
        store.save_plan(run_id, {"checks": checks, "reason": reason})
        store.add_step(run_id, org_id, "planner", "plan", {"checks": checks, "reason": reason})
        return {"checks": checks, "plan_reason": reason}

    def detector(state: AuditState):
        run_id, org_id = state["run_id"], state["org_id"]
        store.set_status(run_id, "detecting", "detector")
        frames = store.load_frames(state["dataset_id"], org_id)
        findings = run_rules(frames, state["checks"])
        for f in findings:
            f["explanation"] = explain(f)
        store.save_findings(run_id, org_id, findings)
        review = sum(f["requires_review"] for f in findings)
        store.add_step(run_id, org_id, "detector", "detect",
                       {"findings": len(findings), "review_required": review})
        return {"findings_count": len(findings), "review_required": review}

    def route_after_detect(state: AuditState):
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
        report = _template_report(summary)
        if llm is not None:
            try:
                top = store.top_findings(run_id)
                report = str(llm.invoke(
                    "Write a short executive summary of this financial audit for a finance director.\n"
                    f"Counts: {summary}\nTop findings: {top}\nUse only these facts.").content)
            except Exception:
                log.exception("Reporter LLM failed; using template report")
        store.add_step(run_id, org_id, "reporter", "report", summary)
        store.complete(run_id, summary, report)
        return {"summary": summary}

    g = StateGraph(AuditState)
    g.add_node("planner", planner)
    g.add_node("detector", detector)
    g.add_node("request_review", request_review)
    g.add_node("review_gate", review_gate)
    g.add_node("reporter", reporter)
    g.add_edge(START, "planner")
    g.add_edge("planner", "detector")
    g.add_conditional_edges("detector", route_after_detect, ["request_review", "reporter"])
    g.add_edge("request_review", "review_gate")
    g.add_edge("review_gate", "reporter")
    g.add_edge("reporter", END)
    return g.compile(checkpointer=checkpointer)


def _template_report(summary: dict) -> str:
    lines = [
        f"Audit complete: {summary['total']} findings confirmed "
        f"({summary['false_positives']} rejected as false positives).",
        "By severity: " + (", ".join(f"{k} {v}" for k, v in summary["by_severity"].items()) or "none"),
        "By rule: " + (", ".join(f"{k} {v}" for k, v in summary["by_rule"].items()) or "none"),
    ]
    return "\n".join(lines)
