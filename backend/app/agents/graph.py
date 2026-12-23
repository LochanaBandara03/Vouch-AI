"""The audit workflow:
planner -> detector -> compliance -> (challenge -> request_review -> review_gate) -> reporter."""
from __future__ import annotations

import math
import time

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.agents.challenge import MAX_LLM_FINDINGS, run_challenges
from app.agents.compliance import citations_for, load_policy
from app.agents.explain import explain
from app.agents.planner import plan_audit
from app.agents.reporter import write_report
from app.agents.state import AuditState
from app.rules import statistical
from app.rules.financial import is_statistical, ordered_checks, run_rules
from app.services.evidence import FrameEvidenceSource
from app.services.store import Store
from app.services.suppressions import add_posters, apply_suppressions
from app.triage.model import load, model_reasons
from app.triage.prior import attach_prior_reasons
from app.triage.reasons import reasons
from app.triage.score import score_findings


# Off for speed: the detector runs the deterministic rules and the trained triage model only. True also runs
# the payment_outlier rule (Isolation Forest), the Benford test, reviewer suppressions and the reviewer prior.
DETECTOR_EXTRAS = False


def population_tests(frames) -> dict:
    """The Benford population test (rules/statistical.py). A population result, never a finding. Any error
    gives status 'failed' and never stops the audit."""
    try:
        return statistical.benford(frames)
    except Exception as exc:  # noqa: BLE001
        return {"test": "benford_first_two_digits", "status": "failed", "note": f"failed: {type(exc).__name__}"}


def attach_triage(findings: list[dict], frames) -> str:
    """Add risk_score, risk_reasons and triage_features to each finding. Only adds keys; the rule's
    fields are left as they are. If scoring fails, every score is 0 and the queue keeps the
    severity order, so a triage error never stops an audit."""
    try:
        scores, features = score_findings(findings, frames)
    except Exception as exc:  # noqa: BLE001
        for f in findings:
            f.update(risk_score=0.0, risk_reasons=[], triage_features={})
        return f"failed, severity order kept: {type(exc).__name__}"
    for f, score, x in zip(findings, scores, features):
        f.update(risk_score=score, risk_reasons=reasons(x), triage_features=x)
    return "scored"


_MODELS: dict[str, object] = {}  # loaded triage models by risk_models.id; a saved model never changes


def _loaded_model(row: dict):
    """The model for this risk_models row, rebuilt from its artifact only the first time it is seen."""
    model = _MODELS.get(row["id"])
    if model is None:
        if len(_MODELS) >= 8:
            _MODELS.clear()
        model = _MODELS[row["id"]] = load(row["artifact"])
    return model


def _sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-z)) if z >= 0 else math.exp(z) / (1.0 + math.exp(z))


def attach_model_scores(findings: list[dict], store, org_id) -> str:
    """If the org has an active triage model, set p_confirm and risk_model_id on each finding and append
    the model's reasons to risk_reasons. p_confirm only orders the queue. Nothing is written to the
    findings until every one has scored, so any error leaves p_confirm None and the reasons as they were,
    and never stops the audit. A store without active_risk_model (a test fake) has no model."""
    getter = getattr(store, "active_risk_model", None)
    if getter is None:
        return "none"
    try:
        row = getter(org_id)
        if row is None:
            return "none"
        model = _loaded_model(row)
        if hasattr(model, "contributions_many"):  # boosters: one call for every finding
            scored = [f for f in findings if f.get("triage_features")]
            contribs = iter(model.contributions_many([f["triage_features"] for f in scored]))
            updates = []
            for f in findings:
                if not f.get("triage_features"):
                    updates.append((None, None, []))
                    continue
                c = next(contribs)
                updates.append((_sigmoid(sum(c.values())), row["id"],
                                model_reasons(model, f["triage_features"], contrib=c)))
        else:
            updates = []
            for f in findings:
                p = model.score_finding(f)
                extra = model_reasons(model, f["triage_features"]) if p is not None else []
                updates.append((p, row["id"] if p is not None else None, extra))
    except Exception as exc:  # noqa: BLE001
        return f"failed, fixed order kept: {type(exc).__name__}"
    for f, (p, model_id, extra) in zip(findings, updates):
        f.update(p_confirm=p, risk_model_id=model_id, risk_reasons=[*(f.get("risk_reasons") or []), *extra])
    return "scored"


def attach_suppressions(findings: list[dict], frames, store, org_id) -> str:
    """Mark findings that match one of the org's reviewer suppressions; they are saved with status
    'suppressed' instead of open or pending_review. If anything fails, nothing is marked, so a loading
    error never hides a finding and never stops the audit. A store without active_suppressions (a test
    fake) has none."""
    try:
        add_posters(findings, frames)  # context for the off_hours key; adds an evidence key only
    except Exception:  # noqa: BLE001
        pass
    getter = getattr(store, "active_suppressions", None)
    if getter is None:
        return "none"
    try:
        rows = getter(org_id)
        marked = [dict(f) for f in findings]  # work on copies so a failure cannot leave a half-marked list
        count = apply_suppressions(marked, rows, org_id)
    except Exception as exc:  # noqa: BLE001
        return f"failed, nothing suppressed: {type(exc).__name__}"
    for f, m in zip(findings, marked):
        f.update({k: m[k] for k in ("suppressed", "suppression_id", "requires_review") if k in m})
    return f"{count} suppressed"


def attach_prior(findings: list[dict], store, org_id) -> str:
    """Append the reviewer-prior reason (triage/prior.py) using the org's reviewed labels. Reason text
    only: score, p_confirm, status and order are untouched. Any error leaves every reason as it was and
    never stops the audit. A store without reviewed_labels (a test fake) has no prior."""
    getter = getattr(store, "reviewed_labels", None)
    if getter is None:
        return "none"
    try:
        applied = attach_prior_reasons(findings, getter(org_id))
    except Exception as exc:  # noqa: BLE001
        return f"failed, reasons unchanged: {type(exc).__name__}"
    return "applied" if applied else "none"


def build_graph(store: Store, checkpointer, llm=None, embedder=None, index=None,
                challenge_max_llm: int = MAX_LLM_FINDINGS):
    def planner(state: AuditState):
        run_id, org_id = state["run_id"], state["org_id"]
        store.set_status(run_id, "planning", "planner")
        checks, reason = plan_audit(llm, state.get("scope"))
        store.save_plan(run_id, {"checks": checks, "reason": reason})
        store.add_step(run_id, org_id, "planner", "plan", {"checks": checks, "reason": reason})
        return {"checks": checks, "plan_reason": reason}

    def detector(state: AuditState):
        run_id, org_id = state["run_id"], state["org_id"]
        clock = time.perf_counter
        t0 = last = clock()
        seconds: dict[str, float] = {}

        def lap(name: str) -> None:
            nonlocal last
            now = clock()
            seconds[name] = round(now - last, 2)
            last = now

        store.set_status(run_id, "detecting", "detector")
        frames = store.load_frames(state["dataset_id"], org_id)
        store.add_step(run_id, org_id, "detector", "load", {"rows": {t: len(df) for t, df in frames.items()}})
        lap("load")
        findings = []
        # One step per rule, so the run page can show live progress. Statistical rules run last and drop
        # payments a deterministic rule of this run already flagged.
        for rule_id in ordered_checks(state["checks"]):
            if is_statistical(rule_id) and not DETECTOR_EXTRAS:
                continue
            found = run_rules(frames, [rule_id])
            detail = {"rule_id": rule_id, "findings": len(found)}
            if is_statistical(rule_id):
                found, dropped = statistical.dedupe_outliers(found, findings)
                detail.update(findings=len(found), outliers=len(found) + dropped, deduplicated=dropped,
                              review_required=sum(f["requires_review"] for f in found),
                              note=statistical.skip_note(frames))
            store.add_step(run_id, org_id, "detector", "rule", detail)
            findings.extend(found)
        lap("rules")
        population = None
        if DETECTOR_EXTRAS:
            population = population_tests(frames)
            store.add_step(run_id, org_id, "statistics", "benford", population)
            lap("benford")
        for f in findings:
            f["explanation"] = explain(f)
        triage = attach_triage(findings, frames)
        lap("triage")
        ranking = attach_model_scores(findings, store, org_id)
        lap("model_scores")
        suppression = prior = "off"
        if DETECTOR_EXTRAS:
            suppression = attach_suppressions(findings, frames, store, org_id)
            lap("suppressions")
            prior = attach_prior(findings, store, org_id)  # after suppressions, so suppressed reasons stay as they are
            lap("prior")
        store.save_findings(run_id, org_id, findings)
        lap("save")
        review = sum(f["requires_review"] for f in findings)
        seconds["total"] = round(clock() - t0, 2)
        store.add_step(run_id, org_id, "detector", "detect",
                       {"findings": len(findings), "review_required": review, "triage": triage,
                        "triage_model": ranking,
                        "suppressions": suppression, "prior": prior, "seconds": seconds})
        return {"findings_count": len(findings), "review_required": review, "population": population}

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
        return "challenge" if state["review_required"] > 0 else "reporter"

    def challenge(state: AuditState):
        """Advisory evidence and challenge for pending_review findings (agents/challenge.py). Reads findings,
        writes only finding_challenges. Not the interrupt node, so it runs once per run; a crash before the
        checkpoint re-runs it and save_challenges upserts. Any error is logged and the run goes on to review."""
        run_id, org_id = state["run_id"], state["org_id"]
        candidates = getattr(store, "challenge_candidates", None)
        save = getattr(store, "save_challenges", None)
        if candidates is None or save is None:
            store.add_step(run_id, org_id, "challenge", "skipped", {"reason": "store has no challenge support"})
            return {}
        try:
            findings = candidates(run_id, org_id)
            make = getattr(store, "evidence_source", None)
            source = (make(state["dataset_id"], org_id) if make is not None
                      else FrameEvidenceSource(store.load_frames(state["dataset_id"], org_id), org_id, state["dataset_id"]))
            rows, stats = run_challenges(findings, source, llm, challenge_max_llm)
            save(run_id, org_id, rows)
        except Exception as exc:  # noqa: BLE001  advisory only: never block the review
            store.add_step(run_id, org_id, "challenge", "failed", {"error": type(exc).__name__})
            return {}
        store.add_step(run_id, org_id, "challenge", "advise", {**stats, "model": llm is not None})
        return {}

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
        report = write_report(llm, summary, store.top_findings(run_id) if llm is not None else [],
                              state.get("population"))
        store.add_step(run_id, org_id, "reporter", "report", summary)
        store.complete(run_id, summary, report)
        return {"summary": summary}

    g = StateGraph(AuditState)
    g.add_node("planner", planner)
    g.add_node("detector", detector)
    g.add_node("compliance", compliance)
    g.add_node("challenge", challenge)
    g.add_node("request_review", request_review)
    g.add_node("review_gate", review_gate)
    g.add_node("reporter", reporter)
    g.add_edge(START, "planner")
    g.add_edge("planner", "detector")
    g.add_edge("detector", "compliance")
    g.add_conditional_edges("compliance", route_after_compliance, ["challenge", "reporter"])
    g.add_edge("challenge", "request_review")
    g.add_edge("request_review", "review_gate")
    g.add_edge("review_gate", "reporter")
    g.add_edge("reporter", END)
    return g.compile(checkpointer=checkpointer)
