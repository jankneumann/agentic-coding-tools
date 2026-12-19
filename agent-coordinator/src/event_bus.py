"""Generalized event bus via PostgreSQL LISTEN/NOTIFY.

Extends the single-channel pattern from policy_sync.py into a multi-channel
event bus. Database triggers on approval_queue, work_queue, and agent_discovery
emit NOTIFY events that the bus dispatches to registered callbacks.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

logger = logging.getLogger(__name__)

# NOTIFY channels with their trigger sources
CHANNELS = (
    "coordinator_approval",
    "coordinator_task",
    "coordinator_agent",
    "coordinator_status",
    # New channel for audit_log NOTIFY (added by add-coordinator-kanban-viz).
    # The SSE /events/work handler subscribes to this alongside coordinator_task.
    "coordinator_audit",
    # Message board lifecycle (add-coordinator-message-board D11). Payloads carry
    # identifiers and states only, never a message body.
    "coordinator_message",
)

MESSAGE_CHANNEL = "coordinator_message"

# Max NOTIFY payload ~8KB; we leave 1KB margin
_MAX_PAYLOAD_BYTES = 7 * 1024


@dataclass
class CoordinatorEvent:
    """Canonical event flowing through the event bus and notifier."""

    event_type: str
    channel: str
    entity_id: str
    agent_id: str
    urgency: Literal["low", "medium", "high"]
    summary: str
    timestamp: str = ""
    change_id: str | None = None
    context: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.timestamp:
            self.timestamp = datetime.now(UTC).isoformat()
        # Enforce summary length
        if len(self.summary) > 200:
            self.summary = self.summary[:197] + "..."

    def to_json(self) -> str:
        """Serialize to JSON, truncating context if payload exceeds limit."""
        data = asdict(self)
        payload = json.dumps(data)
        if len(payload.encode()) <= _MAX_PAYLOAD_BYTES:
            return payload
        # Truncate context to fit
        data["context"] = {"_truncated": True, "summary": self.summary}
        payload = json.dumps(data)
        if len(payload.encode()) > _MAX_PAYLOAD_BYTES:
            data["context"] = {}
        return json.dumps(data)

    @classmethod
    def from_json(cls, raw: str) -> CoordinatorEvent:
        """Deserialize from a NOTIFY payload."""
        data = json.loads(raw)
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


# --- Urgency classification ---

_HIGH_EVENTS = frozenset({
    "approval.submitted",
    "status.escalated",
    "agent.stale",
    "bus.connection_failed",
})

_MEDIUM_EVENTS = frozenset({
    "task.completed",
    "task.failed",
    "approval.decided",
    "approval.reminder",
    "status.phase_transition",
    "agent.lock_expiring",
})


def classify_urgency(event_type: str) -> Literal["low", "medium", "high"]:
    """Classify event urgency based on type."""
    if event_type in _HIGH_EVENTS:
        return "high"
    if event_type in _MEDIUM_EVENTS:
        return "medium"
    return "low"


# --- Event Bus Service ---

EventCallback = Callable[[CoordinatorEvent], Awaitable[None]]


class EventBusService:
    """Multi-channel event bus built on PostgreSQL LISTEN/NOTIFY.

    Generalizes the PgListenNotifyPolicySyncService pattern from policy_sync.py
    to listen on multiple channels and dispatch CoordinatorEvent objects.
    """

    _MAX_BACKOFF_SECONDS = 60.0

    def __init__(
        self,
        dsn: str | None = None,
        channels: tuple[str, ...] = CHANNELS,
        max_retries: int = 5,
        backoff_seconds: float = 1.0,
    ) -> None:
        self._dsn = dsn or os.environ.get("POSTGRES_DSN", "")
        self._channels = channels
        self._max_retries = max_retries
        self._backoff_seconds = backoff_seconds
        self._callbacks: dict[str, list[EventCallback]] = {ch: [] for ch in channels}
        self._global_callbacks: list[EventCallback] = []
        self._connection: Any = None  # asyncpg.Connection
        self._listen_task: asyncio.Task[None] | None = None
        self._running = False
        self._failed = False
        self._pending_tasks: set[asyncio.Task[Any]] = set()
        self._lifecycle_lock = asyncio.Lock()

    @property
    def running(self) -> bool:
        return self._running

    @property
    def failed(self) -> bool:
        """True if all reconnection attempts were exhausted."""
        return self._failed

    def on_event(
        self, channel: str | None, callback: EventCallback
    ) -> None:
        """Register a callback. If channel is None, receives all events."""
        if channel is None:
            self._global_callbacks.append(callback)
        else:
            if channel not in self._callbacks:
                self._callbacks[channel] = []
            self._callbacks[channel].append(callback)

    def off_event(
        self, channel: str | None, callback: EventCallback
    ) -> bool:
        """Unregister a previously registered callback.

        IMPL_REVIEW R2-id=4: SSE generators and other short-lived consumers
        must call this from a finally block; otherwise the callback closure
        plus its captured queue stay attached to the bus forever, leaking
        memory per connection.

        Returns True if a callback was removed, False if it wasn't registered.
        Identity comparison — only the exact callback object registered via
        on_event will be removed.
        """
        if channel is None:
            try:
                self._global_callbacks.remove(callback)
                return True
            except ValueError:
                return False
        bucket = self._callbacks.get(channel)
        if not bucket:
            return False
        try:
            bucket.remove(callback)
            return True
        except ValueError:
            return False

    async def start(self) -> None:
        """Start listening on all configured channels."""
        if not self._dsn:
            raise ValueError(
                "Database DSN required: pass dsn= or set POSTGRES_DSN env var"
            )
        async with self._lifecycle_lock:
            if self._running:
                return
            self._running = True
            self._failed = False
            self._listen_task = asyncio.create_task(self._listen_loop())
            logger.info(
                "EventBus: started LISTEN on %d channels: %s",
                len(self._channels),
                ", ".join(self._channels),
            )

    async def stop(self) -> None:
        """Stop listening, drain pending callbacks, and close the connection."""
        async with self._lifecycle_lock:
            self._running = False
            if self._listen_task and not self._listen_task.done():
                self._listen_task.cancel()
                try:
                    await self._listen_task
                except asyncio.CancelledError:
                    pass
            # Drain in-flight callback tasks
            if self._pending_tasks:
                await asyncio.gather(*self._pending_tasks, return_exceptions=True)
                self._pending_tasks.clear()
            if self._connection and not self._connection.is_closed():
                await self._connection.close()
                self._connection = None
            logger.info("EventBus: stopped")

    async def restart(self) -> None:
        """Restart the event bus (e.g., after watchdog detects failure)."""
        await self.stop()
        await self.start()

    async def _listen_loop(self) -> None:
        """Main listen loop with reconnection and backoff."""
        retries = 0
        while self._running:
            try:
                await self._connect_and_listen()
                retries = 0
            except asyncio.CancelledError:
                break
            except Exception as exc:
                retries += 1
                if retries > self._max_retries:
                    logger.critical(
                        "EventBus: max retries (%d) exceeded, bus FAILED",
                        self._max_retries,
                    )
                    self._failed = True
                    self._running = False
                    break
                wait = min(
                    self._backoff_seconds * (2 ** (retries - 1)),
                    self._MAX_BACKOFF_SECONDS,
                )
                logger.warning(
                    "EventBus: connection lost (%s), retry %d/%d in %.1fs",
                    exc,
                    retries,
                    self._max_retries,
                    wait,
                )
                await asyncio.sleep(wait)

    async def _connect_and_listen(self) -> None:
        """Establish connection and listen on all channels."""
        import asyncpg

        self._connection = await asyncpg.connect(
            self._dsn,
            server_settings={
                "tcp_keepalives_idle": "30",
                "tcp_keepalives_interval": "10",
                "tcp_keepalives_count": "3",
            },
        )

        def _notification_handler(
            _conn: Any, _pid: int, channel: str, payload: str
        ) -> None:
            # asyncpg calls this synchronously from the event loop thread,
            # so create_task is safe here. Track the task to prevent GC.
            task = asyncio.create_task(self._dispatch(channel, payload))
            self._pending_tasks.add(task)
            task.add_done_callback(self._pending_tasks.discard)

        for ch in self._channels:
            await self._connection.add_listener(ch, _notification_handler)

        logger.info(
            "EventBus: connected and listening on %d channels",
            len(self._channels),
        )

        try:
            while self._running and not self._connection.is_closed():
                await asyncio.sleep(1.0)
        finally:
            try:
                if self._connection and not self._connection.is_closed():
                    for ch in self._channels:
                        await self._connection.remove_listener(ch, _notification_handler)
                    await self._connection.close()
            except Exception as exc:
                logger.warning("EventBus: cleanup error: %s", exc)
            finally:
                self._connection = None

    async def _dispatch(self, channel: str, payload: str) -> None:
        """Parse event and dispatch to registered callbacks."""
        try:
            if channel == MESSAGE_CHANNEL:
                event = _message_event_from_payload(payload)
            else:
                event = CoordinatorEvent.from_json(payload)
        except (json.JSONDecodeError, TypeError, KeyError) as exc:
            logger.error(
                "EventBus: invalid payload on '%s': %s: %s",
                channel,
                type(exc).__name__,
                exc,
            )
            return

        # Snapshot both callback lists to avoid mutation during iteration
        callbacks = list(self._global_callbacks)
        callbacks.extend(list(self._callbacks.get(channel, [])))

        for cb in callbacks:
            task = asyncio.create_task(self._safe_callback(cb, event))
            self._pending_tasks.add(task)
            task.add_done_callback(self._pending_tasks.discard)

    @staticmethod
    async def _safe_callback(callback: EventCallback, event: CoordinatorEvent) -> None:
        try:
            await callback(event)
        except Exception as exc:
            logger.error(
                "EventBus: callback error for '%s': %s", event.event_type, exc
            )


def _message_event_from_payload(raw: str) -> CoordinatorEvent:
    """Wrap a ``coordinator_message`` payload (its own schema) for callbacks."""
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise TypeError("coordinator_message payload must be an object")
    return CoordinatorEvent(
        event_type=data["event_type"],
        channel=MESSAGE_CHANNEL,
        entity_id=data["message_id"],
        agent_id=data["sender_id"],
        urgency="low",
        summary=data["event_type"],
        timestamp=data.get("occurred_at", ""),
        context=data,
    )


async def publish_message_event(payload: dict[str, Any]) -> bool:
    """NOTIFY ``coordinator_message``. Best effort: returns False on any failure."""
    bus = get_event_bus()
    if not (bus.running and not bus.failed and bus._dsn):  # noqa: SLF001
        return False
    try:
        import asyncpg

        conn = await asyncpg.connect(dsn=bus._dsn)  # noqa: SLF001
        try:
            await conn.execute(
                "SELECT pg_notify($1, $2)", MESSAGE_CHANNEL, json.dumps(payload)
            )
        finally:
            await conn.close()
    except Exception as exc:  # noqa: BLE001
        logger.debug("pg_notify failed for message event: %s", exc)
        return False
    return True


# --- Singleton ---

_event_bus: EventBusService | None = None


def get_event_bus() -> EventBusService:
    """Return the singleton EventBusService."""
    global _event_bus
    if _event_bus is None:
        _event_bus = EventBusService()
    return _event_bus


def reset_event_bus() -> None:
    """Reset the singleton (for tests)."""
    global _event_bus
    _event_bus = None
