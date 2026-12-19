"""MCP tools send_message, check_inbox, ack_message (task 4.9/4.10)."""

from __future__ import annotations

from typing import Any

import pytest

from src import coordination_mcp as mcp_module
from src import messaging as messaging_module
from src.config import BoardConfig, reset_config
from src.messaging import MessageService, Sender
from tests.test_messaging import Events, MemoryDb

JAN = Sender(kind="human", id="jan", via_board_key=True)


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("COORDINATOR_MESSAGING_ENABLED", "true")
    monkeypatch.setenv("SESSION_ID", "s-alpha")
    reset_config()
    db = MemoryDb()
    db.add_session("s-alpha", "alpha")
    db.add_session("s-beta", "beta", agent_id="codex-local")
    service = MessageService(
        db, config=BoardConfig(messaging_enabled=True), humans=lambda: ["jan"], emitter=Events()
    )
    monkeypatch.setattr(messaging_module, "get_message_service", lambda: service)
    import src.db as db_module

    monkeypatch.setattr(db_module, "get_db", lambda: db)
    monkeypatch.setattr(mcp_module, "_transport", "db")
    yield service, db
    reset_config()


@pytest.mark.asyncio
async def test_send_message_posts_a_note_from_this_session(world) -> None:
    service, db = world
    result = await mcp_module.send_message("@beta take a look", request_id="req-00000001")
    assert result["success"] is True and result["duplicate"] is False
    assert result["message"]["sender_id"] == "s-alpha"
    assert [d["kind"] for d in result["message"]["deliveries"]] == ["note"]
    again = await mcp_module.send_message("@beta take a look", request_id="req-00000001")
    assert again["duplicate"] is True


@pytest.mark.asyncio
async def test_send_message_reports_unknown_recipient_with_suggestions(world) -> None:
    result = await mcp_module.send_message("@bata hi", request_id="req-00000002")
    assert result["success"] is False
    assert result["error"] == "unknown_recipient"
    assert "beta" in result["suggestions"]


@pytest.mark.asyncio
async def test_check_inbox_returns_then_marks_delivered(world) -> None:
    service, _ = world
    await service.post(JAN, body="@alpha stop", request_id="req-00000003", source="web")
    first = await mcp_module.check_inbox()
    assert first["success"] is True and first["remaining"] == 0
    assert [(d["kind"], d["body"]) for d in first["deliveries"]] == [("instruction", "@alpha stop")]
    assert (await mcp_module.check_inbox())["deliveries"] == []


@pytest.mark.asyncio
async def test_ack_message(world) -> None:
    service, _ = world
    posted = await service.post(JAN, body="@alpha go", request_id="req-00000004", source="web")
    await mcp_module.check_inbox()
    result = await mcp_module.ack_message(posted.message["id"])
    assert result["success"] is True and result["delivery"]["state"] == "acknowledged"
    missing = await mcp_module.ack_message("00000000-0000-0000-0000-000000000000")
    assert missing["success"] is False and missing["error"] == "unknown_delivery"


@pytest.mark.asyncio
async def test_a_process_without_a_live_session_cannot_send(
    world, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SESSION_ID", "s-ghost")
    reset_config()
    result = await mcp_module.send_message("hi", request_id="req-00000005")
    assert result == {"success": False, "error": "unknown_session"}


@pytest.mark.asyncio
async def test_every_tool_reports_disabled_when_the_flag_is_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("COORDINATOR_MESSAGING_ENABLED", raising=False)
    reset_config()
    off: dict[str, Any] = {"success": False, "error": "messaging_disabled"}
    assert await mcp_module.send_message("hi") == off
    assert await mcp_module.check_inbox() == off
    assert await mcp_module.ack_message("x") == off


@pytest.mark.asyncio
async def test_http_transport_calls_the_board_routes(
    world, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, str, dict[str, Any]]] = []

    async def fake(method: str, path: str, **kw: Any) -> dict[str, Any]:
        calls.append((method, path, kw))
        if path == "/messages/inbox":
            return {"deliveries": [{"message_id": "m1"}], "remaining": 0}
        return {"ok": True}

    monkeypatch.setattr(mcp_module, "_transport", "http")
    monkeypatch.setattr(mcp_module.http_proxy, "_request", fake)
    await mcp_module.send_message("@beta hi", request_id="req-00000006")
    await mcp_module.check_inbox(limit=3)
    await mcp_module.ack_message("m1")
    assert [(m, p) for m, p, _ in calls] == [
        ("POST", "/messages"),
        ("GET", "/messages/inbox"),
        ("POST", "/messages/delivered"),
        ("POST", "/messages/m1/ack"),
    ]
    assert calls[0][2]["json_body"]["session_id"] == "s-alpha"
    assert calls[2][2]["json_body"] == {"session_id": "s-alpha", "message_ids": ["m1"]}
