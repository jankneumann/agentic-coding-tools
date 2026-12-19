"""Direct messages between people and agent sessions (add-coordinator-message-board).

Design D5-D7, D10, D11. A message is one ``agent_messages`` row; every
recipient gets one ``agent_message_deliveries`` row whose ``kind`` is stamped
here, never taken from the request:

* ``instruction`` only when the sender is a person who proved it with a board
  key and the recipient is a session of that person's;
* ``note`` for everything else, including every message an agent sends and
  every delivery to a person.

A session handle names a recipient. It is never an authorization input.

The service works through the plain ``DatabaseClient`` methods so it runs on
both backends and in unit tests against an in-memory double. Idempotency rests
on the ``(sender_kind, sender_id, request_id)`` unique key; state changes are
compare-and-set updates, so two racing callers cannot both win a transition.
"""

from __future__ import annotations

import difflib
import logging
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

from .config import BoardConfig, get_config
from .db import DatabaseClient, get_db

logger = logging.getLogger(__name__)

BODY_MAX = 4000
THREAD_LIMIT_MAX = 200
INBOX_LIMIT_MAX = 50
_MENTION = re.compile(r"\s*@([a-z][a-z0-9-]{1,31})(?![a-z0-9-])[,:;]?")
_SOURCES = {"web", "cli", "mcp", "telegram", "email"}

EventEmitter = Callable[[dict[str, Any]], Awaitable[None]]
HumansProvider = Callable[[], list[str]]


class MessagingError(Exception):
    """A refusal carrying the HTTP status and body the route returns."""

    def __init__(self, status: int, error: str, detail: str | None = None, **extra: Any) -> None:
        super().__init__(detail or error)
        self.status = status
        self.error = error
        self.detail = detail
        self.extra = extra

    def body(self) -> dict[str, Any]:
        out: dict[str, Any] = {"error": self.error}
        if self.detail:
            out["detail"] = self.detail
        out.update(self.extra)
        return out


@dataclass(frozen=True)
class Sender:
    """Who is posting. ``via_board_key`` is true only for a verified person."""

    kind: str  # human | agent | system
    id: str
    handle: str | None = None
    via_board_key: bool = False


@dataclass
class Recipient:
    kind: str  # human | session
    id: str
    handle: str | None = None


@dataclass
class PostResult:
    message: dict[str, Any]
    duplicate: bool = False
    events: list[dict[str, Any]] = field(default_factory=list)


def _q(value: Any) -> str:
    """Percent-encode a filter value so it cannot add or alter a filter."""
    return quote(str(value), safe="")


def _uuid(value: Any, what: str) -> str:
    """The canonical text of a message or thread id, or a 422 refusal.

    Ids reach filter strings, so anything that is not a UUID stops here
    rather than at the database.
    """
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, AttributeError, TypeError):
        raise MessagingError(422, "invalid_id", f"{what} is not a valid id") from None


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def _default_humans() -> list[str]:
    from .agents_config import load_human_principals

    return [h.name for h in load_human_principals()]


def parse_mentions(body: str) -> list[str]:
    """Leading ``@name`` tokens of *body*; parsing stops at the first other token."""
    names: list[str] = []
    pos = 0
    while True:
        match = _MENTION.match(body, pos)
        if not match:
            break
        if match.group(1) not in names:
            names.append(match.group(1))
        pos = match.end()
    return names


def delivery_view(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "message_id": str(row["message_id"]),
        "recipient_kind": row["recipient_kind"],
        "recipient_id": row["recipient_id"],
        "recipient_handle": row.get("recipient_handle"),
        "kind": row["kind"],
        "state": row["state"],
        "hold_reason": row.get("hold_reason"),
        "delivered_at": _iso(row.get("delivered_at")),
        "acknowledged_at": _iso(row.get("acknowledged_at")),
    }


def message_view(row: dict[str, Any], deliveries: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "seq": row["seq"],
        "thread_id": str(row["thread_id"]),
        "reply_to": str(row["reply_to"]) if row.get("reply_to") else None,
        "sender_kind": row["sender_kind"],
        "sender_id": row["sender_id"],
        "sender_handle": row.get("sender_handle"),
        "body": row["body"],
        "source": row["source"],
        "created_at": _iso(row["created_at"]),
        "deliveries": [delivery_view(d) for d in deliveries],
    }


class MessageService:
    """Post, read, deliver, acknowledge, hold and expire messages."""

    def __init__(
        self,
        db: DatabaseClient | None = None,
        *,
        config: BoardConfig | None = None,
        humans: HumansProvider | None = None,
        emitter: EventEmitter | None = None,
    ) -> None:
        self._db = db
        self._config = config
        self._humans = humans or _default_humans
        self._emitter = emitter

    @property
    def db(self) -> DatabaseClient:
        if self._db is None:
            self._db = get_db()
        return self._db

    @property
    def config(self) -> BoardConfig:
        return self._config or get_config().board

    # ------------------------------------------------------------------ events

    async def _emit(
        self,
        event_type: str,
        message: dict[str, Any],
        deliveries: list[dict[str, Any]],
    ) -> None:
        """Publish identifiers and states only. Never the body."""
        payload = {
            "event_type": event_type,
            "message_id": str(message["id"]),
            "thread_id": str(message["thread_id"]),
            "sender_kind": message["sender_kind"],
            "sender_id": message["sender_id"],
            "recipients": [
                {
                    "recipient_kind": d["recipient_kind"],
                    "recipient_id": d["recipient_id"],
                    "kind": d["kind"],
                    "state": d["state"],
                }
                for d in deliveries
            ],
            "occurred_at": _now().isoformat(),
        }
        try:
            if self._emitter is not None:
                await self._emitter(payload)
            else:
                from .event_bus import publish_message_event

                await publish_message_event(payload)
        except Exception as exc:  # events are best effort
            logger.warning("message event %s not published: %s", event_type, exc)

    # --------------------------------------------------------------- recipients

    async def _live_handles(self) -> list[dict[str, Any]]:
        return await self.db.query(
            "agent_sessions", "ended_at=is.null", select="id,handle,agent_id"
        )

    async def _resolve(self, names: list[str]) -> list[Recipient]:
        humans = set(self._humans())
        resolved: list[Recipient] = []
        unknown: list[str] = []
        live: list[dict[str, Any]] | None = None
        for raw in names:
            name = raw.strip().lstrip("@")
            rows = (
                await self.db.query(
                    "agent_sessions",
                    f"handle=eq.{name}&ended_at=is.null&limit=1",
                    select="id,handle,agent_id",
                )
                if re.fullmatch(r"[a-z][a-z0-9-]{1,31}", name)
                else []
            )
            if rows:
                resolved.append(Recipient("session", str(rows[0]["id"]), rows[0]["handle"]))
            elif name in humans:
                resolved.append(Recipient("human", name))
            else:
                unknown.append(name)
        if unknown:
            live = await self._live_handles()
            handles = [r["handle"] for r in live if r.get("handle")]
            suggestions: list[str] = []
            for name in unknown:
                for near in difflib.get_close_matches(name, handles, n=3, cutoff=0.5):
                    if near not in suggestions:
                        suggestions.append(near)
            raise MessagingError(
                422,
                "unknown_recipient",
                f"no live session or person named {', '.join(unknown)}",
                unknown=unknown,
                suggestions=suggestions[:3],
            )
        return resolved

    # --------------------------------------------------------------------- post

    async def _find_duplicate(self, sender: Sender, request_id: str) -> dict[str, Any] | None:
        # request_id is matched here, not in the filter: the query layer turns a
        # digits-only value into a number, which no TEXT column accepts.
        rows = await self.db.query(
            "agent_messages",
            f"sender_kind=eq.{sender.kind}&sender_id=eq.{_q(sender.id)}&order=seq.desc&limit=500",
        )
        for row in rows:
            if row["request_id"] == request_id:
                return row
        return None

    async def _deliveries_for(self, message_id: str) -> list[dict[str, Any]]:
        return await self.db.query("agent_message_deliveries", f"message_id=eq.{message_id}")

    async def post(
        self,
        sender: Sender,
        *,
        body: str,
        request_id: str,
        source: str,
        to: list[str] | None = None,
        reply_to: str | None = None,
    ) -> PostResult:
        if not 1 <= len(body) <= BODY_MAX:
            raise MessagingError(422, "invalid_body", f"body must be 1-{BODY_MAX} characters")
        if not 8 <= len(request_id) <= 100:
            raise MessagingError(422, "invalid_request_id", "request_id must be 8-100 characters")
        if source not in _SOURCES:
            raise MessagingError(422, "invalid_source", f"source must be one of {sorted(_SOURCES)}")

        existing = await self._find_duplicate(sender, request_id)
        if existing is not None:
            return PostResult(
                message_view(existing, await self._deliveries_for(str(existing["id"]))),
                duplicate=True,
            )

        parent: dict[str, Any] | None = None
        if reply_to:
            reply_to = _uuid(reply_to, "reply_to")
            rows = await self.db.query("agent_messages", f"id=eq.{reply_to}&limit=1")
            if not rows:
                raise MessagingError(404, "unknown_message", "reply_to names no message")
            parent = rows[0]

        recipients = await self._pick_recipients(sender, body, to, parent)
        if not recipients:
            raise MessagingError(422, "no_recipient", "name a recipient or reply to a message")

        if sender.kind == "agent":
            await self._check_rate(sender)

        thread_id = str(parent["thread_id"]) if parent else str(uuid.uuid4())
        hops = (
            await self._hops(sender, thread_id) if parent else (1 if sender.kind == "agent" else 0)
        )
        over_limit = hops > self.config.max_agent_hops

        data: dict[str, Any] = {
            "thread_id": thread_id,
            "reply_to": str(parent["id"]) if parent else None,
            "sender_kind": sender.kind,
            "sender_id": sender.id,
            "sender_handle": sender.handle,
            "request_id": request_id,
            "body": body,
            "agent_hops": hops,
            "source": source,
        }
        try:
            row = await self.db.insert("agent_messages", data)
        except Exception:
            # A concurrent post with the same request_id won the unique key.
            existing = await self._find_duplicate(sender, request_id)
            if existing is None:
                raise
            return PostResult(
                message_view(existing, await self._deliveries_for(str(existing["id"]))),
                duplicate=True,
            )

        stored: list[dict[str, Any]] = []
        for rcpt in recipients:
            held = over_limit and rcpt.kind == "session"
            delivery = {
                "message_id": str(row["id"]),
                "recipient_kind": rcpt.kind,
                "recipient_id": rcpt.id,
                "recipient_handle": rcpt.handle,
                "kind": self._stamp_kind(sender, rcpt),
                "state": "held" if held else "queued",
                "hold_reason": "hop_limit" if held else None,
            }
            try:
                stored.append(await self.db.insert("agent_message_deliveries", delivery))
            except Exception as exc:
                logger.warning("delivery insert failed for %s: %s", rcpt.id, exc)

        view = message_view(row, stored)
        await self._emit("message.posted", row, stored)
        held_rows = [d for d in stored if d["state"] == "held"]
        if held_rows:
            await self._emit("message.held", row, held_rows)
        if parent is not None:
            await self._ack_reply(parent, sender)
        return PostResult(view)

    def _stamp_kind(self, sender: Sender, rcpt: Recipient) -> str:
        """``instruction`` only from a verified person to a session of theirs; D7.

        A session has no recorded owner, so ownership is only unambiguous while
        exactly one person is configured; with several, every message is a note.
        """
        if sender.kind == "human" and sender.via_board_key and rcpt.kind == "session":
            people = self._humans()
            if people == [sender.id]:
                return "instruction"
        return "note"

    async def _pick_recipients(
        self,
        sender: Sender,
        body: str,
        to: list[str] | None,
        parent: dict[str, Any] | None,
    ) -> list[Recipient]:
        names = [n.strip().lstrip("@") for n in to] if to else parse_mentions(body)
        names = [n for n in names if n]
        if names:
            found = await self._resolve(names)
        elif parent is not None:
            if parent["sender_kind"] == "human":
                found = [Recipient("human", parent["sender_id"])]
            elif parent["sender_kind"] == "agent":
                found = [Recipient("session", parent["sender_id"], parent.get("sender_handle"))]
            else:
                found = []
        else:
            found = []
        unique: dict[tuple[str, str], Recipient] = {}
        for r in found:
            is_self = (sender.kind == "agent" and r.kind == "session" and r.id == sender.id) or (
                sender.kind == "human" and r.kind == "human" and r.id == sender.id
            )
            if not is_self:
                unique.setdefault((r.kind, r.id), r)
        return list(unique.values())

    async def _check_rate(self, sender: Sender) -> None:
        cfg = self.config
        since = (_now() - timedelta(seconds=cfg.rate_limit_window_seconds)).isoformat()
        rows = await self.db.query(
            "agent_messages",
            f"sender_kind=eq.agent&sender_id=eq.{_q(sender.id)}&created_at=gte.{_q(since)}",
            select="id",
        )
        if len(rows) >= cfg.rate_limit_count:
            raise MessagingError(
                429,
                "rate_limited",
                f"more than {cfg.rate_limit_count} messages in "
                f"{cfg.rate_limit_window_seconds} seconds",
            )

    async def _hops(self, sender: Sender, thread_id: str) -> int:
        if sender.kind != "agent":
            return 0
        rows = await self.db.query(
            "agent_messages",
            f"thread_id=eq.{thread_id}&order=seq.desc&limit=1",
            select="agent_hops,sender_kind",
        )
        previous = int(rows[0]["agent_hops"]) if rows else 0
        return previous + 1

    async def _ack_reply(self, parent: dict[str, Any], sender: Sender) -> None:
        """Replying to a message acknowledges the replier's delivery of it."""
        if sender.kind == "agent":
            await self.acknowledge(str(parent["id"]), "session", sender.id, quiet_missing=True)
        elif sender.kind == "human":
            await self.acknowledge(str(parent["id"]), "human", sender.id, quiet_missing=True)

    # -------------------------------------------------------------------- reads

    async def thread(
        self, thread_id: str, *, after_seq: int = 0, limit: int = 50
    ) -> list[dict[str, Any]]:
        thread_id = _uuid(thread_id, "thread_id")
        rows = await self.db.query(
            "agent_messages", f"thread_id=eq.{thread_id}&order=seq", select="*"
        )
        if not rows:
            raise MessagingError(404, "unknown_thread", "no such thread")
        rows = [r for r in rows if r["seq"] > after_seq][: self._cap(limit, THREAD_LIMIT_MAX)]
        return [message_view(r, await self._deliveries_for(str(r["id"]))) for r in rows]

    async def for_recipient(
        self, kind: str, recipient_id: str, *, after_seq: int = 0, limit: int = 50
    ) -> list[dict[str, Any]]:
        """Messages addressed to, or sent by, one session or person."""
        deliveries = await self.db.query(
            "agent_message_deliveries",
            f"recipient_kind=eq.{kind}&recipient_id=eq.{_q(recipient_id)}",
        )
        ids = {str(d["message_id"]) for d in deliveries}
        sender_kind = "agent" if kind == "session" else "human"
        sent = await self.db.query(
            "agent_messages",
            f"sender_kind=eq.{sender_kind}&sender_id=eq.{_q(recipient_id)}",
            select="id",
        )
        ids |= {str(r["id"]) for r in sent}
        return await self._messages_by_ids(ids, after_seq, limit)

    async def _messages_by_ids(
        self, ids: set[str], after_seq: int, limit: int
    ) -> list[dict[str, Any]]:
        if not ids:
            return []
        rows = await self.db.query("agent_messages", f"id=in.({','.join(sorted(ids))})", select="*")
        rows = sorted((r for r in rows if r["seq"] > after_seq), key=lambda r: r["seq"])
        rows = rows[: self._cap(limit, THREAD_LIMIT_MAX)]
        return [message_view(r, await self._deliveries_for(str(r["id"]))) for r in rows]

    @staticmethod
    def _cap(limit: int, ceiling: int) -> int:
        return max(1, min(int(limit), ceiling))

    async def inbox(self, kind: str, recipient_id: str, *, limit: int = 20) -> dict[str, Any]:
        """Queued deliveries, oldest first. Marks nothing (D9)."""
        rows = await self.db.query(
            "agent_message_deliveries",
            f"recipient_kind=eq.{kind}&recipient_id=eq.{_q(recipient_id)}&state=eq.queued",
        )
        if not rows:
            return {"deliveries": [], "remaining": 0}
        by_id = {str(r["message_id"]): r for r in rows}
        messages = await self.db.query(
            "agent_messages", f"id=in.({','.join(sorted(by_id))})", select="*"
        )
        messages.sort(key=lambda m: m["seq"])
        cap = self._cap(limit, INBOX_LIMIT_MAX)
        items = []
        for m in messages[:cap]:
            d = by_id[str(m["id"])]
            items.append(
                {
                    "message_id": str(m["id"]),
                    "thread_id": str(m["thread_id"]),
                    "reply_to": str(m["reply_to"]) if m.get("reply_to") else None,
                    "sender_kind": m["sender_kind"],
                    "sender_id": m["sender_id"],
                    "sender_handle": m.get("sender_handle"),
                    "kind": d["kind"],
                    "body": m["body"],
                    "created_at": _iso(m["created_at"]),
                }
            )
        return {"deliveries": items, "remaining": max(0, len(messages) - len(items))}

    async def inbox_count(self, session_id: str) -> int:
        rows = await self.db.query(
            "agent_message_deliveries",
            f"recipient_kind=eq.session&recipient_id=eq.{_q(session_id)}&state=eq.queued",
            select="message_id",
        )
        return len(rows)

    # ---------------------------------------------------------------- transitions

    async def mark_delivered(
        self, kind: str, recipient_id: str, message_ids: list[str]
    ) -> list[dict[str, Any]]:
        """queued -> delivered. Returns the delivery rows that moved."""
        moved: list[dict[str, Any]] = []
        for mid in dict.fromkeys([_uuid(m, "message_ids") for m in message_ids]):
            rows = await self.db.update(
                "agent_message_deliveries",
                {
                    "message_id": mid,
                    "recipient_kind": kind,
                    "recipient_id": recipient_id,
                    "state": "queued",
                },
                {"state": "delivered", "delivered_at": _now().isoformat()},
            )
            moved.extend(rows)
        for row in moved:
            msg = await self._message(str(row["message_id"]))
            if msg is not None:
                await self._emit("message.delivered", msg, [row])
        return moved

    async def acknowledge(
        self, message_id: str, kind: str, recipient_id: str, *, quiet_missing: bool = False
    ) -> dict[str, Any] | None:
        """queued|delivered -> acknowledged."""
        message_id = _uuid(message_id, "message_id")
        row: dict[str, Any] | None = None
        for prior in ("delivered", "queued"):
            rows = await self.db.update(
                "agent_message_deliveries",
                {
                    "message_id": message_id,
                    "recipient_kind": kind,
                    "recipient_id": recipient_id,
                    "state": prior,
                },
                {"state": "acknowledged", "acknowledged_at": _now().isoformat()},
            )
            if rows:
                row = rows[0]
                break
        if row is None:
            existing = await self.db.query(
                "agent_message_deliveries",
                f"message_id=eq.{message_id}&recipient_kind=eq.{kind}"
                f"&recipient_id=eq.{_q(recipient_id)}&limit=1",
            )
            if existing and existing[0]["state"] == "acknowledged":
                return existing[0]  # repeating an ack is harmless
            if quiet_missing:
                return None
            if not existing:
                raise MessagingError(404, "unknown_delivery", "no such delivery for this recipient")
            raise MessagingError(409, "not_acknowledgeable", f"delivery is {existing[0]['state']}")
        msg = await self._message(message_id)
        if msg is not None:
            await self._emit("message.acknowledged", msg, [row])
        return row

    async def _message(self, message_id: str) -> dict[str, Any] | None:
        rows = await self.db.query("agent_messages", f"id=eq.{message_id}&limit=1")
        return rows[0] if rows else None

    async def delivery_context(self, message_id: str) -> dict[str, Any] | None:
        return await self._message(_uuid(message_id, "message_id"))

    # ------------------------------------------------------------- hold, release

    async def held(self) -> list[dict[str, Any]]:
        rows = await self.db.query("agent_message_deliveries", "state=eq.held", select="message_id")
        return await self._messages_by_ids(
            {str(r["message_id"]) for r in rows}, 0, THREAD_LIMIT_MAX
        )

    async def release(self, message_id: str) -> dict[str, Any]:
        """held -> queued for every held delivery of the message."""
        message_id = _uuid(message_id, "message_id")
        rows = await self.db.query(
            "agent_message_deliveries", f"message_id=eq.{message_id}&state=eq.held"
        )
        msg = await self._message(message_id)
        if msg is None:
            raise MessagingError(404, "unknown_message", "no such message")
        released: list[dict[str, Any]] = []
        for row in rows:
            moved = await self.db.update(
                "agent_message_deliveries",
                {
                    "message_id": message_id,
                    "recipient_kind": row["recipient_kind"],
                    "recipient_id": row["recipient_id"],
                    "state": "held",
                },
                {"state": "queued", "hold_reason": None},
            )
            released.extend(moved)
        if not released:
            raise MessagingError(409, "not_held", "message has no held delivery")
        await self._emit("message.released", msg, released)
        return message_view(msg, await self._deliveries_for(message_id))

    # -------------------------------------------------------------------- expiry

    async def expire_stale(self) -> int:
        """queued|held deliveries older than the TTL -> undeliverable."""
        cutoff = (_now() - timedelta(seconds=self.config.message_ttl_seconds)).isoformat()
        count = 0
        for state in ("queued", "held"):
            rows = await self.db.query(
                "agent_message_deliveries", f"state=eq.{state}&created_at=lt.{_q(cutoff)}"
            )
            for row in rows:
                moved = await self.db.update(
                    "agent_message_deliveries",
                    {
                        "message_id": str(row["message_id"]),
                        "recipient_kind": row["recipient_kind"],
                        "recipient_id": row["recipient_id"],
                        "state": state,
                    },
                    {"state": "undeliverable", "expired_at": _now().isoformat()},
                )
                for done in moved:
                    count += 1
                    msg = await self._message(str(done["message_id"]))
                    if msg is not None:
                        await self._emit("message.expired", msg, [done])
        return count


_service: MessageService | None = None


def get_message_service() -> MessageService:
    global _service
    if _service is None:
        _service = MessageService()
    return _service


def reset_message_service() -> None:
    global _service
    _service = None
