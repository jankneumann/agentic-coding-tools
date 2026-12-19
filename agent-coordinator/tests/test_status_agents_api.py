"""GET /status/agents grouped read model (design D11)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src import session_board
from src.config import reset_config
from src.coordination_api import create_coordination_api

KEY = {"X-API-Key": "k1"}


def _row(sid: str, **extra: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    return {
        "id": sid,
        "agent_id": "claude-local",
        "agent_type": "claude_code",
        "handle": f"claude-{sid}",
        "project": "o/r",
        "change_id": "add-x",
        "phase": "IMPLEMENT",
        "phase_source": "artifacts",
        "phase_archetype": "implementer",
        "tasks_done": 1,
        "tasks_total": 3,
        "work_package": None,
        "status_message": "hi",
        "needs_human": False,
        "last_event": "tick",
        "last_report_at": now,
        "delivery_mode": "hook",
        "metadata": {},
        "ended_at": None,
        **extra,
    }


class _Rows:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    async def fetch_sessions(self) -> list[dict[str, Any]]:
        return self.rows


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    reset_config()
    monkeypatch.setenv("SUPABASE_URL", "http://localhost:54321")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "test-service-key")
    monkeypatch.setenv("COORDINATION_API_KEYS", "k1")
    reset_config()
    yield TestClient(create_coordination_api())
    reset_config()


def _serve(monkeypatch: pytest.MonkeyPatch, rows: list[dict[str, Any]]) -> None:
    monkeypatch.setattr(session_board, "fetch_sessions", _Rows(rows).fetch_sessions)


def test_without_key_is_401(client: TestClient) -> None:
    assert client.get("/status/agents").status_code == 401


def test_groups_by_project_then_change(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _serve(
        monkeypatch,
        [
            _row("a"),
            _row("b"),
            _row("c", change_id="add-y"),
            _row("d", project="o/other"),
        ],
    )

    body = client.get("/status/agents", headers=KEY).json()

    projects = {p["project"]: p for p in body["projects"]}
    assert set(projects) == {"o/r", "o/other"}
    efforts = {e["change_id"]: e for e in projects["o/r"]["efforts"]}
    assert {s["session_id"] for s in efforts["add-x"]["sessions"]} == {"a", "b"}
    assert {s["session_id"] for s in efforts["add-y"]["sessions"]} == {"c"}
    assert "generated_at" in body


def test_session_without_change_id_has_its_own_group(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _serve(monkeypatch, [_row("a"), _row("n", change_id=None)])

    body = client.get("/status/agents", headers=KEY).json()

    efforts = {e["change_id"]: e for e in body["projects"][0]["efforts"]}
    assert [s["session_id"] for s in efforts[None]["sessions"]] == ["n"]


def test_mid_turn_silence_is_stale_and_at_rest_is_waiting(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = datetime.now(UTC) - timedelta(hours=2)
    _serve(
        monkeypatch,
        [
            _row("mid", last_event="prompt", last_report_at=old),
            _row("rest", last_event="stop", last_report_at=old),
        ],
    )

    sessions = {
        s["session_id"]: s
        for s in client.get("/status/agents", headers=KEY).json()["projects"][0]["efforts"][0][
            "sessions"
        ]
    }

    assert sessions["mid"]["state"] == "stale"
    assert sessions["rest"]["state"] == "waiting"


def test_session_fields_and_zero_queue(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _serve(monkeypatch, [_row("a")])

    s = client.get("/status/agents", headers=KEY).json()["projects"][0]["efforts"][0][
        "sessions"
    ][0]

    assert s["phase_archetype"] == "implementer"
    assert s["queued_messages"] == 0
    assert s["state"] == "working"
    assert s["handle"] == "claude-a"
    assert isinstance(s["last_report_at"], str)


def test_queued_messages_counts_queued_deliveries(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def counts() -> dict[str, int]:
        return {"a": 2}

    _serve(monkeypatch, [_row("a"), _row("b")])
    monkeypatch.setattr(session_board, "fetch_queued_counts", counts)

    sessions = client.get("/status/agents", headers=KEY).json()["projects"][0]["efforts"][0][
        "sessions"
    ]

    assert {s["session_id"]: s["queued_messages"] for s in sessions} == {"a": 2, "b": 0}


def test_queued_counts_skip_the_query_while_messaging_is_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    reset_config()
    monkeypatch.delenv("COORDINATOR_MESSAGING_ENABLED", raising=False)
    reset_config()
    assert asyncio.run(session_board.fetch_queued_counts()) == {}


def test_ended_session_shown_with_state_ended(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _serve(monkeypatch, [_row("e", ended_at=datetime.now(UTC), last_event="end")])

    s = client.get("/status/agents", headers=KEY).json()["projects"][0]["efforts"][0][
        "sessions"
    ][0]

    assert s["state"] == "ended"
