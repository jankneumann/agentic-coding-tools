"""POST /status/report stores per-session status (design D3).

The real ``DiscoveryService`` runs over a small in-memory table, so the tests
see which row an update lands on. The same behaviour against PostgreSQL is in
``tests/integration/postgres/test_session_board_postgres.py``.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src import discovery
from src.config import reset_config
from src.coordination_api import create_coordination_api
from src.discovery import DiscoveryService


class _MemoryDb:
    """Just enough of the database client for status reports."""

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = {r["id"]: r for r in rows}
        self.rpc_calls: list[tuple[str, dict[str, Any]]] = []

    async def query(self, table: str, query_params: str | None = None, select: str = "*"):
        assert table == "agent_sessions"
        assert query_params and query_params.startswith("id=eq.")
        row = self.rows.get(query_params.split("=eq.", 1)[1].split("&")[0])
        return [dict(row)] if row else []

    async def update(self, table: str, match: dict, data: dict, return_data: bool = True):
        assert table == "agent_sessions"
        row = self.rows[match["id"]]
        row.update(data)
        return [dict(row)]

    async def rpc(self, name: str, params: dict[str, Any]):
        self.rpc_calls.append((name, params))
        return {"success": True, "session_id": params.get("p_session_id")}


def _session(sid: str, agent_id: str = "claude-local", **extra: Any) -> dict[str, Any]:
    return {
        "id": sid,
        "agent_id": agent_id,
        "agent_type": "claude_code",
        "handle": "claude-1",
        "phase": None,
        "change_id": None,
        "tasks_done": None,
        "tasks_total": None,
        "status_message": None,
        "last_event": "session_start",
        "ended_at": None,
        **extra,
    }


CLAUDE_KEY = {"X-API-Key": "k-claude"}
CODEX_KEY = {"X-API-Key": "k-codex"}


@pytest.fixture
def db() -> _MemoryDb:
    return _MemoryDb([_session("s1", handle="claude-1"), _session("s2", handle="claude-2")])


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, db: _MemoryDb):
    reset_config()
    monkeypatch.setenv("SUPABASE_URL", "http://localhost:54321")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "test-service-key")
    monkeypatch.setenv("COORDINATION_API_KEYS", "k-claude,k-codex")
    monkeypatch.setenv(
        "COORDINATION_API_KEY_IDENTITIES",
        json.dumps(
            {
                "k-claude": {"agent_id": "claude-local", "agent_type": "claude_code"},
                "k-codex": {"agent_id": "codex-local", "agent_type": "codex"},
            }
        ),
    )
    reset_config()
    monkeypatch.setattr(discovery, "_discovery_service", DiscoveryService(db))  # type: ignore[arg-type]
    yield TestClient(create_coordination_api())
    reset_config()


def test_report_stores_stage_on_named_session(client: TestClient, db: _MemoryDb) -> None:
    response = client.post(
        "/status/report",
        headers=CLAUDE_KEY,
        json={
            "session_id": "s1",
            "change_id": "add-coordinator-message-board",
            "phase": "IMPLEMENT",
            "tasks_done": 4,
            "tasks_total": 12,
            "message": "working on 2.4",
            "lifecycle_event": "tick",
            "project": "o/r",
            "phase_source": "artifacts",
            "work_package": "wp-a",
            "delivery_mode": "hook",
            "needs_human": True,
        },
    )

    assert response.status_code == 200, response.text
    row = db.rows["s1"]
    assert row["change_id"] == "add-coordinator-message-board"
    assert row["phase"] == "IMPLEMENT"
    assert (row["tasks_done"], row["tasks_total"]) == (4, 12)
    assert row["status_message"] == "working on 2.4"
    assert row["last_event"] == "tick"
    assert row["project"] == "o/r"
    assert row["phase_source"] == "artifacts"
    assert row["work_package"] == "wp-a"
    assert row["delivery_mode"] == "hook"
    assert row["needs_human"] is True
    assert row["last_report_at"] is not None
    assert row["ended_at"] is None


def test_sibling_session_is_unchanged(client: TestClient, db: _MemoryDb) -> None:
    before = dict(db.rows["s2"])

    client.post(
        "/status/report",
        headers=CLAUDE_KEY,
        json={"session_id": "s1", "phase": "VALIDATE", "lifecycle_event": "prompt"},
    )

    assert db.rows["s2"] == before


def test_report_without_session_id_stores_no_stage(client: TestClient, db: _MemoryDb) -> None:
    before = {k: dict(v) for k, v in db.rows.items()}

    response = client.post(
        "/status/report",
        json={"agent_id": "claude-local", "change_id": "x", "phase": "PLAN"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["inbox_count"] == 0
    assert db.rows == before


def test_old_payload_is_still_accepted(client: TestClient) -> None:
    response = client.post(
        "/status/report",
        json={
            "agent_id": "legacy-agent",
            "change_id": "",
            "phase": "SESSION_END",
            "message": "Session ended",
            "needs_human": False,
            "event_type": "status.phase_transition",
            "metadata": {"agent_type": "codex", "session_id": "", "event": "session.ended"},
        },
    )

    assert response.status_code == 200
    assert response.json()["success"] is True


def test_unsent_fields_keep_their_stored_values(client: TestClient, db: _MemoryDb) -> None:
    db.rows["s1"]["phase"] = "PLAN"
    db.rows["s1"]["change_id"] = "add-x"

    client.post(
        "/status/report",
        headers=CLAUDE_KEY,
        json={"session_id": "s1", "lifecycle_event": "tick"},
    )

    assert db.rows["s1"]["phase"] == "PLAN"
    assert db.rows["s1"]["change_id"] == "add-x"


def test_session_of_another_identity_is_refused(client: TestClient, db: _MemoryDb) -> None:
    before = dict(db.rows["s1"])

    response = client.post(
        "/status/report",
        headers=CODEX_KEY,
        json={"session_id": "s1", "phase": "IMPLEMENT", "lifecycle_event": "tick"},
    )

    assert response.status_code == 403
    assert db.rows["s1"] == before


def test_session_report_without_key_is_refused(client: TestClient, db: _MemoryDb) -> None:
    before = dict(db.rows["s1"])

    response = client.post("/status/report", json={"session_id": "s1", "phase": "X"})

    assert response.status_code == 401
    assert db.rows["s1"] == before


def test_unknown_session_is_404(client: TestClient) -> None:
    response = client.post(
        "/status/report", headers=CLAUDE_KEY, json={"session_id": "nope", "phase": "X"}
    )

    assert response.status_code == 404


def test_end_event_sets_end_time(client: TestClient, db: _MemoryDb) -> None:
    response = client.post(
        "/status/report",
        headers=CLAUDE_KEY,
        json={"session_id": "s1", "lifecycle_event": "end"},
    )

    assert response.status_code == 200
    assert db.rows["s1"]["ended_at"] is not None
    assert db.rows["s1"]["last_event"] == "end"
    assert db.rows["s2"]["ended_at"] is None


def test_bad_lifecycle_event_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/status/report",
        headers=CLAUDE_KEY,
        json={"session_id": "s1", "lifecycle_event": "explode"},
    )

    assert response.status_code == 422


def test_heartbeat_does_not_repeat_the_escalation(client: TestClient, db: _MemoryDb) -> None:
    """A repeat stop in an unchanged ESCALATE stage is a heartbeat, not a new alert.

    The stop hook downgrades the event to ``status.heartbeat`` once a stage has
    been announced, and still sends ``needs_human`` so the board keeps showing
    it. The flag is stored; the urgency is not raised a second time.
    """
    body = {"session_id": "s1", "change_id": "c", "phase": "ESCALATE", "needs_human": True}

    first = client.post(
        "/status/report", headers=CLAUDE_KEY, json={**body, "event_type": "status.escalated"}
    )
    repeat = client.post(
        "/status/report", headers=CLAUDE_KEY, json={**body, "event_type": "status.heartbeat"}
    )

    assert first.json()["urgency"] == "high"
    assert repeat.status_code == 200, repeat.text
    assert repeat.json()["urgency"] == "low"
    assert db.rows["s1"]["needs_human"] is True


def test_needs_human_still_raises_other_events(client: TestClient) -> None:
    response = client.post(
        "/status/report",
        headers=CLAUDE_KEY,
        json={"change_id": "c", "phase": "IMPLEMENT", "needs_human": True},
    )

    assert response.json()["urgency"] == "high"
