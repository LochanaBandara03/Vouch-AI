"""Reporter agent: writes the executive summary from counts and top findings only."""
from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

SYSTEM = (
    "You are the reporting agent of a financial audit system. Write the report for a finance "
    "director in this shape: one opening sentence summarising the audit, then 4 to 6 bullet "
    "points, each starting with '- ' and holding one fact. Wrap key figures in **double asterisks**. "
    "Cover the records checked and value flagged, confirmed versus rejected versus open, the rules "
    "with the most findings, the most serious confirmed cases with their record IDs, and rules with "
    "no confirmed issues. Use only the facts provided. Do not invent numbers, vendors, or findings. "
    "Mention that rejected findings were excluded as false positives when there are any. "
    "At most 150 words, no markdown headings."
)

_NUMBER = re.compile(r"\d[\d,]*\.?\d*")


def template_report(summary: dict) -> str:
    lines = [
        f"**Audit complete.** **{summary['records']:,} records** checked, "
        f"**{summary['flagged']} findings** flagged, worth **${summary['value_flagged']:,.2f}**.",
        f"- **Confirmed:** {summary['confirmed']} worth ${summary['value_confirmed']:,.2f}",
        f"- **Rejected as false positives:** {summary['rejected']}",
        f"- **Open, no review needed:** {summary['open']}",
        "- **By severity:** " + (", ".join(f"{k} {v}" for k, v in summary["by_severity"].items()) or "none"),
        "**By rule**",
    ]
    for rule, c in summary["by_rule"].items():
        lines.append(f"- {rule}: {c['flagged']} flagged, {c['confirmed']} confirmed, {c['rejected']} rejected")
    if not summary["by_rule"]:
        lines.append("- none")
    return "\n".join(lines)


def _numbers(text: str) -> set[float]:
    return {round(float(n.rstrip(".,").replace(",", "")), 2) for n in _NUMBER.findall(text)}


def write_report(llm, summary: dict, top_findings: list[dict]) -> str:
    """LLM summary, or the template if there is no LLM, it fails, or it cites a number
    that is not in the facts it was given."""
    fallback = template_report(summary)
    if llm is None:
        return fallback
    try:
        facts = f"Counts: {summary}\nTop findings: {top_findings}"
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
