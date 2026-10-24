from types import SimpleNamespace

from app.agents.llm import get_llm
from app.agents.planner import Plan, plan_audit
from app.agents.reporter import template_report, write_report
from app.rules.financial import RULES

SUMMARY = {"records": 1200, "flagged": 14, "confirmed": 5, "rejected": 2, "open": 7,
           "value_flagged": 120000.0, "value_confirmed": 50000.0,
           "by_severity": {"high": 5, "medium": 7, "low": 2},
           "by_rule": {"duplicate_payment": {"flagged": 5, "confirmed": 3, "rejected": 2}}}
TOP = [{"rule_id": "duplicate_payment", "severity": "high", "record_id": "PAY-1", "status": "approved",
        "explanation": "x"}]


class FakeLLM:
    def __init__(self, plan=None, text="", error=False):
        self.plan, self.text, self.error = plan, text, error

    def with_structured_output(self, schema):
        return self

    def invoke(self, messages):
        if self.error:
            raise RuntimeError("boom")
        return self.plan if self.plan is not None else SimpleNamespace(content=self.text)


def test_planner_without_llm_or_scope_runs_everything():
    assert plan_audit(None, "payments")[0] == list(RULES)
    assert plan_audit(FakeLLM(), None)[0] == list(RULES)


def test_planner_filters_unknown_ids_and_duplicates():
    llm = FakeLLM(plan=Plan(checks=["duplicate_payment", "made_up", "duplicate_payment"], reason="dupes"))
    assert plan_audit(llm, "duplicates") == (["duplicate_payment"], "dupes")


def test_planner_falls_back_on_error_or_empty_choice():
    assert plan_audit(FakeLLM(error=True), "x")[0] == list(RULES)
    assert plan_audit(FakeLLM(plan=Plan(checks=["nope"], reason="r")), "x")[0] == list(RULES)


def test_reporter_uses_llm_text_when_numbers_match():
    text = "We flagged 14 findings and confirmed 5. 2 were rejected."
    assert write_report(FakeLLM(text=text), SUMMARY, TOP) == text


def test_reporter_matches_amounts_with_different_decimals():
    text = "**14 findings** flagged, worth **$120,000.00**."
    assert write_report(FakeLLM(text=text), SUMMARY, TOP) == text


def test_reporter_accepts_record_count():
    text = "Of 1,200 records checked, 14 were flagged."
    assert write_report(FakeLLM(text=text), SUMMARY, TOP) == text


def test_template_reports_records_flagged_and_outcomes():
    report = template_report(SUMMARY)
    assert "**1,200 records** checked, **14 findings** flagged, worth **$120,000.00**." in report
    assert "- **Confirmed:** 5 worth $50,000.00" in report
    assert "- **Rejected as false positives:** 2" in report
    assert "- duplicate_payment: 5 flagged, 3 confirmed, 2 rejected" in report


def test_reporter_rejects_invented_numbers_and_errors():
    assert write_report(FakeLLM(text="We found 99 issues."), SUMMARY, TOP) == template_report(SUMMARY)
    assert write_report(FakeLLM(error=True), SUMMARY, TOP) == template_report(SUMMARY)
    assert write_report(FakeLLM(text="  "), SUMMARY, TOP) == template_report(SUMMARY)
    assert write_report(None, SUMMARY, TOP) == template_report(SUMMARY)


def test_get_llm_returns_none_without_config():
    assert get_llm(None) is None
    assert get_llm("groq:llama-3.3-70b-versatile", None) is None
