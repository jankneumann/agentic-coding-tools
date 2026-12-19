"""Tests for the Gmail relay: reply parsing, sender validation, and routing."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.notifications.relay import (
    clean_reply_body,
    extract_token,
    parse_reply,
    route_reply,
    validate_sender,
)

# --- extract_token ---


class TestExtractToken:
    def test_extract_token_from_subject(self) -> None:
        assert extract_token("Re: Approval needed [#AbCd1234]") == "AbCd1234"

    def test_extract_token_12_char(self) -> None:
        assert extract_token("Subject [#AbCdEfGh1234]") == "AbCdEfGh1234"

    def test_extract_token_start_of_subject(self) -> None:
        assert extract_token("[#Token123] Approval request") == "Token123"

    def test_extract_token_missing_returns_none(self) -> None:
        assert extract_token("Re: Just a normal subject") is None

    def test_extract_token_too_short(self) -> None:
        assert extract_token("[#Short]") is None

    def test_extract_token_too_long(self) -> None:
        assert extract_token("[#ThisTokenIsTooLong]") is None

    def test_extract_token_no_hash(self) -> None:
        assert extract_token("[AbCd1234]") is None


# --- parse_reply ---


class TestParseReply:
    def test_parse_reply_approved(self) -> None:
        assert parse_reply("approved") == ("approval", "approved")

    def test_parse_reply_approve(self) -> None:
        assert parse_reply("approve") == ("approval", "approved")

    def test_parse_reply_yes(self) -> None:
        assert parse_reply("Yes") == ("approval", "approved")

    def test_parse_reply_yes_uppercase(self) -> None:
        assert parse_reply("YES") == ("approval", "approved")

    def test_parse_reply_approved_uppercase(self) -> None:
        assert parse_reply("APPROVE") == ("approval", "approved")

    def test_parse_reply_denied(self) -> None:
        assert parse_reply("denied") == ("approval", "denied")

    def test_parse_reply_deny(self) -> None:
        assert parse_reply("deny") == ("approval", "denied")

    def test_parse_reply_no(self) -> None:
        assert parse_reply("no") == ("approval", "denied")

    def test_parse_reply_resolved(self) -> None:
        assert parse_reply("resolved") == ("gate_check", None)

    def test_parse_reply_skip(self) -> None:
        assert parse_reply("skip") == ("phase_skip", None)

    def test_parse_reply_freetext_guidance(self) -> None:
        cmd_type, cmd_value = parse_reply("Please focus on the API layer first")
        assert cmd_type == "guidance"
        assert cmd_value == "Please focus on the API layer first"

    def test_parse_reply_strips_punctuation(self) -> None:
        assert parse_reply("Approved!") == ("approval", "approved")

    def test_parse_reply_strips_punctuation_question(self) -> None:
        assert parse_reply("Approved?") == ("approval", "approved")

    def test_parse_reply_multiline_guidance_context(self) -> None:
        body = "approved\nBut please also check the edge cases"
        cmd_type, cmd_value = parse_reply(body)
        # First word is the command
        assert cmd_type == "approval"
        assert cmd_value == "approved"

    def test_parse_reply_empty_body(self) -> None:
        cmd_type, _ = parse_reply("")
        assert cmd_type == "guidance"


# --- validate_sender ---


class TestValidateSender:
    def test_validate_sender_case_insensitive(self) -> None:
        assert validate_sender("User@Example.COM", "user@example.com") is True

    def test_validate_sender_in_list(self) -> None:
        assert validate_sender("a@b.com", "x@y.com, a@b.com, c@d.com") is True

    def test_validate_sender_rejects_unlisted(self) -> None:
        assert validate_sender("evil@hacker.com", "user@example.com") is False

    def test_validate_sender_empty_allowlist(self) -> None:
        assert validate_sender("user@example.com", "") is False

    def test_validate_sender_whitespace_handling(self) -> None:
        assert validate_sender("a@b.com", "  a@b.com  ,  c@d.com  ") is True


# --- clean_reply_body ---


class TestCleanReplyBody:
    def test_clean_reply_body_strips_quoted_text(self) -> None:
        body = "Approved\n\n> On Monday, someone wrote:\n> Some quoted text"
        result = clean_reply_body(body)
        assert "Approved" in result
        assert "Some quoted text" not in result

    def test_clean_reply_body_strips_signature(self) -> None:
        body = "Approved\n\n-- \nJohn Doe\nCEO"
        result = clean_reply_body(body)
        assert "Approved" in result
        assert "John Doe" not in result

    def test_clean_reply_body_strips_on_wrote(self) -> None:
        body = "Looks good\n\nOn 2026-03-29 User wrote:\noriginal message"
        result = clean_reply_body(body)
        assert "Looks good" in result
        assert "original message" not in result

    def test_clean_reply_body_plain(self) -> None:
        body = "Just a simple reply"
        assert clean_reply_body(body) == "Just a simple reply"


# --- route_reply ---


class TestRouteReply:
    @pytest.fixture
    def mock_db(self) -> AsyncMock:
        db = AsyncMock()
        db.rpc = AsyncMock(return_value={})
        db.query = AsyncMock(return_value=[])
        db.insert = AsyncMock(return_value={})
        db.update = AsyncMock(return_value=[])
        return db

    @pytest.fixture
    def token_data(self) -> dict:
        return {
            "token": "AbCd1234",
            "entity_id": "req-123",
            "change_id": "change-456",
            "event_type": "approval.requested",
        }

    async def test_route_reply_approval(self, mock_db: AsyncMock, token_data: dict) -> None:
        # Mock the approval service decide_request
        mock_request = MagicMock()
        mock_request.status = "approved"

        with patch("src.approval.ApprovalService") as mock_approval_svc:
            instance = mock_approval_svc.return_value
            instance.decide_request = AsyncMock(return_value=mock_request)

            result = await route_reply("approval", "approved", token_data, mock_db)

        assert result["status"] == "routed"
        assert result["command_type"] == "approval"
        assert result["decision"] == "approved"

    async def test_route_reply_approval_denied(
        self, mock_db: AsyncMock, token_data: dict
    ) -> None:
        mock_request = MagicMock()
        mock_request.status = "denied"

        with patch("src.approval.ApprovalService") as mock_approval_svc:
            instance = mock_approval_svc.return_value
            instance.decide_request = AsyncMock(return_value=mock_request)

            result = await route_reply("approval", "denied", token_data, mock_db)

        assert result["status"] == "routed"
        assert result["decision"] == "denied"

    async def test_route_reply_approval_not_found(
        self, mock_db: AsyncMock, token_data: dict
    ) -> None:
        with patch("src.approval.ApprovalService") as mock_approval_svc:
            instance = mock_approval_svc.return_value
            instance.decide_request = AsyncMock(return_value=None)

            result = await route_reply("approval", "approved", token_data, mock_db)

        assert result["status"] == "not_found"

    async def test_route_reply_gate_check(self, mock_db: AsyncMock, token_data: dict) -> None:
        result = await route_reply("gate_check", None, token_data, mock_db)

        assert result["status"] == "routed"
        assert result["command_type"] == "gate_check"
        mock_db.rpc.assert_called_once()

    async def test_route_reply_phase_skip(self, mock_db: AsyncMock, token_data: dict) -> None:
        result = await route_reply("phase_skip", None, token_data, mock_db)

        assert result["status"] == "routed"
        assert result["command_type"] == "phase_skip"

    async def test_route_reply_guidance(self, mock_db: AsyncMock, token_data: dict) -> None:
        mock_mem_result = MagicMock()
        mock_mem_result.success = True
        mock_mem_result.memory_id = "mem-789"

        with patch("src.memory.MemoryService") as mock_mem_svc:
            instance = mock_mem_svc.return_value
            instance.remember = AsyncMock(return_value=mock_mem_result)

            result = await route_reply(
                "guidance", "Focus on API layer", token_data, mock_db
            )

        assert result["status"] == "routed"
        assert result["command_type"] == "guidance"
        assert result["memory_result"]["success"] is True

    async def test_route_reply_unknown_command(
        self, mock_db: AsyncMock, token_data: dict
    ) -> None:
        result = await route_reply("unknown_type", None, token_data, mock_db)
        assert result["status"] == "unknown_command"


# --- Board replies (add-coordinator-message-board, tasks 6.3/6.4) ---

BOARD_MESSAGE_ID = "7b0f1c3e-1111-4222-8333-944455556666"
BOARD_THREAD_ID = "9a0f1c3e-1111-4222-8333-944455556666"


def _board_token_data(
    event_type: str = "board.message", entity_id: str = BOARD_MESSAGE_ID
) -> dict:
    return {"token": "BoardTok1", "event_type": event_type, "entity_id": entity_id}


def _posted_service() -> MagicMock:
    service = MagicMock()
    result = MagicMock()
    result.message = {"id": "new-id", "thread_id": BOARD_THREAD_ID}
    service.post = AsyncMock(return_value=result)
    return service


class TestBoardReply:
    async def test_valid_reply_posts_in_that_thread_from_the_configured_person(self) -> None:
        from src.notifications.relay import route_board_reply

        service = _posted_service()
        result = await route_board_reply(
            _board_token_data(),
            "Please also run the linters\n\n> quoted\n",
            sender="Jan@Example.com",
            allowed_senders="jan@example.com",
            human="jan",
            service=service,
        )
        assert result["status"] == "routed"
        kwargs = service.post.call_args.kwargs
        sender = service.post.call_args.args[0]
        assert sender.kind == "human" and sender.id == "jan"
        assert kwargs["reply_to"] == BOARD_MESSAGE_ID
        assert kwargs["source"] == "email"
        assert kwargs["body"] == "Please also run the linters"
        assert 8 <= len(kwargs["request_id"]) <= 100
        assert "BoardTok1" not in kwargs["request_id"]  # the token is not stored

    async def test_sender_not_on_the_allowlist_posts_nothing(self) -> None:
        from src.notifications.relay import route_board_reply

        service = _posted_service()
        result = await route_board_reply(
            _board_token_data(), "hi", sender="evil@x.com",
            allowed_senders="jan@example.com", human="jan", service=service,
        )
        assert result["status"] == "refused"
        service.post.assert_not_called()

    async def test_empty_allowlist_refuses_board_replies(self) -> None:
        from src.notifications.relay import route_board_reply

        service = _posted_service()
        result = await route_board_reply(
            _board_token_data(), "hi", sender="jan@example.com",
            allowed_senders="", human="jan", service=service,
        )
        assert result["status"] == "refused"
        service.post.assert_not_called()

    async def test_no_configured_human_refuses(self) -> None:
        from src.notifications.relay import route_board_reply

        service = _posted_service()
        result = await route_board_reply(
            _board_token_data(), "hi", sender="jan@example.com",
            allowed_senders="jan@example.com", human="", service=service,
        )
        assert result["status"] == "refused"
        service.post.assert_not_called()

    async def test_token_without_a_thread_cannot_start_one(self) -> None:
        from src.notifications.relay import route_board_reply

        service = _posted_service()
        result = await route_board_reply(
            _board_token_data("board.needs_human", "change-x"), "hi",
            sender="jan@example.com", allowed_senders="jan@example.com",
            human="jan", service=service,
        )
        assert result["status"] == "refused"
        service.post.assert_not_called()

    async def test_empty_reply_posts_nothing(self) -> None:
        from src.notifications.relay import route_board_reply

        service = _posted_service()
        result = await route_board_reply(
            _board_token_data(), "> only quoted", sender="jan@example.com",
            allowed_senders="jan@example.com", human="jan", service=service,
        )
        assert result["status"] == "skipped"
        service.post.assert_not_called()

    def test_board_token_is_always_parsable_from_a_subject(self) -> None:
        from src.notifications.relay import new_board_token

        for _ in range(200):
            token = new_board_token()
            assert extract_token(f"Re: [coordinator] x [#{token}]") == token

    async def test_non_board_guidance_is_unchanged(self) -> None:
        # A reply to an ordinary notification still becomes remembered guidance.
        mem = MagicMock()
        mem.success = True
        mem.memory_id = "m-1"
        with patch("src.memory.MemoryService") as svc:
            svc.return_value.remember = AsyncMock(return_value=mem)
            result = await route_reply(
                "guidance", "Focus on API", {"entity_id": "e", "change_id": "c"}, AsyncMock()
            )
        assert result["command_type"] == "guidance"
        assert result["status"] == "routed"


def _raw_email(sender: str, subject: str, body: str) -> bytes:
    return (
        f"From: Jan <{sender}>\r\nTo: coordinator@example.com\r\nSubject: {subject}\r\n"
        f"Content-Type: text/plain\r\n\r\n{body}\r\n"
    ).encode()


def _imap(raw: bytes) -> AsyncMock:
    client = AsyncMock()
    client.fetch = AsyncMock(return_value=("OK", [b"hdr", raw]))
    return client


def _gmail_channel() -> object:
    from src.notifications.gmail import GmailChannel

    channel = GmailChannel("smtp.x", 587, "u", "pw", "bot@example.com", "jan@example.com")
    channel._board_human = "jan"
    return channel


class TestEmailInbound:
    async def test_reply_with_an_unused_token_posts_once_and_reuse_is_refused(self) -> None:
        channel = _gmail_channel()
        service = _posted_service()
        raw = _raw_email("jan@example.com", "Re: [coordinator] x [#BoardTok1]", "run the tests")
        validate = AsyncMock(side_effect=[_board_token_data(), None])
        with (
            patch("src.notifications.gmail.get_db", return_value=MagicMock()),
            patch("src.notifications.gmail.validate_token", validate),
            patch("src.notifications.gmail.lookup_token_failure", AsyncMock(return_value="used")),
            patch("src.messaging.get_message_service", return_value=service),
            patch.object(channel, "_send_reply_email", AsyncMock()) as reply_mail,
        ):
            await channel._process_imap_message(_imap(raw), b"1", "jan@example.com")
            await channel._process_imap_message(_imap(raw), b"2", "jan@example.com")
        assert service.post.await_count == 1
        assert service.post.call_args.kwargs["reply_to"] == BOARD_MESSAGE_ID
        assert "already used" in reply_mail.call_args.args[2].lower()

    async def test_email_without_a_token_starts_nothing(self) -> None:
        channel = _gmail_channel()
        service = _posted_service()
        raw = _raw_email("jan@example.com", "@claude-2 stop now", "@claude-2 stop now")
        with (
            patch("src.notifications.gmail.get_db", return_value=MagicMock()),
            patch("src.messaging.get_message_service", return_value=service),
        ):
            await channel._process_imap_message(_imap(raw), b"1", "jan@example.com")
        service.post.assert_not_called()

    async def test_unlisted_sender_with_a_token_posts_nothing(self) -> None:
        channel = _gmail_channel()
        service = _posted_service()
        raw = _raw_email("evil@x.com", "Re: x [#BoardTok1]", "do it")
        validate = AsyncMock(return_value=_board_token_data())
        with (
            patch("src.notifications.gmail.get_db", return_value=MagicMock()),
            patch("src.notifications.gmail.validate_token", validate),
            patch("src.messaging.get_message_service", return_value=service),
        ):
            await channel._process_imap_message(_imap(raw), b"1", "jan@example.com")
        service.post.assert_not_called()
        validate.assert_not_called()  # the token is not even spent

    async def test_board_notification_subject_carries_a_parsable_token(self) -> None:
        from src.event_bus import CoordinatorEvent

        channel = _gmail_channel()
        event = CoordinatorEvent(
            event_type="board.message",
            channel="coordinator_message",
            entity_id=BOARD_MESSAGE_ID,
            agent_id="claude-2",
            urgency="high",
            summary="claude-2: done",
        )
        with (
            patch("src.notifications.gmail.store_token", new_callable=AsyncMock) as store,
            patch("src.notifications.gmail.get_db", return_value=MagicMock()),
            patch("src.notifications.gmail.aiosmtplib.send", new_callable=AsyncMock) as send,
        ):
            assert await channel.send(event) is True
        token = extract_token(send.call_args[0][0]["Subject"])
        assert token is not None
        assert store.call_args.kwargs["token"] == token
        assert store.call_args.kwargs["event_type"] == "board.message"
        assert store.call_args.kwargs["entity_id"] == BOARD_MESSAGE_ID
