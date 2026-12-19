"""Derived session state (design D4)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.session_board import derive_state

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
WORKING = 900
WAITING = 86400


def _state(last_event: str | None, age_s: float, ended: bool = False) -> str:
    return derive_state(
        last_event=last_event,
        last_report_at=NOW - timedelta(seconds=age_s),
        ended_at=NOW if ended else None,
        now=NOW,
        working_limit=WORKING,
        waiting_limit=WAITING,
    )


@pytest.mark.parametrize("event", ["prompt", "tick", "subagent_stop"])
def test_mid_turn_report_within_limit_is_working(event: str) -> None:
    assert _state(event, WORKING - 1) == "working"


@pytest.mark.parametrize("event", ["prompt", "tick", "subagent_stop"])
def test_mid_turn_report_past_limit_is_stale(event: str) -> None:
    assert _state(event, WORKING + 1) == "stale"


@pytest.mark.parametrize("event", ["session_start", "stop"])
def test_at_rest_within_waiting_limit_is_waiting(event: str) -> None:
    # Far beyond the working limit: an idle session is not stale for that.
    assert _state(event, WORKING * 10) == "waiting"


@pytest.mark.parametrize("event", ["session_start", "stop"])
def test_at_rest_past_waiting_limit_is_stale(event: str) -> None:
    assert _state(event, WAITING + 1) == "stale"


def test_ended_session_is_ended_whatever_its_last_event() -> None:
    assert _state("prompt", 5, ended=True) == "ended"


def test_end_event_is_ended() -> None:
    assert _state("end", 5) == "ended"


def test_no_report_time_is_stale() -> None:
    state = derive_state(
        last_event="prompt",
        last_report_at=None,
        ended_at=None,
        now=NOW,
        working_limit=WORKING,
        waiting_limit=WAITING,
    )
    assert state == "stale"
