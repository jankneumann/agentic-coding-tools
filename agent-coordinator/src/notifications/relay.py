"""Reply parser and routing engine for inbound email replies.

Extracts tokens from subject lines, parses reply commands, validates
senders, and routes actions to the appropriate coordinator services.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import string
from typing import Any

logger = logging.getLogger(__name__)

# Token pattern: [#XXXXXXXX] where X is 8-12 alphanumeric chars
_TOKEN_RE = re.compile(r"\[#([A-Za-z0-9]{8,12})\]")

# Notifications about board messages carry these event types; a reply to one
# answers that message. Only these tokens can post to the board.
BOARD_REPLY_EVENT_TYPES = frozenset({"board.message", "board.held"})

_TOKEN_ALPHABET = string.ascii_letters + string.digits
_BOARD_ID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

# Quoted-text markers for stripping
_QUOTED_LINE_RE = re.compile(r"^>.*$", re.MULTILINE)
_ON_DATE_WROTE_RE = re.compile(r"^On .+ wrote:$", re.MULTILINE)
_SIGNATURE_RE = re.compile(r"^-- ?$", re.MULTILINE)

# Command mappings (lowercase -> (command_type, command_value))
_APPROVAL_YES = {"approved", "approve", "yes"}
_APPROVAL_NO = {"denied", "deny", "no"}


def extract_token(subject: str) -> str | None:
    """Extract a notification token from an email subject line.

    Looks for patterns like [#AbCdEfGh] in the subject.
    Returns the token string (without brackets/hash) or None.
    """
    match = _TOKEN_RE.search(subject)
    return match.group(1) if match else None


def new_board_token() -> str:
    """A single-use reply token that ``extract_token`` always recognises.

    ``status.generate_token`` is url-safe base64, whose ``-`` and ``_`` the
    subject pattern does not match; a board reply must never be lost to that.
    """
    return "".join(secrets.choice(_TOKEN_ALPHABET) for _ in range(10))


def parse_reply(body: str) -> tuple[str, str | None]:
    """Parse an email reply body into a command.

    Returns:
        (command_type, command_value) tuple where command_type is one of:
        'approval', 'gate_check', 'phase_skip', 'guidance'
    """
    cleaned = clean_reply_body(body)
    if not cleaned.strip():
        return ("guidance", None)  # Empty body — no actionable content

    lines = cleaned.strip().splitlines()
    first_line = lines[0].strip()

    # Extract first word and strip punctuation
    words = first_line.split()
    if not words:
        return ("guidance", cleaned)

    keyword = re.sub(r"[^\w]", "", words[0]).lower()

    if keyword in _APPROVAL_YES:
        return ("approval", "approved")
    elif keyword in _APPROVAL_NO:
        return ("approval", "denied")
    elif keyword == "resolved":
        return ("gate_check", None)
    elif keyword == "skip":
        return ("phase_skip", None)
    else:
        return ("guidance", cleaned.strip())


def validate_sender(sender: str, allowed_senders: str) -> bool:
    """Validate sender email against a comma-separated allowlist.

    Case-insensitive exact match. No domain wildcards.
    """
    sender_lower = sender.strip().lower()
    allowed = [s.strip().lower() for s in allowed_senders.split(",") if s.strip()]
    return sender_lower in allowed


def clean_reply_body(raw_body: str) -> str:
    """Strip quoted text, signatures, and other noise from a reply body.

    Removes:
    - Lines starting with '>' (quoted text)
    - 'On <date> <person> wrote:' lines
    - Signature blocks (starting with '-- ')
    """
    # Truncate at signature
    sig_match = _SIGNATURE_RE.search(raw_body)
    if sig_match:
        raw_body = raw_body[: sig_match.start()]

    # Truncate at "On ... wrote:" lines
    on_match = _ON_DATE_WROTE_RE.search(raw_body)
    if on_match:
        raw_body = raw_body[: on_match.start()]

    # Remove quoted lines
    cleaned = _QUOTED_LINE_RE.sub("", raw_body)

    # Collapse multiple blank lines
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)

    return cleaned.strip()


async def route_reply(
    command_type: str,
    command_value: str | None,
    token_data: dict[str, Any],
    db: Any,
) -> dict[str, Any]:
    """Route a parsed reply command to the appropriate coordinator service.

    Args:
        command_type: One of 'approval', 'gate_check', 'phase_skip', 'guidance'
        command_value: Value for the command (e.g., 'approved', 'denied', or guidance text)
        token_data: Token row from the database (contains entity_id, change_id, etc.)
        db: Database client instance

    Returns:
        Dict with 'status' and any relevant result data.
    """
    entity_id = token_data.get("entity_id", "")
    change_id = token_data.get("change_id")

    if command_type == "approval":
        from src.approval import ApprovalService

        approval_svc = ApprovalService(db=db)
        result = await approval_svc.decide_request(
            request_id=entity_id,
            decision=command_value or "approved",
            decided_by="email-relay",
            reason="Replied via email",
        )
        if result is None:
            return {"status": "not_found", "entity_id": entity_id}
        return {
            "status": "routed",
            "command_type": "approval",
            "decision": command_value,
            "entity_id": entity_id,
        }

    elif command_type in ("gate_check", "phase_skip"):
        # Emit a pg_notify on coordinator_status channel
        payload = json.dumps(
            {
                "event_type": command_type,
                "entity_id": entity_id,
                "change_id": change_id,
                "source": "email-relay",
            }
        )
        try:
            await db.rpc(
                "pg_notify_bridge",
                {"p_channel": "coordinator_status", "p_payload": payload},
            )
        except Exception:
            logger.warning(
                "pg_notify failed for %s on entity %s",
                command_type,
                entity_id,
                exc_info=True,
            )
            return {
                "status": "failed",
                "command_type": command_type,
                "entity_id": entity_id,
                "reason": "pg_notify_failed",
            }
        return {
            "status": "routed",
            "command_type": command_type,
            "entity_id": entity_id,
        }

    elif command_type == "guidance":
        if not command_value or not command_value.strip():
            return {"status": "skipped", "reason": "empty_guidance"}

        from src.memory import MemoryService

        memory_svc = MemoryService(db=db)
        mem_result = await memory_svc.remember(
            event_type="discovery",
            summary=f"Human feedback via email for {change_id or entity_id}",
            details={"guidance": command_value, "entity_id": entity_id},
            tags=["human-feedback", change_id] if change_id else ["human-feedback"],
            agent_id="email-relay",
        )
        return {
            "status": "routed",
            "command_type": "guidance",
            "memory_result": {
                "success": mem_result.success,
                "memory_id": mem_result.memory_id,
            },
        }

    else:
        logger.warning("Unknown command type: %s", command_type)
        return {"status": "unknown_command", "command_type": command_type}


async def route_board_reply(
    token_data: dict[str, Any],
    body: str,
    *,
    sender: str,
    allowed_senders: str,
    human: str | None,
    service: Any = None,
) -> dict[str, Any]:
    """Post an email reply as a message in the thread its token names.

    The caller has already spent the single-use token. Fails closed: no
    configured person, no allowlist, an unlisted sender, or a token that does
    not name a board message (an email never starts a thread) posts nothing.
    """
    if not human:
        return {"status": "refused", "reason": "inbound_off"}
    if not allowed_senders or not validate_sender(sender, allowed_senders):
        return {"status": "refused", "reason": "sender_not_allowed"}
    parent_id = str(token_data.get("entity_id", ""))
    if token_data.get("event_type") not in BOARD_REPLY_EVENT_TYPES or not _BOARD_ID_RE.match(
        parent_id
    ):
        return {"status": "refused", "reason": "not_a_board_reply"}
    text = clean_reply_body(body)
    if not text:
        return {"status": "skipped", "reason": "empty_reply"}

    from src.messaging import MessagingError, Sender, get_message_service

    token = str(token_data.get("token", ""))
    try:
        result = await (service or get_message_service()).post(
            # An allowed sender holding the single-use token is the proof (D7).
            Sender(kind="human", id=human, via_board_key=True),
            body=text,
            request_id=f"email-{hashlib.sha256(token.encode()).hexdigest()[:40]}",
            source="email",
            reply_to=parent_id,
        )
    except MessagingError as exc:
        logger.info("Board email reply refused (%s)", exc.error)
        return {"status": "refused", "reason": exc.error}
    return {
        "status": "routed",
        "command_type": "board_reply",
        "message_id": result.message.get("id"),
        "thread_id": result.message.get("thread_id"),
    }
