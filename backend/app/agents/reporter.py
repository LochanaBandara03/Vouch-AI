"""Reporter agent: writes the executive summary from counts and top findings only."""
from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

SYSTEM = (
    "You are the reporting agent of a financial audit system. Write a short executive "
    "summary (at most 150 words, plain prose, no markdown headings) for a finance director. "
    "Use only the facts provided. Do not invent numbers, vendors, or findings. Mention that "
    "rejected findings were excluded as false positives when there are any."
)

_NUMBER = re.compile(r"\d[\d,]*\.?\d*")


def template_report(summary: dict) -> str:
    lines = [
        f"Audit complete: {summary['total']} findings confirmed "
        f"({summary['false_positives']} rejected as false positives).",
        "By severity: " + (", ".join(f"{k} {v}" for k, v in summary["by_severity"].items()) or "none"),
        "By rule: " + (", ".join(f"{k} {v}" for k, v in summary["by_rule"].items()) or "none"),
    ]
    return "\n".join(lines)


def _numbers(text: str) -> set[str]:
    return {n.rstrip(".,").replace(",", "") for n in _NUMBER.findall(text)}


def write_report(llm, summary: dict, top_findings: list[dict]) -> str:
    """LLM summary, or the template if there is no LLM, it fails, or it cites a number
    that is not in the facts it was given."""
    fallback = template_report(summary)
    if llm is None:
        return fallback
    try:
        raised = summary["total"] + summary["false_positives"]
        facts = f"Counts: {summary}\nFindings raised before review: {raised}\nTop findings: {top_findings}"
        text = str(llm.invoke([("system", SYSTEM), ("human", facts)]).content).strip()
        if not text:
            return fallback
        if _numbers(text) - _numbers(facts):
            log.warning("Reporter LLM cited numbers not in the facts; using template report")
            return fallback
        return text
    except Exception:
        log.exception("Reporter LLM failed; using template report")
        return fallback
