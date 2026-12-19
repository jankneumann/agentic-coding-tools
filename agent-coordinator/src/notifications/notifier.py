"""NotifierService: dispatch events to registered notification channels."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from typing import Any

from src.event_bus import MESSAGE_CHANNEL, CoordinatorEvent

from .base import InboundChannel, NotificationChannel

logger = logging.getLogger(__name__)

# Retry configuration
_RETRY_BASE_SECONDS = 2.0
_RETRY_MAX_SECONDS = 60.0
_RETRY_MAX_ATTEMPTS = 3

# Default medium-urgency delay (seconds)
_MEDIUM_DELAY_SECONDS = float(os.environ.get("NOTIFICATION_MEDIUM_DELAY", "30"))

# Digest batching for low-urgency events
_DIGEST_INTERVAL_SECONDS = float(
    os.environ.get("NOTIFICATION_DIGEST_INTERVAL_SECONDS", "600")
)
_DIGEST_MAX_BATCH = 100

STATUS_CHANNEL = "coordinator_status"
_NEEDS_HUMAN_MAX_TRACKED = 1000
_EXCERPT_CHARS = 140

MessageLoader = Callable[[str], Awaitable[dict[str, Any] | None]]


async def _load_message_from_store(message_id: str) -> dict[str, Any] | None:
    from src.messaging import get_message_service

    return await get_message_service().delivery_context(message_id)


class NotifierService:
    """Dispatch CoordinatorEvents to all registered notification channels."""

    def __init__(
        self,
        channels: dict[str, NotificationChannel] | None = None,
        message_loader: MessageLoader | None = None,
    ) -> None:
        self._channels: dict[str, NotificationChannel] = dict(channels) if channels else {}
        self._message_loader: MessageLoader = message_loader or _load_message_from_store
        self._needs_human: dict[str, bool] = {}
        self._board_bus: Any = None
        self._digest_queue: list[CoordinatorEvent] = []
        self._digest_task: asyncio.Task[None] | None = None

    def register_channel(self, channel_id: str, channel: NotificationChannel) -> None:
        """Register a notification channel."""
        self._channels[channel_id] = channel

    @property
    def enabled(self) -> bool:
        """True if at least one channel is registered."""
        return len(self._channels) > 0

    async def start_board(self, bus: Any, human: str) -> None:
        """Listen for board messages and needs-a-person changes.

        Starts the inbound side of channels that have one, but only when
        ``human`` names the person their messages are posted as.
        """
        if self._board_bus is not None or not self._channels:
            return
        bus.on_event(MESSAGE_CHANNEL, self.on_message_event)
        bus.on_event(STATUS_CHANNEL, self.on_status_event)
        self._board_bus = bus
        if not human:
            return
        for channel_id, channel in self._channels.items():
            if isinstance(channel, InboundChannel):
                try:
                    await channel.start_inbound(human)
                except Exception:  # noqa: BLE001
                    logger.warning("Notifier: inbound for %s failed to start", channel_id)

    async def stop_board(self) -> None:
        """Undo ``start_board``; safe to call when it never ran."""
        bus, self._board_bus = self._board_bus, None
        if bus is not None:
            bus.off_event(MESSAGE_CHANNEL, self.on_message_event)
            bus.off_event(STATUS_CHANNEL, self.on_status_event)
        for channel_id, channel in self._channels.items():
            if isinstance(channel, InboundChannel):
                try:
                    await channel.stop_inbound()
                except Exception:  # noqa: BLE001
                    logger.warning("Notifier: inbound for %s failed to stop", channel_id)

    async def on_message_event(self, event: CoordinatorEvent) -> None:
        """Notify a person of a message for them, or of a held delivery.

        Events carry ids only, so the body is read from the store here.
        """
        if not self._channels:
            return
        recipients = event.context.get("recipients") or []
        if event.event_type == "message.held":
            kind = "board.held"
            targets = [r for r in recipients if r.get("state") == "held"]
        elif event.event_type == "message.posted":
            # A held delivery is announced by its own message.held event.
            kind = "board.message"
            targets = [r for r in recipients if r.get("recipient_kind") == "human"]
        else:
            return
        if not targets:
            return

        body = ""
        try:
            row = await self._message_loader(event.entity_id)
            body = str((row or {}).get("body") or "")
        except Exception:  # noqa: BLE001
            logger.warning("Notifier: could not load message %s", event.entity_id)
        names = ", ".join(str(r.get("recipient_id", "?")) for r in targets)
        excerpt = " ".join(body.split())[:_EXCERPT_CHARS]
        if kind == "board.held":
            summary = f"Held: {event.agent_id} -> {names}: {excerpt}"
        else:
            summary = f"{event.agent_id} -> {names}: {excerpt}"
        await self.send(
            CoordinatorEvent(
                event_type=kind,
                channel=MESSAGE_CHANNEL,
                entity_id=event.entity_id,
                agent_id=event.agent_id,
                urgency="high",
                summary=summary,
                context={"thread_id": event.context.get("thread_id")},
            )
        )

    async def on_status_event(self, event: CoordinatorEvent) -> None:
        """Notify once when a session starts needing a person."""
        if not self._channels:
            return
        key = str(event.context.get("session_id") or f"{event.agent_id}:{event.entity_id}")
        needs = bool(event.context.get("needs_human"))
        was = self._needs_human.pop(key, False)
        if not needs:
            return
        if event.event_type != "status.heartbeat" and not was:
            await self.send(
                CoordinatorEvent(
                    event_type="board.needs_human",
                    channel=STATUS_CHANNEL,
                    entity_id=event.entity_id,
                    agent_id=event.agent_id,
                    urgency="high",
                    summary=f"{event.agent_id} needs a person: {event.summary}",
                    change_id=event.change_id,
                )
            )
        self._needs_human[key] = True
        while len(self._needs_human) > _NEEDS_HUMAN_MAX_TRACKED:
            del self._needs_human[next(iter(self._needs_human))]

    async def start_digest_loop(self) -> None:
        """Start the background digest flush loop."""
        if self._digest_task is not None:
            return
        self._digest_task = asyncio.create_task(self._digest_loop())
        logger.info("Notifier: digest loop started (interval=%.0fs)", _DIGEST_INTERVAL_SECONDS)

    async def stop_digest_loop(self) -> None:
        """Stop the digest loop and flush remaining events."""
        if self._digest_task is not None:
            self._digest_task.cancel()
            try:
                await self._digest_task
            except asyncio.CancelledError:
                pass
            self._digest_task = None
        # Flush any remaining queued events
        if self._digest_queue:
            await self._flush_digest()

    async def _digest_loop(self) -> None:
        """Periodically flush the digest queue."""
        while True:
            try:
                await asyncio.sleep(_DIGEST_INTERVAL_SECONDS)
            except asyncio.CancelledError:
                break
            if self._digest_queue:
                await self._flush_digest()

    async def _flush_digest(self) -> None:
        """Send a batched digest of all queued low-urgency events."""
        from .templates import render_digest_email

        if not self._digest_queue:
            return

        events = list(self._digest_queue)
        self._digest_queue.clear()
        logger.info("Notifier: flushing digest with %d events", len(events))

        # Create a synthetic digest event that carries the rendered content
        subject, html_body = render_digest_email(events)
        digest_event = CoordinatorEvent(
            event_type="notification.digest",
            channel="coordinator_status",
            entity_id="digest",
            agent_id="notifier",
            urgency="low",
            summary=subject,
            context={"source": "notifier", "digest_html": html_body, "event_count": len(events)},
        )

        # Dispatch to all channels (bypass loop prevention since we set source)
        for channel_id, channel in self._channels.items():
            if _passes_filter(channel_id, digest_event):
                try:
                    await self._send_with_retry(channel, digest_event)
                except Exception:
                    logger.warning(
                        "Channel %s failed to send digest", channel_id, exc_info=True
                    )

    async def send(self, event: CoordinatorEvent) -> dict[str, bool]:
        """Dispatch event to all channels in parallel.

        Applies per-channel event filters, urgency-based delays, and retry
        with exponential backoff on failure. Low-urgency events are queued
        for digest batching instead of sent immediately.

        Returns:
            Mapping of channel_id -> success boolean.
        """
        if not self._channels:
            return {}

        # Prevent notification loops: skip events from notifier/watchdog
        source = event.context.get("source", "")
        if source in ("notifier", "watchdog"):
            return {}

        # Low-urgency events go to the digest queue
        if event.urgency == "low":
            self._digest_queue.append(event)
            # Enforce max batch size — drop oldest if exceeded
            while len(self._digest_queue) > _DIGEST_MAX_BATCH:
                self._digest_queue.pop(0)
            return {}

        # Build filtered channel list first (before any delay)
        filtered: dict[str, NotificationChannel] = {}
        for channel_id, channel in self._channels.items():
            if _passes_filter(channel_id, event):
                filtered[channel_id] = channel

        if not filtered:
            return {}

        # Apply urgency delay (high = immediate)
        if event.urgency == "medium":
            await asyncio.sleep(_MEDIUM_DELAY_SECONDS)

        tasks: dict[str, asyncio.Task[bool]] = {}
        for channel_id, channel in filtered.items():
            tasks[channel_id] = asyncio.create_task(
                self._send_with_retry(channel, event)
            )

        results: dict[str, bool] = {}
        if tasks:
            done = await asyncio.gather(*tasks.values(), return_exceptions=True)
            for cid, result in zip(tasks.keys(), done):
                if isinstance(result, BaseException):
                    logger.warning(
                        "Channel %s raised during send: %s", cid, result
                    )
                    results[cid] = False
                else:
                    results[cid] = result
        return results

    @staticmethod
    async def _send_with_retry(channel: NotificationChannel, event: CoordinatorEvent) -> bool:
        """Try sending with exponential backoff."""
        last_exc: BaseException | None = None
        for attempt in range(_RETRY_MAX_ATTEMPTS):
            try:
                result = await channel.send(event)
                if result:
                    return True
                # send returned False — treat as failure, retry
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Channel %s attempt %d failed: %s",
                    channel.channel_id,
                    attempt + 1,
                    exc,
                )
            if attempt < _RETRY_MAX_ATTEMPTS - 1:
                delay = min(
                    _RETRY_BASE_SECONDS * (2 ** attempt),
                    _RETRY_MAX_SECONDS,
                )
                await asyncio.sleep(delay)

        if last_exc:
            logger.warning(
                "Channel %s exhausted retries: %s",
                channel.channel_id,
                last_exc,
            )
        else:
            logger.warning(
                "Channel %s exhausted retries: send returned False on all %d attempts",
                channel.channel_id,
                _RETRY_MAX_ATTEMPTS,
            )
        return False


def _passes_filter(channel_id: str, event: CoordinatorEvent) -> bool:
    """Check NOTIFICATION_EVENT_FILTER_{CHANNEL_ID} env var."""
    env_key = f"NOTIFICATION_EVENT_FILTER_{channel_id.upper()}"
    filter_val = os.environ.get(env_key)
    if filter_val is None:
        return True
    allowed = {t.strip() for t in filter_val.split(",") if t.strip()}
    return event.event_type in allowed


# --- Singleton ---

_notifier: NotifierService | None = None


def get_notifier() -> NotifierService:
    """Return the singleton NotifierService."""
    global _notifier
    if _notifier is None:
        _notifier = NotifierService()
    return _notifier


def reset_notifier() -> None:
    """Reset the singleton (for tests)."""
    global _notifier
    _notifier = None


def register_configured_channels(notifier: NotifierService, channels: str) -> None:
    """Register each channel named in ``channels`` (comma-separated).

    An unknown name, or a channel missing its settings, is skipped with a
    warning that names the channel and never its settings' values.
    """
    from .gmail import get_gmail_channel
    from .telegram import get_telegram_channel
    from .webhook import get_webhook_channel

    factories: dict[str, Callable[[], NotificationChannel]] = {
        "telegram": get_telegram_channel,
        "gmail": get_gmail_channel,
        "webhook": get_webhook_channel,
    }
    for name in (part.strip().lower() for part in channels.split(",")):
        if not name:
            continue
        factory = factories.get(name)
        if factory is None:
            logger.warning("Notification channel %r is unknown; skipped", name)
            continue
        try:
            notifier.register_channel(name, factory())
        except KeyError as exc:
            logger.warning("Notification channel %s skipped: %s is not set", name, exc.args[0])
