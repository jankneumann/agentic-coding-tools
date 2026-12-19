"""Telegram inbound long poll (add-coordinator-message-board, tasks 6.3/6.4).

Runs the real ``MessageService`` against the in-memory double from
``test_messaging``; Telegram itself is mocked, so no network is touched.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from src.config import BoardConfig
from src.messaging import MessageService, Sender
from src.notifications.telegram import TelegramChannel
from tests.test_messaging import Events, MemoryDb

CHAT = "4242"
TOKEN = "123456:SECRET-TOKEN"
NOTIFIED_ID = "7b0f1c3e-1111-4222-8333-944455556666"


def _world(humans: list[str] | None = None) -> tuple[TelegramChannel, MessageService, MemoryDb]:
    db = MemoryDb()
    db.add_session("s-claude2", "claude-2")
    service = MessageService(
        db,
        config=BoardConfig(messaging_enabled=True),
        humans=lambda: ["jan"] if humans is None else humans,
        emitter=Events(),
    )
    channel = TelegramChannel(bot_token=TOKEN, chat_id=CHAT, http_client=AsyncMock())
    channel.message_service = service
    channel.human = "jan"
    return channel, service, db


def _update(
    update_id: int,
    text: str | None,
    chat_id: int | str = CHAT,
    reply_text: str | None = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {"message_id": update_id + 100, "chat": {"id": int(chat_id)}}
    if text is not None:
        message["text"] = text
    if reply_text is not None:
        message["reply_to_message"] = {"message_id": 5, "text": reply_text}
    return {"update_id": update_id, "message": message}


def _deliveries(db: MemoryDb) -> list[dict[str, Any]]:
    return db.tables["agent_message_deliveries"]


class TestUpdateHandling:
    async def test_update_from_configured_chat_becomes_an_instruction(self) -> None:
        channel, _, db = _world()
        outcome = await channel.handle_update(_update(1, "@claude-2 stop and push what you have"))
        assert outcome == "posted"
        (msg,) = db.tables["agent_messages"]
        assert msg["sender_kind"] == "human"
        assert msg["sender_id"] == "jan"
        assert msg["source"] == "telegram"
        (delivery,) = _deliveries(db)
        assert delivery["recipient_id"] == "s-claude2"
        assert delivery["kind"] == "instruction"

    async def test_update_from_another_chat_is_dropped_and_logged(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        channel, _, db = _world()
        with caplog.at_level(logging.INFO):
            outcome = await channel.handle_update(
                _update(2, "@claude-2 delete everything", chat_id=999)
            )
        assert outcome == "dropped"
        assert db.tables["agent_messages"] == []
        assert "dropped" in caplog.text.lower()
        assert "delete everything" not in caplog.text  # the fact, not the text
        channel.client.post.assert_not_called()  # and no reply is sent

    async def test_reply_to_a_notification_answers_that_message(self) -> None:
        channel, service, db = _world()
        # Seed a message from the agent to the person, then reply to its notification.
        seeded = await service.post(
            Sender(kind="human", id="jan", via_board_key=True),
            body="@claude-2 start",
            request_id="req-seed-0001",
            source="web",
        )
        agent_msg = await service.post(
            Sender(kind="agent", id="s-claude2", handle="claude-2"),
            body="done, what next?",
            request_id="req-agent-0001",
            source="mcp",
            reply_to=seeded.message["id"],
        )
        notification = f"claude-2\nEntity: {agent_msg.message['id']}\nclaude-2: done, what next?"
        outcome = await channel.handle_update(_update(3, "run the tests", reply_text=notification))
        assert outcome == "posted"
        reply = db.tables["agent_messages"][-1]
        assert reply["reply_to"] == agent_msg.message["id"]
        assert reply["thread_id"] == agent_msg.message["thread_id"]
        assert reply["source"] == "telegram"

    async def test_plain_text_with_no_target_posts_nothing(self) -> None:
        channel, _, db = _world()
        assert await channel.handle_update(_update(4, "hello there")) == "ignored"
        assert db.tables["agent_messages"] == []

    async def test_reply_to_something_that_is_not_a_notification_posts_nothing(self) -> None:
        channel, _, db = _world()
        outcome = await channel.handle_update(_update(5, "ok", reply_text="no id in here"))
        assert outcome == "ignored"
        assert db.tables["agent_messages"] == []

    async def test_update_without_text_or_message_is_ignored(self) -> None:
        channel, _, db = _world()
        assert await channel.handle_update(_update(6, None)) == "ignored"
        assert await channel.handle_update({"update_id": 7, "callback_query": {}}) == "ignored"
        assert db.tables["agent_messages"] == []

    async def test_no_configured_human_means_inbound_is_off(self) -> None:
        channel, _, db = _world()
        channel.human = None
        assert await channel.handle_update(_update(8, "@claude-2 go")) == "ignored"
        assert db.tables["agent_messages"] == []

    async def test_redelivered_update_is_not_posted_twice(self) -> None:
        channel, _, db = _world()
        await channel.handle_update(_update(9, "@claude-2 go"))
        await channel.handle_update(_update(9, "@claude-2 go"))
        assert len(db.tables["agent_messages"]) == 1

    async def test_refused_post_is_logged_without_the_text(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        channel, _, db = _world()
        with caplog.at_level(logging.INFO):
            outcome = await channel.handle_update(_update(10, "@nobody-here secret words"))
        assert outcome == "refused"
        assert db.tables["agent_messages"] == []
        assert "secret words" not in caplog.text


class TestGetUpdates:
    async def test_polls_with_offset_and_returns_results(self) -> None:
        response = MagicMock()
        response.raise_for_status = MagicMock()
        response.json = MagicMock(return_value={"ok": True, "result": [_update(1, "x")]})
        client = AsyncMock(spec=httpx.AsyncClient)
        client.post = AsyncMock(return_value=response)
        channel = TelegramChannel(bot_token=TOKEN, chat_id=CHAT, http_client=client)

        updates = await channel.get_updates(11, timeout=25)

        assert [u["update_id"] for u in updates] == [1]
        url = client.post.call_args.args[0]
        assert url.endswith("/getUpdates")
        body = client.post.call_args.kwargs["json"]
        assert body["offset"] == 11
        assert body["timeout"] == 25
        assert body["allowed_updates"] == ["message"]

    async def test_failure_never_exposes_the_bot_token(self) -> None:
        request = httpx.Request("POST", f"https://api.telegram.org/bot{TOKEN}/getUpdates")
        response = httpx.Response(401, request=request)
        client = AsyncMock(spec=httpx.AsyncClient)
        client.post = AsyncMock(
            side_effect=httpx.HTTPStatusError("boom", request=request, response=response)
        )
        channel = TelegramChannel(bot_token=TOKEN, chat_id=CHAT, http_client=client)

        with pytest.raises(Exception) as caught:  # noqa: PT011
            await channel.get_updates(None, timeout=1)
        assert TOKEN not in str(caught.value)
        assert "SECRET" not in repr(caught.value)
        assert "401" in str(caught.value)


class TestPollLoop:
    async def test_loop_advances_offset_and_survives_a_bad_update(self) -> None:
        channel, _, db = _world()
        seen: list[int | None] = []
        batches: list[Any] = [
            [_update(1, "@claude-2 first"), {"update_id": 2, "message": "garbage"}],
            [_update(3, "@claude-2 third")],
        ]
        done = asyncio.Event()

        async def fake(offset: int | None, timeout: int) -> list[dict[str, Any]]:
            seen.append(offset)
            if batches:
                return batches.pop(0)
            done.set()
            await asyncio.sleep(3600)
            return []

        channel.get_updates = fake  # type: ignore[method-assign]
        await channel.start_inbound("jan")
        await asyncio.wait_for(done.wait(), 2)
        await channel.stop_inbound()

        assert seen == [None, 3, 4]
        assert len(db.tables["agent_messages"]) == 2  # bad update skipped, loop alive
        assert channel._inbound_task is None

    async def test_errors_back_off_instead_of_spinning(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import src.notifications.telegram as tg

        channel, _, _ = _world()
        sleeps: list[float] = []
        calls = 0
        real_sleep = asyncio.sleep

        async def fake_sleep(delay: float) -> None:
            sleeps.append(delay)
            await real_sleep(0)

        async def failing(offset: int | None, timeout: int) -> list[Any]:
            nonlocal calls
            calls += 1
            if calls >= 4:
                await real_sleep(3600)
            raise tg.TelegramPollError("getUpdates failed with HTTP 502")

        monkeypatch.setattr(tg.asyncio, "sleep", fake_sleep)
        channel.get_updates = failing  # type: ignore[method-assign]
        await channel.start_inbound("jan")
        for _ in range(20):
            await real_sleep(0)
        await channel.stop_inbound()

        assert calls >= 4
        positive = [s for s in sleeps if s > 0]
        assert positive[:3] == sorted(positive[:3]) and positive[0] < positive[2]

    async def test_stop_is_clean_and_idempotent(self) -> None:
        channel, _, _ = _world()

        async def blocked(offset: int | None, timeout: int) -> list[Any]:
            await asyncio.sleep(3600)
            return []

        channel.get_updates = blocked  # type: ignore[method-assign]
        await channel.start_inbound("jan")
        task = channel._inbound_task
        assert task is not None and not task.done()
        await channel.stop_inbound()
        assert task.cancelled() or task.done()
        await channel.stop_inbound()

    async def test_start_without_a_human_starts_nothing(self) -> None:
        channel, _, _ = _world()
        await channel.start_inbound("")
        assert channel._inbound_task is None
