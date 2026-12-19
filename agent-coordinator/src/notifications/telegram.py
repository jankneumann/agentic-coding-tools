"""Telegram notification channel using the Telegram Bot API."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from typing import Any

import httpx

from src.event_bus import CoordinatorEvent

logger = logging.getLogger(__name__)

# Telegram callback_data has a 64-byte hard limit
_MAX_CALLBACK_DATA_BYTES = 64

# Long poll: Telegram holds the request open this long when nothing is waiting.
_POLL_TIMEOUT_SECONDS = 25
_POLL_BACKOFF_MIN_SECONDS = 1.0
_POLL_BACKOFF_MAX_SECONDS = 60.0

# A board notification carries its message id on the "Entity:" line; a reply to
# it answers that message.
_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


class TelegramPollError(Exception):
    """getUpdates failed. The text never contains the bot token or its URL."""


class TelegramChannel:
    """Outbound Telegram notification channel via Bot API.

    Implements the NotificationChannel protocol.
    """

    channel_id: str = "telegram"

    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.bot_token = bot_token
        self.chat_id = chat_id
        self._client = http_client
        # Inbound (board) state. Off until start_inbound() is given a person.
        self.human: str | None = None
        self.message_service: Any = None
        self._inbound_task: asyncio.Task[None] | None = None
        self._offset: int | None = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=30.0)
        return self._client

    def _api_url(self, method: str) -> str:
        return f"https://api.telegram.org/bot{self.bot_token}/{method}"

    async def send(self, event: CoordinatorEvent) -> bool:
        """Send an event notification as a Telegram message with Markdown formatting."""
        text = self._format_message(event)
        payload: dict[str, str | object] = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "MarkdownV2",
        }

        # For approval events, add inline keyboard with Approve/Deny buttons
        if event.event_type.startswith("approval."):
            token = event.context.get("token", event.entity_id)
            # Truncate token to fit within Telegram's 64-byte callback_data limit
            # Reserve ~30 bytes for the JSON envelope {"action":"approve","t":""}
            max_token_len = _MAX_CALLBACK_DATA_BYTES - 30
            if len(token) > max_token_len:
                token = token[:max_token_len]
            payload["reply_markup"] = json.dumps({
                "inline_keyboard": [
                    [
                        {
                            "text": "Approve",
                            "callback_data": json.dumps(
                                {"action": "approve", "t": token}
                            ),
                        },
                        {
                            "text": "Deny",
                            "callback_data": json.dumps(
                                {"action": "deny", "t": token}
                            ),
                        },
                    ]
                ]
            })

        try:
            response = await self.client.post(
                self._api_url("sendMessage"),
                json=payload,
            )
            response.raise_for_status()
            logger.info(
                "Telegram: sent %s notification for %s",
                event.event_type,
                event.entity_id,
            )
            return True
        except httpx.HTTPStatusError as exc:
            # Log status code only — URL contains the bot token
            logger.error(
                "Telegram: sendMessage failed with HTTP %d",
                exc.response.status_code,
            )
            return False
        except Exception as exc:
            logger.error("Telegram: failed to send message: %s", type(exc).__name__)
            return False

    async def test(self) -> bool:
        """Test connectivity by calling the getMe endpoint."""
        try:
            response = await self.client.get(self._api_url("getMe"))
            response.raise_for_status()
            return True
        except httpx.HTTPStatusError as exc:
            logger.warning(
                "Telegram: connection test failed with HTTP %d",
                exc.response.status_code,
            )
            return False
        except Exception as exc:
            logger.warning("Telegram: connection test failed: %s", type(exc).__name__)
            return False

    def supports_reply(self) -> bool:
        return True

    # --- Inbound: long poll of getUpdates for the board (D12) ---

    async def get_updates(self, offset: int | None, timeout: int) -> list[dict[str, Any]]:
        """One long-poll request. Raises TelegramPollError without the token."""
        payload: dict[str, Any] = {"timeout": timeout, "allowed_updates": ["message"]}
        if offset is not None:
            payload["offset"] = offset
        try:
            response = await self.client.post(
                self._api_url("getUpdates"), json=payload, timeout=timeout + 10
            )
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as exc:
            raise TelegramPollError(
                f"getUpdates failed with HTTP {exc.response.status_code}"
            ) from None
        except Exception as exc:
            raise TelegramPollError(f"getUpdates failed: {type(exc).__name__}") from None
        result = data.get("result") if isinstance(data, dict) and data.get("ok") else None
        if not isinstance(result, list):
            raise TelegramPollError("getUpdates returned an unexpected response")
        return result

    async def start_inbound(self, human: str) -> None:
        """Start the long poll for *human*. Does nothing without a person."""
        if not human or self._inbound_task is not None:
            return
        self.human = human
        self._inbound_task = asyncio.create_task(self._inbound_loop())
        logger.info("Telegram: inbound long poll started")

    async def stop_inbound(self) -> None:
        task, self._inbound_task = self._inbound_task, None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        logger.info("Telegram: inbound long poll stopped")

    async def _inbound_loop(self) -> None:
        backoff = _POLL_BACKOFF_MIN_SECONDS
        while True:
            try:
                updates = await self.get_updates(self._offset, _POLL_TIMEOUT_SECONDS)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Telegram: poll failed (%s); retrying in %.0fs",
                               exc if isinstance(exc, TelegramPollError) else type(exc).__name__,
                               backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, _POLL_BACKOFF_MAX_SECONDS)
                continue
            backoff = _POLL_BACKOFF_MIN_SECONDS
            for update in updates:
                try:
                    await self.handle_update(update)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.warning("Telegram: could not handle an update (%s)", type(exc).__name__)
                update_id = update.get("update_id") if isinstance(update, dict) else None
                if isinstance(update_id, int):
                    self._offset = max(self._offset or 0, update_id + 1)
            await asyncio.sleep(0)  # never starve the loop, even if a poll returns at once

    async def handle_update(self, update: dict[str, Any]) -> str:
        """Turn one update into a board message. Returns what happened.

        ``posted`` | ``dropped`` (other chat) | ``ignored`` | ``refused``.
        Logs the fact of a drop or refusal, never the message text.
        """
        message = update.get("message")
        if not isinstance(message, dict):
            return "ignored"
        chat = message.get("chat")
        chat_id = chat.get("id") if isinstance(chat, dict) else None
        if str(chat_id) != str(self.chat_id):
            logger.warning(
                "Telegram: dropped update %s from a chat other than the configured one",
                update.get("update_id"),
            )
            return "dropped"
        text = message.get("text")
        if not self.human or not isinstance(text, str) or not text.strip():
            return "ignored"

        from src.messaging import MessagingError, Sender, get_message_service, parse_mentions

        reply_to: str | None = None
        replied = message.get("reply_to_message")
        if isinstance(replied, dict) and isinstance(replied.get("text"), str):
            found = _UUID_RE.search(replied["text"])
            reply_to = found.group(0) if found else None
        if reply_to is None and not parse_mentions(text.lstrip()):
            logger.info("Telegram: update %s names no recipient; ignored", update.get("update_id"))
            return "ignored"

        service = self.message_service or get_message_service()
        try:
            await service.post(
                # The configured chat is the proof of who is speaking (D7).
                Sender(kind="human", id=self.human, via_board_key=True),
                body=text.strip(),
                request_id=f"telegram-{update.get('update_id')}",
                source="telegram",
                reply_to=reply_to,
            )
        except MessagingError as exc:
            logger.info("Telegram: update %s refused (%s)", update.get("update_id"), exc.error)
            return "refused"
        return "posted"

    @staticmethod
    def _escape_markdown(text: str) -> str:
        """Escape special characters for Telegram MarkdownV2."""
        return re.sub(r"([_*\[\]()~`>#+\-=|{}.!\\])", r"\\\1", text)

    @classmethod
    def _format_message(cls, event: CoordinatorEvent) -> str:
        """Format a CoordinatorEvent as a MarkdownV2 message for Telegram."""
        esc = cls._escape_markdown
        urgency_icon = {"high": "\u26a0\ufe0f", "medium": "\u2139\ufe0f", "low": "\u2705"}.get(
            event.urgency, ""
        )
        lines = [
            f"{urgency_icon} *{esc(event.event_type)}*",
            f"Agent: `{esc(event.agent_id)}`",
            f"Entity: `{esc(event.entity_id)}`",
        ]
        if event.change_id:
            lines.append(f"Change: `{esc(event.change_id)}`")
        lines.append(f"\n{esc(event.summary)}")
        return "\n".join(lines)


def get_telegram_channel() -> TelegramChannel:
    """Factory: create TelegramChannel from environment variables."""
    return TelegramChannel(
        bot_token=os.environ["TELEGRAM_BOT_TOKEN"],
        chat_id=os.environ["TELEGRAM_CHAT_ID"],
    )
