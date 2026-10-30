import re
from pathlib import Path

import pytest

from app.services.lifecycle import (
    ACTIVE,
    COUNTED_STATUSES,
    STATUSES,
    TERMINAL,
    IllegalTransition,
    check_transition,
    sources_for,
    with_flags,
)

SCHEMA = Path(__file__).resolve().parents[2] / "supabase" / "schema.sql"
LIVE = [s for s in STATUSES if s not in TERMINAL]


def test_statuses_match_the_schema_check_constraint():
    block = re.search(r"default 'queued' check \(status in \((.*?)\)\)", SCHEMA.read_text(encoding="utf-8"), re.S)
    assert tuple(re.findall(r"'(\w+)'", block.group(1))) == STATUSES


def test_a_run_moves_through_every_stage_in_order():
    path = ["queued", "planning", "detecting", "awaiting_review", "resuming", "reporting", "completed"]
    for current, target in zip(path, path[1:]):
        check_transition(current, target)


def test_detection_without_review_goes_straight_to_reporting():
    check_transition("detecting", "reporting")


def test_stages_cannot_be_skipped():
    with pytest.raises(IllegalTransition):
        check_transition("planning", "reporting")


@pytest.mark.parametrize("status", LIVE)
def test_any_live_run_can_fail(status):
    check_transition(status, "failed")


@pytest.mark.parametrize("terminal", sorted(TERMINAL))
def test_finished_runs_do_not_move(terminal):
    for target in STATUSES:
        with pytest.raises(IllegalTransition):
            check_transition(terminal, target)


def test_nothing_moves_back_to_queued():
    assert sources_for("queued") == []


def test_active_flag_matches_the_statuses_the_pages_poll_for():
    assert ACTIVE == {"queued", "planning", "detecting", "resuming", "reporting"}
    assert with_flags({"status": "awaiting_review"})["active"] is False
    assert with_flags({"status": "reporting"})["active"] is True


def test_findings_counted_excludes_runs_that_have_not_reached_review():
    assert COUNTED_STATUSES == {"awaiting_review", "resuming", "reporting", "completed"}
    assert with_flags({"status": "detecting"})["findings_counted"] is False
    assert with_flags({"status": "failed"})["findings_counted"] is False
