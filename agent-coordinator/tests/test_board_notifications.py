"""Board notification wiring (add-coordinator-message-board, tasks 6.1/6.2).

Channels named in NOTIFICATION_CHANNELS are registered at startup, the notifier
listens to the message and status channels, and with nothing configured the
coordinator sends nothing and polls nothing. No network is touched.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any
from unittest.mock import AsyncMock

import pytest

from src.config import BoardConfig
from src.coordination_api import start_notification_runtime
from src.event_bus import CoordinatorEvent, _message_event_from_payload
from src.notifications.notifier import NotifierService
from src.notifications.telegram import TelegramChannel

MESSAGE_ID = str(uuid.uuid4())
THREAD_ID = str(uuid.uuid4())


class RecordingChannel:
    channel_id = "recording"

    def __init__(self) -> None:
        self.sent: list[CoordinatorEvent] = []

    async def send(self, event: CoordinatorEvent) -> bool:
        self.sent.append(event)
        return True

    async def test(self) -> bool:
        return True

    def supports_reply(self) -> bool:
        return False


class FakeBus:
    def __init__(self) -> None:
        self.callbacks: dict[str | None, list[Any]] = {}

    def on_event(self, channel: str | None, callback: Any) -> None:
        self.callbacks.setdefault(channel, []).append(callback)

    def off_event(self, channel: str | None, callback: Any) -> bool:
        if callback in self.callbacks.get(channel, []):
            self.callbacks[channel].remove(callback)
            return True
        return False


def _loader(rows: dict[str, dict[str, Any]] | None = None) -> AsyncMock:
    rows = rows if rows is not None else {
        MESSAGE_ID: {"id": MESSAGE_ID, "body": "pushed the branch, please review"}
    }

    async def load(message_id: str) -> dict[str, Any] | None:
        return rows.get(message_id)

    return AsyncMock(side_effect=load)


def _message_event(
    event_type: str,
    recipients: list[dict[str, str]],
    sender_id: str = "claude-2",
) -> CoordinatorEvent:
    payload = {
        "event_type": event_type,
        "message_id": MESSAGE_ID,
        "thread_id": THREAD_ID,
        "sender_kind": "agent",
        "sender_id": sender_id,
        "recipients": recipients,
        "occurred_at": "2026-01-01T00:00:00+00:00",
    }
    return _message_event_from_payload(json.dumps(payload))


def _human(state: str = "queued") -> dict[str, str]:
    return {"recipient_kind": "human", "recipient_id": "jan", "kind": "note", "state": state}


def _session(state: str = "queued") -> dict[str, str]:
    return {"recipient_kind": "session", "recipient_id": "s-1", "kind": "note", "state": state}


def _status_event(needs_human: bool, event_type: str = "status.report") -> CoordinatorEvent:
    return CoordinatorEvent(
        event_type=event_type,
        channel="coordinator_status",
        entity_id="change-x",
        agent_id="claude-2",
        urgency="high" if needs_human else "low",
        summary="[IMPLEMENT] waiting for a decision",
        change_id="change-x",
        context={"needs_human": needs_human, "session_id": "s-1"},
    )


def _notifier(loader: AsyncMock | None = None) -> tuple[NotifierService, RecordingChannel]:
    channel = RecordingChannel()
    notifier = NotifierService(channels={"recording": channel}, message_loader=loader or _loader())
    return notifier, channel


# ----------------------------------------------------------- startup registration


@pytest.fixture
def telegram_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:SECRET-TOKEN")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "4242")
    monkeypatch.delenv("BOARD_NOTIFICATION_HUMAN", raising=False)


class TestStartupRegistration:
    async def test_configured_channel_is_registered(self, telegram_env: None) -> None:
        notifier = NotifierService()
        try:
            await start_notification_runtime(notifier, AsyncMock(), "telegram")
            assert isinstance(notifier._channels["telegram"], TelegramChannel)
            assert notifier.enabled
        finally:
            await notifier.stop_digest_loop()

    async def test_channel_missing_its_settings_is_skipped_without_crash(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
        monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
        notifier = NotifierService()
        try:
            await start_notification_runtime(notifier, AsyncMock(), "telegram, nonsense")
            assert not notifier.enabled
        finally:
            await notifier.stop_digest_loop()
        assert "telegram" in caplog.text

    async def test_no_channel_registers_nothing_and_polls_nothing(
        self, monkeypatch: pytest.MonkeyPatch, telegram_env: None
    ) -> None:
        # Settings are present, but NOTIFICATION_CHANNELS is empty: the
        # coordinator must not start any task or touch the bus.
        monkeypatch.setenv("BOARD_NOTIFICATION_HUMAN", "jan")
        polled = AsyncMock()
        monkeypatch.setattr(TelegramChannel, "get_updates", polled)
        notifier = NotifierService()
        bus = FakeBus()
        await start_notification_runtime(
            notifier, AsyncMock(), "", event_bus=bus, board=BoardConfig(messaging_enabled=True)
        )
        assert not notifier.enabled
        assert bus.callbacks == {}
        assert notifier._digest_task is None
        await asyncio.sleep(0)
        polled.assert_not_called()

    async def test_nothing_is_sent_when_no_channel_is_configured(self) -> None:
        loader = _loader()
        notifier = NotifierService(message_loader=loader)
        await notifier.on_message_event(_message_event("message.posted", [_human()]))
        await notifier.on_status_event(_status_event(True))
        loader.assert_not_called()  # no channel: not even the store is read


class TestBoardSubscription:
    async def test_notifier_subscribes_to_message_and_status_channels(
        self, telegram_env: None
    ) -> None:
        notifier = NotifierService()
        bus = FakeBus()
        try:
            await start_notification_runtime(
                notifier,
                AsyncMock(),
                "telegram",
                event_bus=bus,
                board=BoardConfig(messaging_enabled=True),
            )
            assert bus.callbacks["coordinator_message"] == [notifier.on_message_event]
            assert bus.callbacks["coordinator_status"] == [notifier.on_status_event]
        finally:
            await notifier.stop_board()
            await notifier.stop_digest_loop()
        assert not bus.callbacks["coordinator_message"]
        assert not bus.callbacks["coordinator_status"]

    async def test_messaging_off_means_no_subscription(self, telegram_env: None) -> None:
        notifier = NotifierService()
        bus = FakeBus()
        try:
            await start_notification_runtime(
                notifier,
                AsyncMock(),
                "telegram",
                event_bus=bus,
                board=BoardConfig(messaging_enabled=False),
            )
            assert bus.callbacks == {}
            assert notifier.enabled
        finally:
            await notifier.stop_digest_loop()

    async def test_telegram_poll_starts_only_with_a_configured_human(
        self, monkeypatch: pytest.MonkeyPatch, telegram_env: None
    ) -> None:
        gate = asyncio.Event()
        calls: list[int] = []

        async def blocked(self: TelegramChannel, offset: int | None, timeout: int) -> list[Any]:
            calls.append(1)
            await gate.wait()
            return []

        monkeypatch.setattr(TelegramChannel, "get_updates", blocked)
        board = BoardConfig(messaging_enabled=True)

        off = NotifierService()
        try:
            await start_notification_runtime(
                off, AsyncMock(), "telegram", event_bus=FakeBus(), board=board
            )
            await asyncio.sleep(0.01)
            assert calls == []
        finally:
            await off.stop_board()
            await off.stop_digest_loop()

        on = NotifierService()
        try:
            await start_notification_runtime(
                on,
                AsyncMock(),
                "telegram",
                event_bus=FakeBus(),
                board=BoardConfig(messaging_enabled=True, notification_human="jan"),
            )
            await asyncio.sleep(0.01)
            assert calls == [1]
        finally:
            await on.stop_board()  # cancels the poll
            await on.stop_digest_loop()
        assert on._channels["telegram"]._inbound_task is None


# ------------------------------------------------------------- what is notified


class TestMessageNotifications:
    async def test_message_delivered_to_a_person_sends_one_notification(self) -> None:
        notifier, channel = _notifier()
        await notifier.on_message_event(_message_event("message.posted", [_human()]))
        assert len(channel.sent) == 1
        sent = channel.sent[0]
        assert "claude-2" in sent.summary
        assert "pushed the branch" in sent.summary  # body is read from the store
        assert sent.entity_id == MESSAGE_ID
        assert sent.urgency == "high"  # a person is waiting; never batched into a digest

    async def test_body_is_not_in_the_event_it_comes_from_the_store(self) -> None:
        loader = _loader()
        notifier, _ = _notifier(loader)
        event = _message_event("message.posted", [_human()])
        assert "pushed the branch" not in json.dumps(event.context)
        await notifier.on_message_event(event)
        loader.assert_awaited_once_with(MESSAGE_ID)

    async def test_delivery_to_a_session_only_sends_nothing(self) -> None:
        notifier, channel = _notifier()
        await notifier.on_message_event(_message_event("message.posted", [_session()]))
        assert channel.sent == []

    async def test_held_message_sends_one_notification(self) -> None:
        notifier, channel = _notifier()
        await notifier.on_message_event(
            _message_event("message.held", [_session("held")], sender_id="claude-2")
        )
        assert len(channel.sent) == 1
        assert channel.sent[0].event_type == "board.held"
        assert "held" in channel.sent[0].summary.lower()

    async def test_held_delivery_in_a_posted_event_does_not_notify_twice(self) -> None:
        # The service emits message.posted and then message.held for one held post.
        notifier, channel = _notifier()
        await notifier.on_message_event(_message_event("message.posted", [_session("held")]))
        await notifier.on_message_event(_message_event("message.held", [_session("held")]))
        assert len(channel.sent) == 1

    async def test_other_message_events_send_nothing(self) -> None:
        notifier, channel = _notifier()
        for kind in ("message.delivered", "message.acknowledged", "message.expired"):
            await notifier.on_message_event(_message_event(kind, [_human()]))
        assert channel.sent == []

    async def test_missing_body_still_notifies_and_does_not_raise(self) -> None:
        notifier, channel = _notifier(_loader({}))
        await notifier.on_message_event(_message_event("message.posted", [_human()]))
        assert len(channel.sent) == 1

    async def test_store_failure_does_not_raise(self) -> None:
        loader = AsyncMock(side_effect=RuntimeError("db down"))
        notifier, channel = _notifier(loader)
        await notifier.on_message_event(_message_event("message.posted", [_human()]))
        assert len(channel.sent) == 1


class TestNeedsHumanNotifications:
    async def test_session_that_starts_needing_a_person_sends_one(self) -> None:
        notifier, channel = _notifier()
        await notifier.on_status_event(_status_event(True))
        assert len(channel.sent) == 1
        assert channel.sent[0].event_type == "board.needs_human"
        assert channel.sent[0].agent_id == "claude-2"

    async def test_repeated_reports_while_still_needing_a_person_send_once(self) -> None:
        notifier, channel = _notifier()
        await notifier.on_status_event(_status_event(True))
        await notifier.on_status_event(_status_event(True, "status.heartbeat"))
        await notifier.on_status_event(_status_event(True))
        assert len(channel.sent) == 1

    async def test_flag_turning_true_again_sends_again(self) -> None:
        notifier, channel = _notifier()
        await notifier.on_status_event(_status_event(True))
        await notifier.on_status_event(_status_event(False))
        await notifier.on_status_event(_status_event(True))
        assert len(channel.sent) == 2

    async def test_session_not_needing_a_person_sends_nothing(self) -> None:
        notifier, channel = _notifier()
        await notifier.on_status_event(_status_event(False))
        assert channel.sent == []

    async def test_heartbeat_does_not_announce(self) -> None:
        notifier, channel = _notifier()
        await notifier.on_status_event(_status_event(True, "status.heartbeat"))
        assert channel.sent == []
