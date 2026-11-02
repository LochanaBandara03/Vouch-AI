from typing import TypedDict


class AuditState(TypedDict, total=False):
    # inputs, set by the API at start
    run_id: str
    dataset_id: str
    org_id: str
    scope: str | None
    # planner
    checks: list[str]
    plan_reason: str
    # detector
    findings_count: int
    review_required: int
    population: dict      # the Benford population test result (never a finding), for the report
    # reporter
    summary: dict
