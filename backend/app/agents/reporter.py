"""Reporter agent: writes the executive summary from counts and top findings only."""
from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

SYSTEM = """You write the closing report of a financial audit for a finance director.
The facts are final. Deterministic rules produced them and a human reviewer decided the statuses.
Report them. Never add to them or question them.

Terms, used exactly:
- Flagged: a finding raised by a rule.
- Confirmed: a flagged finding a reviewer approved. These are the real issues.
- Rejected: a flagged finding a reviewer dismissed as a false positive. Not an issue.
- Open: a medium or low finding that needs no review. Never call it pending.
- Suppressed: a flagged finding that matched a reviewer's earlier "suppress similar" rejection. It was
  saved, not reviewed, and is neither open nor confirmed. State the count when it is above zero.

Format, plain text:
1. One opening sentence with the bottom line: records checked, findings flagged, findings confirmed.
2. Four to six bullet lines, each starting with "- ", one fact per line, most important first.
   Cover the confirmed cases with their record IDs and amounts, the rules behind confirmed issues,
   rules with no confirmed issues, the rejected and open counts, and the value at stake.
Wrap every figure, dollar amount and record ID in **double asterisks**. Write amounts as $1,234.56.
Use only ASCII characters. No headings, no tables, no other markdown.

Rules:
- Use only numbers, IDs, and rule names that appear in the facts. Do not round, estimate, or infer.
- Describe a finding as confirmed only when the facts show its status as confirmed.
- If nothing was confirmed, say so plainly.
- If nothing was flagged, say so in one sentence and stop.
- Use the counts instead of vague words such as "several" or "many".
- Do not recommend actions. You may state what is still open.
- Mention rejected findings as false positives when there are any.
- At most 130 words."""

_NUMBER = re.compile(r"\d[\d,]*\.?\d*")


def template_report(summary: dict) -> str:
    lines = [
        f"**Audit complete.** **{summary['records']:,} records** checked, "
        f"**{summary['flagged']} findings** flagged, worth **${summary['value_flagged']:,.2f}**.",
        f"- **Confirmed:** {summary['confirmed']} worth ${summary['value_confirmed']:,.2f}",
        f"- **Rejected as false positives:** {summary['rejected']}",
        f"- **Open, no review needed:** {summary['open']}",
        *([f"- **Suppressed (matched an earlier rejection):** {summary['suppressed']}"] if summary.get("suppressed") else []),
        "- **By severity:** " + (", ".join(f"{k} {v}" for k, v in summary["by_severity"].items()) or "none"),
        "**By rule**",
    ]
    for rule, c in summary["by_rule"].items():
        extra = f", {c['suppressed']} suppressed" if c.get("suppressed") else ""
        lines.append(f"- {rule}: {c['flagged']} flagged, {c['confirmed']} confirmed, {c['rejected']} rejected{extra}")
    if not summary["by_rule"]:
        lines.append("- none")
    return "\n".join(lines)


def _numbers(text: str) -> set[float]:
    return {round(float(n.rstrip(".,").replace(",", "")), 2) for n in _NUMBER.findall(text)}


def _facts(summary: dict, top_findings: list[dict]) -> str:
    lines = [
        f"Records checked: {summary['records']}",
        f"Findings flagged: {summary['flagged']}, value ${summary['value_flagged']:,.2f}",
        f"Confirmed: {summary['confirmed']}, value ${summary['value_confirmed']:,.2f}",
        f"Rejected as false positives: {summary['rejected']}",
        f"Open (medium or low, no review needed): {summary['open']}",
        f"Suppressed (matched an earlier reviewer rejection, not reviewed): {summary.get('suppressed', 0)}",
        "By severity: " + (", ".join(f"{k} {v}" for k, v in summary["by_severity"].items()) or "none"),
        "By rule (flagged, confirmed, rejected, suppressed):",
    ]
    lines += [f"- {rule}: {c['flagged']}, {c['confirmed']}, {c['rejected']}, {c.get('suppressed', 0)}"
              for rule, c in summary["by_rule"].items()]
    lines.append("Top findings (rule, severity, record, status, explanation):")
    lines += [
        f"- {t['rule_id']}, {t['severity']}, {t['record_id']}, status {t['status']}: {t['explanation']}"
        for t in top_findings
    ]
    return "\n".join(lines)


def write_report(llm, summary: dict, top_findings: list[dict]) -> str:
    """LLM summary, or the template if there is no LLM, it fails, or it cites a number
    that is not in the facts it was given."""
    fallback = template_report(summary)
    if llm is None:
        return fallback
    try:
        facts = _facts(summary, top_findings)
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
