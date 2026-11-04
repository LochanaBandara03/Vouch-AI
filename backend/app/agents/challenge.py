"""Evidence-and-challenge stage for high-risk findings: investigator -> skeptic -> adjudicator.

Rules find, agents reason. This stage reads pending_review findings and writes one ADVISORY row per
finding to `finding_challenges`. It never creates, alters or re-statuses a finding: each agent works on a
deep copy, and the only write is Store.save_challenges. Without a model every row is a rule-based evidence
pack with recommendation 'unsure'.
"""
from __future__ import annotations

import copy
import json
import logging
from collections import Counter

from pydantic import BaseModel, Field

from app.agents.adjudicator import RECOMMENDATIONS, SYSTEM as ADJUDICATOR_SYSTEM, adjudicate, guard
from app.agents.investigator import finding_facts, investigate, pack_facts, pack_ids
from app.agents.reporter import _numbers
from app.agents.skeptic import (
    MAX_MODEL_ARGUMENTS, MAX_TEXT, SYSTEM as SKEPTIC_SYSTEM, Argument, argue, check_argument, code_arguments,
)

log = logging.getLogger(__name__)

MAX_LLM_FINDINGS = 1  # per run; findings beyond it (lowest risk first) get the rule-based pack

SYSTEM = (SKEPTIC_SYSTEM + "\n\n" + ADJUDICATOR_SYSTEM +
          "\n\nDo both in one reply: first the skeptic's arguments, then the adjudicator's verdict.")


class Review(BaseModel):
    """One model reply covering the skeptic and the adjudicator: one call per finding instead of two."""
    arguments: list[Argument] = Field(default_factory=list)
    recommendation: str = Field(description="likely_true, likely_false_positive or unsure")
    reasoning: str = Field(description="At most three sentences")
    records: list[str] = Field(default_factory=list, description="Record IDs the reasoning rests on")


def review_with_model(finding: dict, pack: dict, llm) -> tuple[dict, dict]:
    """(skeptic, verdict) from one model call. Code arguments always kept; any model output must pass the
    same checks as the separate skeptic and adjudicator. A failed call keeps the code arguments and an
    advisory 'unsure'."""
    found = code_arguments(finding, pack)
    skeptic = {"arguments": found, "mode": "rules", "dropped": 0}
    facts = [*finding_facts(finding), *pack_facts(pack)]
    arguments = [f"- {a['kind']}: {a['text']}" for a in found] or ["none"]
    try:
        reply = llm.with_structured_output(Review).invoke([("system", SYSTEM), ("human", "\n".join(
            ["FINDING:", *finding_facts(finding), "", "EVIDENCE:", *pack_facts(pack), "",
             "ARGUMENTS THE CODE FOUND:", *arguments]))])
    except Exception as exc:  # noqa: BLE001
        log.exception("Review model failed; code arguments kept, advisory 'unsure'")
        return skeptic, {**adjudicate(finding, pack, skeptic, None),
                         "guard": f"model failed: {type(exc).__name__}"}
    allowed, numbers = pack_ids(finding, pack), _numbers("\n".join(facts))
    covered = {a["kind"] for a in found}
    skeptic["mode"] = "llm"
    for a in (reply.arguments or [])[:MAX_MODEL_ARGUMENTS]:
        arg = {"kind": (a.kind or "").strip(), "text": (a.text or "").strip()[:MAX_TEXT],
               "records": [str(r).strip() for r in a.records or []], "source": "llm"}
        if check_argument(arg, allowed, numbers) or (arg["kind"] in covered and arg["kind"] != "other"):
            skeptic["dropped"] += 1
            continue
        covered.add(arg["kind"])
        skeptic["arguments"].append(arg)
    verdict = {"recommendation": (reply.recommendation or "").strip().lower(),
               "reasoning": (reply.reasoning or "").strip()[:600],
               "records": [str(r).strip() for r in reply.records or []]}
    why = guard(verdict, allowed, "\n".join(facts + [a["text"] for a in skeptic["arguments"]]), skeptic)
    if why:
        log.warning("Review verdict not used for %s: %s", finding.get("id"), why)
        return skeptic, {**adjudicate(finding, pack, skeptic, None), "guard": why}
    return skeptic, {**verdict, "mode": "llm", "guard": None}


def model_name(llm) -> str | None:
    if llm is None:
        return None
    return str(getattr(llm, "model_name", None) or getattr(llm, "model", None) or type(llm).__name__)


def challenge_finding(finding: dict, source, llm=None) -> dict:
    """One advisory row. `finding` is never changed: the agents see a deep copy."""
    f = copy.deepcopy(finding)
    pack = investigate(f, source, llm)
    if llm is None:
        skeptic = argue(f, pack, None)
        verdict = adjudicate(f, pack, skeptic, None)
    else:
        skeptic, verdict = review_with_model(f, pack, llm)
    used = "llm" if "llm" in (pack["investigator"], skeptic["mode"], verdict["mode"]) else "rules"
    row = {
        "finding_id": finding["id"], "rule_id": finding["rule_id"],
        "recommendation": verdict["recommendation"], "reasoning": verdict["reasoning"],
        "evidence": pack, "arguments": skeptic["arguments"],
        "mode": used, "model": model_name(llm) if used == "llm" else None,
        "guard": verdict["guard"],
        "trace": {"investigator": pack["investigator"], "skeptic": skeptic["mode"], "adjudicator": verdict["mode"],
                  "skeptic_dropped": skeptic["dropped"], "verdict_records": verdict["records"]},
    }
    return json.loads(json.dumps(row, default=str))


def failed_row(finding: dict, exc: Exception) -> dict:
    return {"finding_id": finding["id"], "rule_id": finding["rule_id"], "recommendation": "unsure",
            "reasoning": f"Advisory 'unsure': the evidence could not be gathered ({type(exc).__name__}). "
                         "The reviewer decides.",
            "evidence": {"steps": [], "records": [], "error": type(exc).__name__}, "arguments": [],
            "mode": "rules", "model": None, "guard": None, "trace": {"error": type(exc).__name__}}


def run_challenges(findings: list[dict], source, llm=None, max_llm: int = MAX_LLM_FINDINGS) -> tuple[list[dict], dict]:
    """(rows, stats). Only pending_review findings are challenged. The model is used for the first
    `max_llm` of them, highest risk first; the rest, and any finding whose challenge fails, get a
    rule-based row. A failure never stops the stage."""
    queue = sorted((f for f in findings if f.get("status", "pending_review") == "pending_review"),
                   key=lambda f: (-float(f.get("risk_score") or 0), str(f["id"])))
    rows, errors = [], 0
    for n, f in enumerate(queue):
        try:
            rows.append(challenge_finding(f, source, llm if n < max_llm else None))
        except Exception as exc:  # noqa: BLE001
            log.exception("Challenge failed for finding %s", f.get("id"))
            errors += 1
            rows.append(failed_row(f, exc))
    counts = Counter(r["recommendation"] for r in rows)
    stats = {"findings": len(rows), "llm": sum(r["mode"] == "llm" for r in rows), "errors": errors,
             "guarded": sum(bool(r["guard"]) for r in rows),
             "recommendations": {k: counts.get(k, 0) for k in RECOMMENDATIONS}}
    return rows, stats
