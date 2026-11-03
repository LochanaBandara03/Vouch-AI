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

from app.agents.adjudicator import RECOMMENDATIONS, adjudicate
from app.agents.investigator import investigate
from app.agents.skeptic import argue

log = logging.getLogger(__name__)

MAX_LLM_FINDINGS = 20  # per run; findings beyond it (lowest risk first) get the rule-based pack


def model_name(llm) -> str | None:
    if llm is None:
        return None
    return str(getattr(llm, "model_name", None) or getattr(llm, "model", None) or type(llm).__name__)


def challenge_finding(finding: dict, source, llm=None) -> dict:
    """One advisory row. `finding` is never changed: the agents see a deep copy."""
    f = copy.deepcopy(finding)
    pack = investigate(f, source, llm)
    skeptic = argue(f, pack, llm)
    verdict = adjudicate(f, pack, skeptic, llm)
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
