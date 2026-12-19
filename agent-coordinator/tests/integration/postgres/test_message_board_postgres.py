"""Message board against real PostgreSQL (add-coordinator-message-board, task 4.13).

Runs the real ``MessageService`` through ``DirectPostgresClient`` on the schema
as migrated, so the unique request key, the CHECK constraints and the
compare-and-set transitions are the database's own.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
import pytest

from src.config import BoardConfig
from src.discovery import DiscoveryService
from src.messaging import MessageService, MessagingError, Sender

from .conftest import POSTGRES_DSN

pytestmark = pytest.mark.integration

JAN = Sender(kind="human", id="jan", via_board_key=True)


async def _sql(statement: str, *args: object) -> list[asyncpg.Record]:
    conn = await asyncpg.connect(dsn=POSTGRES_DSN, timeout=5.0)
    try:
        return await conn.fetch(statement, *args)
    finally:
        await conn.close()


@pytest.fixture(autouse=True)
async def clean_message_tables():
    """The shared cleanup knows only older tables."""
    await _sql("DELETE FROM agent_message_deliveries")
    await _sql("DELETE FROM agent_messages")
    yield
    await _sql("DELETE FROM agent_message_deliveries")
    await _sql("DELETE FROM agent_messages")


@pytest.fixture
async def world(postgres_db, monkeypatch):
    monkeypatch.setattr("src.discovery._reserved_handle_names", lambda: [])
    discovery = DiscoveryService(db=postgres_db)
    tag = uuid.uuid4().hex[:8]
    sessions: dict[str, Sender] = {}
    for name in ("one", "two"):
        sid = f"msg-{tag}-{name}"
        result = await discovery.register(
            agent_id=f"agent-{name}-{tag}", agent_type="claude_code", session_id=sid
        )
        assert result.success
        sessions[name] = Sender(kind="agent", id=sid, handle=result.handle)
    sent: list[dict[str, Any]] = []

    async def emit(payload: dict[str, Any]) -> None:
        sent.append(payload)

    service = MessageService(
        postgres_db,
        config=BoardConfig(messaging_enabled=True),
        humans=lambda: ["jan"],
        emitter=emit,
    )
    yield service, sessions, sent
    for sender in sessions.values():
        await _sql("DELETE FROM agent_sessions WHERE id = $1", sender.id)


async def test_post_stores_message_and_delivery(world) -> None:
    service, s, _ = world
    posted = await service.post(
        s["one"], body=f"@{s['two'].handle} hello", request_id="req-pg-0001", source="mcp"
    )
    assert posted.duplicate is False
    delivery = posted.message["deliveries"][0]
    assert (delivery["recipient_id"], delivery["kind"], delivery["state"]) == (
        s["two"].id,
        "note",
        "queued",
    )
    rows = await _sql("SELECT thread_id, seq FROM agent_messages")
    assert len(rows) == 1 and rows[0]["seq"] >= 1


async def test_same_request_id_posts_once_even_when_concurrent(world) -> None:
    service, s, _ = world

    async def post():
        return await service.post(
            s["one"], body=f"@{s['two'].handle} x", request_id="12345678", source="mcp"
        )

    results = await asyncio.gather(post(), post(), post())
    assert len({r.message["id"] for r in results}) == 1
    assert sorted(r.duplicate for r in results) == [False, True, True]
    assert len(await _sql("SELECT 1 FROM agent_messages")) == 1


async def test_person_with_board_key_sends_an_instruction(world) -> None:
    service, s, _ = world
    posted = await service.post(
        JAN, body=f"@{s['one'].handle} stop", request_id="req-pg-0002", source="web"
    )
    assert posted.message["deliveries"][0]["kind"] == "instruction"
    unkeyed = await service.post(
        Sender(kind="human", id="jan", via_board_key=False),
        body=f"@{s['one'].handle} stop",
        request_id="req-pg-0003",
        source="web",
    )
    assert unkeyed.message["deliveries"][0]["kind"] == "note"


async def test_inbox_delivered_ack_lifecycle(world) -> None:
    service, s, sent = world
    posted = await service.post(
        JAN, body=f"@{s['one'].handle} go", request_id="req-pg-0004", source="web"
    )
    mid = posted.message["id"]
    inbox = await service.inbox("session", s["one"].id)
    assert [d["message_id"] for d in inbox["deliveries"]] == [mid]
    assert await service.inbox_count(s["one"].id) == 1

    assert len(await service.mark_delivered("session", s["one"].id, [mid])) == 1
    assert await service.mark_delivered("session", s["one"].id, [mid]) == []  # compare-and-set
    assert await service.inbox_count(s["one"].id) == 0

    row = await service.acknowledge(mid, "session", s["one"].id)
    assert row is not None and row["state"] == "acknowledged"
    assert (await service.acknowledge(mid, "session", s["one"].id)) is not None
    with pytest.raises(MessagingError) as err:
        await service.acknowledge(mid, "session", s["two"].id)
    assert err.value.status == 404
    assert [e["event_type"] for e in sent] == [
        "message.posted",
        "message.delivered",
        "message.acknowledged",
    ]


async def test_reply_goes_to_the_original_sender_and_acknowledges(world) -> None:
    service, s, _ = world
    first = await service.post(
        s["one"], body=f"@{s['two'].handle} question", request_id="req-pg-0005", source="mcp"
    )
    mid = first.message["id"]
    reply = await service.post(
        s["two"], body="answer", request_id="req-pg-0006", source="mcp", reply_to=mid
    )
    assert reply.message["thread_id"] == first.message["thread_id"]
    assert reply.message["deliveries"][0]["recipient_id"] == s["one"].id
    state = await _sql(
        "SELECT state FROM agent_message_deliveries WHERE message_id = $1::uuid", uuid.UUID(mid)
    )
    assert state[0]["state"] == "acknowledged"


async def test_hop_limit_holds_and_release_queues(world) -> None:
    service, s, _ = world
    service.config.max_agent_hops = 1  # type: ignore[misc]
    first = await service.post(
        s["one"], body=f"@{s['two'].handle} a", request_id="req-pg-0007", source="mcp"
    )
    second = await service.post(
        s["two"], body="b", request_id="req-pg-0008", source="mcp", reply_to=first.message["id"]
    )
    held = second.message["deliveries"][0]
    assert held["state"] == "held" and held["hold_reason"] == "hop_limit"
    assert [m["id"] for m in await service.held()] == [second.message["id"]]
    released = await service.release(second.message["id"])
    assert released["deliveries"][0]["state"] == "queued"
    assert released["deliveries"][0]["hold_reason"] is None
    with pytest.raises(MessagingError) as err:
        await service.release(second.message["id"])
    assert err.value.status == 409


async def test_database_refuses_a_held_delivery_without_a_reason(world) -> None:
    service, s, _ = world
    posted = await service.post(
        s["one"], body=f"@{s['two'].handle} a", request_id="req-pg-0009", source="mcp"
    )
    with pytest.raises(asyncpg.CheckViolationError):
        await _sql(
            "UPDATE agent_message_deliveries SET state = 'held', hold_reason = NULL "
            "WHERE message_id = $1::uuid",
            uuid.UUID(posted.message["id"]),
        )


async def test_stale_deliveries_expire(world) -> None:
    service, s, sent = world
    posted = await service.post(
        s["one"], body=f"@{s['two'].handle} old", request_id="req-pg-0010", source="mcp"
    )
    old = datetime.now(UTC) - timedelta(hours=100)
    await _sql(
        "UPDATE agent_message_deliveries SET created_at = $1 WHERE message_id = $2::uuid",
        old,
        uuid.UUID(posted.message["id"]),
    )
    assert await service.expire_stale() == 1
    row = await _sql(
        "SELECT state, expired_at FROM agent_message_deliveries WHERE message_id = $1::uuid",
        uuid.UUID(posted.message["id"]),
    )
    assert row[0]["state"] == "undeliverable" and row[0]["expired_at"] is not None
    assert sent[-1]["event_type"] == "message.expired"


async def test_unknown_handle_is_refused_with_suggestions(world) -> None:
    service, s, _ = world
    with pytest.raises(MessagingError) as err:
        await service.post(JAN, body="@nobody-here hi", request_id="req-pg-0011", source="web")
    assert err.value.status == 422 and err.value.error == "unknown_recipient"
