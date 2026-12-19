"""HTTP routes for the message board (add-coordinator-message-board D5-D9, D13).

Installed once from ``create_coordination_api()`` like ``install_review_routes``.

Every route first checks COORDINATOR_MESSAGING_ENABLED, in a dependency, so a
disabled board answers 404 ``messaging_disabled`` before auth or body
validation. Then the coordinator key is required (401). An ``X-Board-Key`` that
matches no configured person is a 403, never silently treated as no key: the
caller meant to speak as a person and must not be demoted to an agent.

The board key proves who the sender is. A session handle names a recipient and
is never an authorization input; acting for a *session* needs a coordinator key
whose identity matches the identity that registered it.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .agents_config import resolve_board_key
from .config import get_config
from .db import get_db
from .messaging import (
    MessageService,
    MessagingError,
    Sender,
    get_message_service,
)

logger = logging.getLogger(__name__)

BOARD_KEY_HEADER = "x-board-key"

VerifyKey = Callable[..., Awaitable[dict[str, Any]]]
Authorize = Callable[..., Awaitable[None]]
ResolveIdentity = Callable[[dict[str, Any], str | None, str | None], tuple[str, str]]


class MessagingRefusal(Exception):  # noqa: N818
    """Raised by dependencies; rendered as ``{"error": ...}`` with *status*."""

    def __init__(self, status: int, error: str, detail: str | None = None) -> None:
        super().__init__(error)
        self.status = status
        self.error = error
        self.detail = detail


class PostMessageBody(BaseModel):
    body: str
    request_id: str
    to: list[str] | None = None
    reply_to: str | None = None
    session_id: str | None = None
    source: str | None = None


class DeliveredBody(BaseModel):
    session_id: str | None = None
    message_ids: list[str] = Field(min_length=1, max_length=50)


class AckBody(BaseModel):
    session_id: str | None = None


@dataclass
class Caller:
    principal: dict[str, Any]
    agent_id: str
    agent_type: str
    human: str | None  # person proven by a valid board key


def install_messaging_routes(
    app: FastAPI,
    verify_api_key: VerifyKey,
    authorize_operation: Authorize,
    resolve_identity: ResolveIdentity,
    service_factory: Callable[[], MessageService] | None = None,
) -> None:
    """Register the ``/messages`` routes, bound to the API's auth helpers."""

    def make_service() -> MessageService:
        return (service_factory or get_message_service)()

    @app.exception_handler(MessagingRefusal)
    async def _refusal(_: Request, exc: MessagingRefusal) -> JSONResponse:
        body: dict[str, Any] = {"error": exc.error}
        if exc.detail:
            body["detail"] = exc.detail
        return JSONResponse(status_code=exc.status, content=body)

    @app.exception_handler(MessagingError)
    async def _service_error(_: Request, exc: MessagingError) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content=exc.body())

    async def gate() -> None:
        if not get_config().board.messaging_enabled:
            raise MessagingRefusal(404, "messaging_disabled", "Messaging is turned off")

    async def caller(
        request: Request,
        _: None = Depends(gate),
        principal: dict[str, Any] = Depends(verify_api_key),
    ) -> Caller:
        human: str | None = None
        presented = request.headers.get(BOARD_KEY_HEADER)
        if presented is not None:
            human = resolve_board_key(presented)
            if human is None:
                raise MessagingRefusal(403, "invalid_board_key", "Board key not recognised")
        agent_id, agent_type = resolve_identity(principal, None, None)
        return Caller(principal, agent_id, agent_type, human)

    async def authorize(who: Caller, operation: str, resource: str) -> None:
        try:
            await authorize_operation(
                agent_id=who.agent_id,
                agent_type=who.agent_type,
                operation=operation,
                resource=resource,
                context={"human": who.human} if who.human else None,
            )
        except HTTPException as exc:
            raise MessagingRefusal(403, "forbidden", str(exc.detail)) from exc

    async def own_session(who: Caller, session_id: str) -> dict[str, Any]:
        """The live session *session_id*, if this key may act for it (D3 pattern)."""
        rows = await get_db().query(
            "agent_sessions",
            query_params=f"id=eq.{_encode(session_id)}&limit=1",
            select="id,agent_id,handle,ended_at",
        )
        if not rows or rows[0].get("ended_at") is not None:
            raise MessagingRefusal(404, "unknown_session", "No live session with that id")
        if rows[0]["agent_id"] != who.agent_id:
            raise MessagingRefusal(
                403, "forbidden", "API key is not permitted to act for this session"
            )
        return rows[0]

    async def audit(
        who: Caller, operation: str, parameters: dict[str, Any], session_id: str | None = None
    ) -> None:
        """Record a human intervention. Parameters never include a body."""
        try:
            from .audit import get_audit_service

            await get_audit_service().log_operation(
                agent_id=who.agent_id,
                agent_type=who.agent_type,
                operation=operation,
                parameters=parameters,
                result=None,
                success=True,
                session_id=session_id,
            )
        except Exception:  # noqa: BLE001
            logger.warning("audit of %s failed", operation, exc_info=True)

    # ------------------------------------------------------------------ routes

    @app.post("/messages")
    async def post_message(
        request: PostMessageBody, who: Caller = Depends(caller)
    ) -> dict[str, Any]:
        service = make_service()
        if who.human:
            await authorize(who, "send_message", who.human)
            sender = Sender(kind="human", id=who.human, via_board_key=True)
            source = request.source or "web"
            session_for_audit = None
        else:
            if not request.session_id:
                raise MessagingError(
                    422, "session_required", "session_id is required without a board key"
                )
            session = await own_session(who, request.session_id)
            await authorize(who, "send_message", str(session["id"]))
            sender = Sender(kind="agent", id=str(session["id"]), handle=session.get("handle"))
            source = request.source or "mcp"
            session_for_audit = str(session["id"])
        result = await service.post(
            sender,
            body=request.body,
            request_id=request.request_id,
            source=source,
            to=request.to,
            reply_to=request.reply_to,
        )
        if who.human and not result.duplicate:
            await audit(
                who,
                "message_posted_by_human",
                {
                    "intervention": "human",
                    "human": who.human,
                    "message_id": result.message["id"],
                    "source": source,
                    "recipients": [d["recipient_id"] for d in result.message["deliveries"]],
                },
                session_for_audit,
            )
        return {"message": result.message, "duplicate": result.duplicate}

    @app.get("/messages")
    async def list_messages(
        thread_id: str | None = None,
        session_id: str | None = None,
        after_seq: int = 0,
        limit: int = 50,
        who: Caller = Depends(caller),
    ) -> dict[str, Any]:
        service = make_service()
        await authorize(who, "read_messages", session_id or thread_id or "")
        if session_id:
            if not who.human:
                await own_session(who, session_id)
            else:
                rows = await get_db().query(
                    "agent_sessions", f"id=eq.{_encode(session_id)}&limit=1", select="id"
                )
                if not rows:
                    raise MessagingRefusal(404, "unknown_session", "No session with that id")
            messages = await service.for_recipient(
                "session", session_id, after_seq=after_seq, limit=limit
            )
            if thread_id:
                messages = [m for m in messages if m["thread_id"] == thread_id]
            return {"messages": messages}
        if thread_id:
            if not who.human:
                raise MessagingRefusal(403, "forbidden", "Reading a whole thread needs a board key")
            return {"messages": await service.thread(thread_id, after_seq=after_seq, limit=limit)}
        raise MessagingError(422, "thread_or_session_required", "give thread_id or session_id")

    @app.get("/messages/inbox")
    async def inbox(
        session_id: str | None = None, limit: int = 20, who: Caller = Depends(caller)
    ) -> dict[str, Any]:
        await authorize(who, "read_messages", session_id or who.human or "")
        service = make_service()
        if session_id:
            await own_session(who, session_id)
            return await service.inbox("session", session_id, limit=limit)
        if who.human:
            return await service.inbox("human", who.human, limit=limit)
        raise MessagingError(422, "session_required", "session_id is required without a board key")

    @app.post("/messages/delivered")
    async def delivered(request: DeliveredBody, who: Caller = Depends(caller)) -> dict[str, Any]:
        await authorize(who, "read_messages", request.session_id or who.human or "")
        service = make_service()
        if request.session_id:
            await own_session(who, request.session_id)
            kind, recipient = "session", request.session_id
        elif who.human:
            kind, recipient = "human", who.human
        else:
            raise MessagingError(
                422, "session_required", "session_id is required without a board key"
            )
        moved = await service.mark_delivered(kind, recipient, list(request.message_ids))
        for row in moved:
            if row["kind"] != "instruction":
                continue
            msg = await service.delivery_context(str(row["message_id"]))
            await audit(
                who,
                "human_instruction_delivered",
                {
                    "intervention": "human",
                    "human": msg["sender_id"] if msg else None,
                    "recipient_session": recipient,
                    "message_id": str(row["message_id"]),
                    "source": msg["source"] if msg else None,
                },
                recipient if kind == "session" else None,
            )
        return {"delivered": [str(r["message_id"]) for r in moved]}

    @app.get("/messages/held")
    async def held(who: Caller = Depends(caller)) -> dict[str, Any]:
        if not who.human:
            raise MessagingRefusal(403, "forbidden", "Held messages need a board key")
        await authorize(who, "read_messages", "held")
        return {"messages": await make_service().held()}

    @app.post("/messages/{message_id}/ack")
    async def ack(
        message_id: str, request: AckBody, who: Caller = Depends(caller)
    ) -> dict[str, Any]:
        await authorize(who, "read_messages", message_id)
        service = make_service()
        if request.session_id:
            await own_session(who, request.session_id)
            kind, recipient = "session", request.session_id
        elif who.human:
            kind, recipient = "human", who.human
        else:
            raise MessagingError(
                422, "session_required", "session_id is required without a board key"
            )
        row = await service.acknowledge(message_id, kind, recipient)
        if row is None:
            raise MessagingError(404, "unknown_delivery", "no delivery of that message to you")
        from .messaging import delivery_view

        return delivery_view(row)

    @app.post("/messages/{message_id}/release")
    async def release(message_id: str, who: Caller = Depends(caller)) -> dict[str, Any]:
        if not who.human:
            raise MessagingRefusal(403, "forbidden", "Releasing a message needs a board key")
        await authorize(who, "release_message", message_id)
        message = await make_service().release(message_id)
        await audit(
            who,
            "message_released_by_human",
            {"intervention": "human", "human": who.human, "message_id": message_id},
        )
        return message


def _encode(value: str) -> str:
    from urllib.parse import quote

    return quote(value, safe="")
