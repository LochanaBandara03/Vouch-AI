"""Data-creation agent: a plain-English request in, a verified synthetic dataset out.

    cd backend
    uv run python ../data_gen/create_dataset.py "realistic data, 800 purchase orders, many near-misses" --out ../data_gen/out

A small LangGraph workflow, interpret -> generate -> verify:

  interpret  An LLM turns the request into a spec (size, how many of each anomaly, which hard
             negatives). With no LLM, or on any error, a keyword parser builds the spec instead.
  generate   The spec is clamped to safe limits, then the seeded generator writes every row.
  verify     Deterministic checks: planted counts, precision and recall of the real rules, how the
             hard negatives behave, and that the answer key leaks no record IDs.

The LLM never writes rows or labels, so the answer key stays exact. Same principle as the audit
graph: models plan, deterministic code produces facts.
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from pathlib import Path
from typing import TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from langgraph.graph import END, START, StateGraph  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from evaluate import evaluate, evaluate_negatives  # noqa: E402
from generate import DEFAULT_COUNTS, HARD_DEFAULTS, NEGATIVE_KINDS, Dataset, build, write  # noqa: E402

log = logging.getLogger(__name__)

POOL_NEGATIVES = ("at_limit_approvals", "within_tolerance_variance", "instalments",
                  "repeat_orders", "month_end_weekend_postings", "delegated_approvals")
NOT_POOLED = ("ghost_vendor", "employee_vendor_match")  # anomalies that build their own records
NEGATIVE_CAPS = {"recurring_rent": 12, "late_evening_logins": 200}
ID_PATTERN = re.compile(r"\b(?:PAY|INV|PO|JE|LOG)\d")

SYSTEM = f"""You configure a synthetic data generator for a financial audit system.
Turn the user's request into a spec and nothing else.

Rules:
- Set a field only when the request mentions it. Unmentioned fields keep their defaults.
- Use only the names listed below. If the request asks for something not listed, leave it out and say so in the reason.
- reason: one sentence stating how you read the request.

Anomalies: real problems the audit rules must find. Defaults: {DEFAULT_COUNTS}.
Set a count only to change it. A count of 0 removes that anomaly.

Hard negatives: legitimate records that look suspicious, to test false positives. None by default.
When the user asks for realistic or hard data, use these defaults: {HARD_DEFAULTS}. Adjust them if the user names numbers.
- month_end_weekend_postings: month-end close postings that the off-hours rule flags.
- repeat_orders: genuine repeat purchases that the duplicate rule flags.
- within_tolerance_variance: invoices 3 to 4.5% over the PO, inside the 5% tolerance.
- instalments: one invoice paid in 2 or 3 parts.
- at_limit_approvals: an amount exactly equal to the approver's limit.
- recurring_rent: identical monthly payments, at most 12.
- late_evening_logins: noise in the audit logs.
- delegated_approvals: payments whose approval the log shows under a delegate, with the delegation stated.
- legitimate_bank_changes: vendor bank changes with no payment in the next 3 days.

pos: number of purchase orders, 100 to 5000, default 600."""


class Item(BaseModel):
    name: str
    count: int


class SpecRequest(BaseModel):
    """What the LLM fills in. Lists instead of dicts so every provider's structured output accepts it."""
    pos: int | None = Field(None, description="Number of purchase orders")
    counts: list[Item] = Field(default_factory=list, description="Anomaly counts to change")
    negatives: list[Item] = Field(default_factory=list, description="Hard negative counts to plant")
    reason: str = Field("", description="One sentence on how the request was read")


class CreatorState(TypedDict, total=False):
    request: str
    seed: int | None
    out: str
    spec: dict
    source: str            # "llm" or "fallback"
    plan: dict             # the clamped spec that was actually generated
    warnings: list[str]
    data: Dataset
    evaluation: dict
    checks: list[dict]
    summary: str


def fallback_spec(request: str) -> dict:
    """Deterministic reading of the request: size, seed and whether hard negatives were asked for."""
    text = request.lower()
    spec: dict = {"counts": {}, "negatives": {}}
    size = re.search(r"(\d[\d,]*)\s*(?:pos\b|purchase orders|orders)", text)
    if size:
        spec["pos"] = int(size.group(1).replace(",", ""))
    if re.search(r"hard|near.?miss|realistic|tricky|negative|false.?positive", text):
        spec["negatives"] = dict(HARD_DEFAULTS)
    return spec


def _int(value) -> int:
    return int(value)


def normalise(spec: dict) -> tuple[dict, list[str]]:
    """Clamp a spec from any source so the generator can always honour it."""
    warnings: list[str] = []
    pos = min(max(_int(spec.get("pos") or 600), 100), 5000)
    counts = dict(DEFAULT_COUNTS)
    for name, value in (spec.get("counts") or {}).items():
        if name in DEFAULT_COUNTS:
            counts[name] = min(max(_int(value), 0), 50)
        else:
            warnings.append(f"ignored unknown anomaly {name!r}")
    negatives = {kind: 0 for kind in NEGATIVE_KINDS}
    for name, value in (spec.get("negatives") or {}).items():
        if name in negatives:
            negatives[name] = min(max(_int(value), 0), NEGATIVE_CAPS.get(name, 50))
        else:
            warnings.append(f"ignored unknown hard negative {name!r}")

    # Anomalies and most negatives each use up a different clean payment.
    drawn = [(counts, k) for k in counts if k not in NOT_POOLED] + [(negatives, k) for k in POOL_NEGATIVES]
    total = sum(group[k] for group, k in drawn)
    budget = pos // 2
    if total > budget:
        factor = budget / total
        for group, k in drawn:
            if group[k]:
                group[k] = max(1, int(group[k] * factor))
        warnings.append(f"scaled counts down to fit {pos} purchase orders")
    return {"pos": pos, "counts": counts, "negatives": negatives}, warnings


def build_graph(llm=None):
    def interpret(state: CreatorState):
        spec, source = fallback_spec(state["request"]), "fallback"
        if llm is not None and state["request"].strip():
            try:
                raw = llm.with_structured_output(SpecRequest).invoke(
                    [("system", SYSTEM), ("human", state["request"])])
                spec = {"pos": raw.pos, "counts": {i.name: i.count for i in raw.counts},
                        "negatives": {i.name: i.count for i in raw.negatives}}
                source = "llm"
            except Exception:
                log.exception("Data-creation LLM failed; using the keyword parser")
        return {"spec": spec, "source": source}

    def generate(state: CreatorState):
        plan, warnings = normalise(state["spec"])
        seed = state["seed"] if state.get("seed") is not None else 42
        plan["seed"] = seed
        data = build(plan["pos"], seed, plan["counts"], plan["negatives"])
        write(data, Path(state["out"]))
        return {"plan": plan, "warnings": warnings, "data": data}

    def verify(state: CreatorState):
        data, plan = state["data"], state["plan"]
        checks = []

        short = {k: (data.planted[k], want) for k, want in plan["counts"].items() if data.planted[k] != want}
        short |= {k: (data.planted[k], want) for k, want in plan["negatives"].items() if data.planted[k] != want}
        checks.append({"check": "planted what was asked",
                       "ok": not short, "detail": {k: f"{got}/{want}" for k, (got, want) in short.items()}})

        leaked = [n for n in data.labels["note"].tolist() + data.negatives["note"].tolist() if ID_PATTERN.search(n)]
        checks.append({"check": "answer key notes contain no record IDs", "ok": not leaked, "detail": leaked[:3]})

        ids = data.labels[data.labels["record_type"] == "payment"]["record_id"]
        newest = int(data.frames["payments"]["payment_id"].str[3:].astype(int).max())
        clustered = len(ids) > 0 and int(ids.str[3:].astype(int).min()) > newest * 0.8
        checks.append({"check": "labelled payments are spread across the ID range", "ok": not clustered, "detail": ""})

        evaluation = {"rules": evaluate(data.frames, data.labels),
                      "negatives": evaluate_negatives(data.frames, data.negatives) if len(data.negatives) else {}}
        out = Path(state["out"])
        (out / "spec.json").write_text(json.dumps({**plan, "source": state["source"]}, indent=2), encoding="utf-8")
        (out / "evaluation.json").write_text(json.dumps(evaluation, indent=2), encoding="utf-8")
        return {"checks": checks, "evaluation": evaluation, "summary": _summary(state, checks, evaluation)}

    g = StateGraph(CreatorState)
    g.add_node("interpret", interpret)
    g.add_node("generate", generate)
    g.add_node("verify", verify)
    g.add_edge(START, "interpret")
    g.add_edge("interpret", "generate")
    g.add_edge("generate", "verify")
    g.add_edge("verify", END)
    return g.compile()


def _summary(state: CreatorState, checks: list[dict], evaluation: dict) -> str:
    data, plan = state["data"], state["plan"]
    lines = [f"Spec read by {state['source']}: {plan['pos']} purchase orders, seed {plan['seed']}, "
             f"{len(data.labels)} real anomalies, {len(data.negatives)} hard-negative records.",
             f"Wrote {sum(len(f) for f in data.frames.values())} rows to {state['out']}"]
    lines += [f"warning: {w}" for w in state.get("warnings", [])]
    lines += [f"{'ok  ' if c['ok'] else 'FAIL'} {c['check']}" + (f" {c['detail']}" if not c["ok"] else "")
              for c in checks]
    lines.append(f"{'rule':<24}{'labels':>7}{'flagged':>9}{'precision':>11}{'recall':>8}")
    lines += [f"{r:<24}{m['labels']:>7}{m['flagged']:>9}{m['precision']:>11.2f}{m['recall']:>8.2f}"
              for r, m in evaluation["rules"].items()]
    return "\n".join(lines)


def create_dataset(request: str, out: str | Path, seed: int | None = None, llm=None) -> CreatorState:
    return build_graph(llm).invoke({"request": request, "seed": seed, "out": str(out)})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("request", nargs="?", default="", help="what dataset you want, in plain English")
    parser.add_argument("--out", default="out")
    parser.add_argument("--seed", type=int, default=None, help="fix the seed (default 42)")
    args = parser.parse_args()

    llm = None
    try:
        from app.agents.llm import get_llm
        from app.core.config import get_settings

        settings = get_settings()
        llm = get_llm(settings.llm_model, settings.groq_api_key)
    except Exception:
        log.warning("No LLM configured; using the keyword parser")
    print(create_dataset(args.request, args.out, args.seed, llm)["summary"])


if __name__ == "__main__":
    main()
