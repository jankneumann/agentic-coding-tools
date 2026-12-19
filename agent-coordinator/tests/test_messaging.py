"""Message board service (add-coordinator-message-board, tasks 4.1-4.4).

Runs the real ``MessageService`` against an in-memory database double that
honours the filter syntax the service uses, including the unique request key.
"""

from __future__ import annotations

import itertools
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import unquote

import pytest

from src.config import BoardConfig
from src.messaging import MessageService, MessagingError, Sender, parse_mentions


class UniqueViolation(Exception):  # noqa: N818
    pass


def _parse_dt(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    return value


class MemoryDb:
    """Tables as lists of dicts; PostgREST-ish filters; unique request key."""

    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {
            "agent_sessions": [],
            "agent_messages": [],
            "agent_message_deliveries": [],
        }
        self._seq = itertools.count(1)

    def add_session(self, sid: str, handle: str, agent_id: str = "claude-local", **kw: Any) -> None:
        self.tables["agent_sessions"].append(
            {"id": sid, "handle": handle, "agent_id": agent_id, "ended_at": None, **kw}
        )

    @staticmethod
    def _match(row: dict[str, Any], part: str) -> bool:
        for op in ("eq", "is", "in", "gte", "lt"):
            marker = f"={op}."
            if marker in part:
                col, val = part.split(marker, 1)
                val = unquote(val)
                cur = row.get(col)
                if op == "eq":
                    return str(cur) == val
                if op == "is":
                    return cur is None if val == "null" else cur is not None
                if op == "in":
                    return str(cur) in val.strip("()").split(",")
                if op == "gte":
                    return _parse_dt(cur) >= _parse_dt(val)
                return _parse_dt(cur) < _parse_dt(val)
        raise ValueError(f"unsupported query filter: {part!r}")

    async def query(self, table: str, query_params: str | None = None, select: str = "*"):
        rows = list(self.tables[table])
        order = None
        limit = None
        for part in (query_params or "").split("&"):
            if not part:
                continue
            if part.startswith("order="):
                order = part[6:]
            elif part.startswith("limit="):
                limit = int(part[6:])
            else:
                rows = [r for r in rows if self._match(r, part)]
        if order:
            col, _, direction = order.partition(".")
            rows.sort(key=lambda r: r[col], reverse=direction == "desc")
        if limit is not None:
            rows = rows[:limit]
        return [dict(r) for r in rows]

    async def insert(self, table: str, data: dict[str, Any], return_data: bool = True):
        row = dict(data)
        now = datetime.now(UTC)
        if table == "agent_messages":
            for other in self.tables[table]:
                if all(other[k] == row[k] for k in ("sender_kind", "sender_id", "request_id")):
                    raise UniqueViolation("agent_messages_request_key")
            row.setdefault("id", str(uuid.uuid4()))
            row["seq"] = next(self._seq)
            row.setdefault("created_at", now)
        if table == "agent_message_deliveries":
            for other in self.tables[table]:
                if all(
                    other[k] == row[k] for k in ("message_id", "recipient_kind", "recipient_id")
                ):
                    raise UniqueViolation("agent_message_deliveries_pkey")
            row.setdefault("created_at", now)
            for col in ("delivered_at", "acknowledged_at", "expired_at", "hold_reason"):
                row.setdefault(col, None)
        self.tables[table].append(row)
        return dict(row)

    async def update(
        self, table: str, match: dict[str, Any], data: dict[str, Any], return_data: bool = True
    ):
        out = []
        for row in self.tables[table]:
            if all(str(row.get(k)) == str(v) for k, v in match.items()):
                row.update(data)
                out.append(dict(row))
        return out

    async def delete(self, table: str, match: dict[str, Any]) -> None:  # pragma: no cover
        raise NotImplementedError

    async def rpc(self, name: str, params: dict[str, Any]):  # pragma: no cover
        raise NotImplementedError


class Events:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def __call__(self, payload: dict[str, Any]) -> None:
        self.sent.append(payload)


JAN = Sender(kind="human", id="jan", via_board_key=True)


def make(
    db: MemoryDb | None = None, humans: list[str] | None = None, **cfg: Any
) -> tuple[MessageService, MemoryDb, Events]:
    db = db or MemoryDb()
    if not db.tables["agent_sessions"]:
        db.add_session("s-alpha", "alpha")
        db.add_session("s-beta", "beta", agent_id="codex-local")
    events = Events()
    svc = MessageService(
        db,
        config=BoardConfig(**cfg),
        humans=lambda: ["jan"] if humans is None else humans,
        emitter=events,
    )
    return svc, db, events


def agent(sid: str = "s-alpha", handle: str = "alpha") -> Sender:
    return Sender(kind="agent", id=sid, handle=handle)


# ---------------------------------------------------------------- 4.1 posting


def test_parse_mentions_reads_only_leading_mentions() -> None:
    assert parse_mentions("@alpha @beta: please look") == ["alpha", "beta"]
    assert parse_mentions("hello @alpha") == []
    assert parse_mentions("@alpha, then @beta") == ["alpha"]
    assert parse_mentions("@a") == []  # shorter than a handle can be


async def test_post_stores_one_message_and_one_delivery_per_recipient() -> None:
    svc, db, events = make()
    result = await svc.post(
        JAN, body="@alpha @beta status?", request_id="req-00000001", source="web"
    )
    assert result.duplicate is False
    msg = result.message
    assert {d["recipient_id"] for d in msg["deliveries"]} == {"s-alpha", "s-beta"}
    assert {d["recipient_handle"] for d in msg["deliveries"]} == {"alpha", "beta"}
    assert all(d["state"] == "queued" for d in msg["deliveries"])
    assert len(db.tables["agent_messages"]) == 1
    assert [e["event_type"] for e in events.sent] == ["message.posted"]


async def test_explicit_to_overrides_body_mentions() -> None:
    svc, _, _ = make()
    result = await svc.post(
        JAN, body="@alpha hi", to=["@beta"], request_id="req-00000002", source="cli"
    )
    assert [d["recipient_id"] for d in result.message["deliveries"]] == ["s-beta"]


async def test_same_request_id_stores_nothing_new() -> None:
    svc, db, events = make()
    first = await svc.post(JAN, body="@alpha go", request_id="req-00000003", source="web")
    again = await svc.post(JAN, body="@alpha go", request_id="req-00000003", source="web")
    assert again.duplicate is True
    assert again.message["id"] == first.message["id"]
    assert len(db.tables["agent_messages"]) == 1
    assert len(db.tables["agent_message_deliveries"]) == 1
    assert len(events.sent) == 1


async def test_concurrent_duplicate_loses_on_the_unique_key_and_returns_the_winner() -> None:
    svc, db, _ = make()
    winner = await svc.post(JAN, body="@alpha go", request_id="req-00000004", source="web")
    real_find = svc._find_duplicate
    calls = {"n": 0}

    async def blind_first_time(sender: Sender, request_id: str):
        calls["n"] += 1
        return None if calls["n"] == 1 else await real_find(sender, request_id)

    svc._find_duplicate = blind_first_time  # type: ignore[method-assign]
    again = await svc.post(JAN, body="@alpha go", request_id="req-00000004", source="web")
    assert again.duplicate is True
    assert again.message["id"] == winner.message["id"]
    assert len(db.tables["agent_messages"]) == 1


async def test_unknown_recipient_stores_nothing_and_suggests_near_handles() -> None:
    svc, db, _ = make()
    with pytest.raises(MessagingError) as err:
        await svc.post(JAN, body="@alpah hi", request_id="req-00000005", source="web")
    assert err.value.status == 422
    body = err.value.body()
    assert body["error"] == "unknown_recipient"
    assert body["unknown"] == ["alpah"]
    assert body["suggestions"] == ["alpha"]
    assert db.tables["agent_messages"] == []


async def test_one_unknown_name_refuses_the_whole_post() -> None:
    svc, db, _ = make()
    with pytest.raises(MessagingError):
        await svc.post(JAN, body="@alpha @ghost hi", request_id="req-00000006", source="web")
    assert db.tables["agent_messages"] == []


async def test_ended_session_handle_is_not_a_recipient() -> None:
    svc, db, _ = make()
    db.tables["agent_sessions"][0]["ended_at"] = datetime.now(UTC)
    with pytest.raises(MessagingError) as err:
        await svc.post(JAN, body="@alpha hi", request_id="req-00000007", source="web")
    assert err.value.error == "unknown_recipient"


async def test_no_recipient_and_no_reply_is_refused() -> None:
    svc, _, _ = make()
    with pytest.raises(MessagingError) as err:
        await svc.post(JAN, body="hello there", request_id="req-00000008", source="web")
    assert err.value.status == 422


async def test_body_bounds() -> None:
    svc, _, _ = make()
    for bad in ("", "x" * 4001):
        with pytest.raises(MessagingError) as err:
            await svc.post(JAN, body=bad, to=["alpha"], request_id="req-00000009", source="web")
        assert err.value.status == 422
    ok = await svc.post(JAN, body="x" * 4000, to=["alpha"], request_id="req-00000009", source="web")
    assert len(ok.message["body"]) == 4000


async def test_messaging_yourself_is_dropped() -> None:
    svc, _, _ = make()
    result = await svc.post(
        agent(), body="@alpha @beta hi", request_id="req-00000010", source="mcp"
    )
    assert [d["recipient_id"] for d in result.message["deliveries"]] == ["s-beta"]


async def test_request_id_with_filter_characters_cannot_alter_the_lookup() -> None:
    svc, db, _ = make()
    await svc.post(JAN, body="@alpha a", request_id="a&order=seq.desc=x1", source="web")
    again = await svc.post(JAN, body="@alpha a", request_id="a&order=seq.desc=x1", source="web")
    assert again.duplicate is True
    assert len(db.tables["agent_messages"]) == 1


# -------------------------------------------------------------- kind stamping


async def test_person_with_board_key_to_session_is_an_instruction() -> None:
    svc, _, _ = make()
    result = await svc.post(JAN, body="@alpha do it", request_id="req-00000011", source="web")
    assert result.message["deliveries"][0]["kind"] == "instruction"


async def test_person_without_board_key_is_only_a_note() -> None:
    svc, _, _ = make()
    unproven = Sender(kind="human", id="jan", via_board_key=False)
    result = await svc.post(unproven, body="@alpha do it", request_id="req-00000012", source="web")
    assert result.message["deliveries"][0]["kind"] == "note"


async def test_agent_messages_are_always_notes() -> None:
    svc, _, _ = make()
    result = await svc.post(agent(), body="@beta hello", request_id="req-00000013", source="mcp")
    assert result.message["deliveries"][0]["kind"] == "note"


async def test_a_person_cannot_instruct_with_a_board_key_that_is_not_the_principals() -> None:
    """Two people configured: nobody may instruct a session they do not own."""
    svc, _, _ = make(humans=["jan", "mia"])
    result = await svc.post(JAN, body="@alpha do it", request_id="req-00000014", source="web")
    assert result.message["deliveries"][0]["kind"] == "note"


async def test_delivery_to_a_person_is_a_note() -> None:
    svc, _, _ = make()
    result = await svc.post(agent(), body="@jan done", request_id="req-00000015", source="mcp")
    d = result.message["deliveries"][0]
    assert (d["recipient_kind"], d["recipient_id"], d["kind"]) == ("human", "jan", "note")


# ---------------------------------------------------------------------- reply


async def test_reply_without_recipient_goes_to_the_original_sender() -> None:
    svc, _, _ = make()
    first = await svc.post(JAN, body="@alpha status?", request_id="req-00000016", source="web")
    reply = await svc.post(
        agent(),
        body="all green",
        reply_to=first.message["id"],
        request_id="req-00000017",
        source="mcp",
    )
    assert reply.message["thread_id"] == first.message["thread_id"]
    assert reply.message["reply_to"] == first.message["id"]
    assert [(d["recipient_kind"], d["recipient_id"]) for d in reply.message["deliveries"]] == [
        ("human", "jan")
    ]


async def test_reply_acknowledges_the_repliers_delivery() -> None:
    svc, db, events = make()
    first = await svc.post(JAN, body="@alpha status?", request_id="req-00000018", source="web")
    await svc.post(
        agent(),
        body="ok",
        reply_to=first.message["id"],
        request_id="req-00000019",
        source="mcp",
    )
    delivery = db.tables["agent_message_deliveries"][0]
    assert delivery["state"] == "acknowledged"
    assert "message.acknowledged" in [e["event_type"] for e in events.sent]


async def test_reply_to_unknown_message_is_404() -> None:
    svc, _, _ = make()
    with pytest.raises(MessagingError) as err:
        await svc.post(
            JAN,
            body="@alpha x",
            reply_to=str(uuid.uuid4()),
            request_id="req-00000020",
            source="web",
        )
    assert err.value.status == 404


# ----------------------------------------------------- 4.3 rate limit and hops


async def test_agent_rate_limit_refuses_the_twenty_first_post_in_the_window() -> None:
    svc, db, _ = make(rate_limit_count=3, rate_limit_window_seconds=600)
    for n in range(3):
        await svc.post(agent(), body="@beta hi", request_id=f"req-rate-{n:04d}", source="mcp")
    with pytest.raises(MessagingError) as err:
        await svc.post(agent(), body="@beta hi", request_id="req-rate-9999", source="mcp")
    assert err.value.status == 429
    assert len(db.tables["agent_messages"]) == 3


async def test_rate_limit_window_forgets_old_posts() -> None:
    svc, db, _ = make(rate_limit_count=1, rate_limit_window_seconds=600)
    await svc.post(agent(), body="@beta hi", request_id="req-old-00001", source="mcp")
    db.tables["agent_messages"][0]["created_at"] = datetime.now(UTC) - timedelta(seconds=601)
    await svc.post(agent(), body="@beta hi", request_id="req-old-00002", source="mcp")


async def test_people_are_not_rate_limited() -> None:
    svc, _, _ = make(rate_limit_count=1)
    for n in range(3):
        await svc.post(JAN, body="@alpha hi", request_id=f"req-hum-{n:04d}", source="web")


async def test_agent_to_agent_chain_is_held_after_the_hop_limit() -> None:
    svc, db, events = make(max_agent_hops=2, rate_limit_count=100)
    a, b = agent("s-alpha", "alpha"), agent("s-beta", "beta")
    m1 = await svc.post(a, body="@beta one", request_id="req-hop-00001", source="mcp")
    m2 = await svc.post(
        b, body="@alpha two", reply_to=m1.message["id"], request_id="req-hop-00002", source="mcp"
    )
    m3 = await svc.post(
        a, body="@beta three", reply_to=m2.message["id"], request_id="req-hop-00003", source="mcp"
    )
    assert [m["deliveries"][0]["state"] for m in (m1.message, m2.message)] == ["queued", "queued"]
    held = m3.message["deliveries"][0]
    assert (held["state"], held["hold_reason"]) == ("held", "hop_limit")
    assert "message.held" in [e["event_type"] for e in events.sent]
    assert db.tables["agent_messages"][2]["agent_hops"] == 3


async def test_a_person_interjecting_resets_the_hop_count() -> None:
    svc, _, _ = make(max_agent_hops=1, rate_limit_count=100)
    a, b = agent("s-alpha", "alpha"), agent("s-beta", "beta")
    m1 = await svc.post(a, body="@beta one", request_id="req-rst-00001", source="mcp")
    human = await svc.post(
        JAN,
        body="@alpha carry on",
        reply_to=m1.message["id"],
        request_id="req-rst-00002",
        source="web",
    )
    reply = await svc.post(
        agent("s-alpha", "alpha"),
        body="@beta two",
        reply_to=human.message["id"],
        request_id="req-rst-00003",
        source="mcp",
    )
    assert reply.message["deliveries"][0]["state"] == "queued"
    assert b.id == "s-beta"


async def test_held_messages_are_listed_and_released_by_a_person() -> None:
    svc, _, events = make(max_agent_hops=0, rate_limit_count=100)
    posted = await svc.post(agent(), body="@beta hi", request_id="req-rel-00001", source="mcp")
    assert posted.message["deliveries"][0]["state"] == "held"
    assert [m["id"] for m in await svc.held()] == [posted.message["id"]]
    assert (await svc.inbox("session", "s-beta"))["deliveries"] == []
    released = await svc.release(posted.message["id"])
    assert released["deliveries"][0]["state"] == "queued"
    assert released["deliveries"][0]["hold_reason"] is None
    assert await svc.held() == []
    assert (await svc.inbox("session", "s-beta"))["deliveries"][0]["message_id"] == posted.message[
        "id"
    ]
    assert events.sent[-1]["event_type"] == "message.released"
    with pytest.raises(MessagingError) as err:
        await svc.release(posted.message["id"])
    assert err.value.status == 409


# ----------------------------------------------------------- inbox and receipt


async def test_inbox_lists_queued_oldest_first_and_marks_nothing() -> None:
    svc, db, _ = make()
    ids = []
    for n in range(3):
        r = await svc.post(JAN, body=f"@alpha #{n}", request_id=f"req-inb-{n:04d}", source="web")
        ids.append(r.message["id"])
    inbox = await svc.inbox("session", "s-alpha", limit=2)
    assert [d["message_id"] for d in inbox["deliveries"]] == ids[:2]
    assert inbox["remaining"] == 1
    item = inbox["deliveries"][0]
    assert set(item) == {
        "message_id",
        "thread_id",
        "reply_to",
        "sender_kind",
        "sender_id",
        "sender_handle",
        "kind",
        "body",
        "created_at",
    }
    assert {d["state"] for d in db.tables["agent_message_deliveries"]} == {"queued"}
    assert await svc.inbox_count("s-alpha") == 3


async def test_receipt_moves_only_queued_deliveries_and_only_once() -> None:
    svc, db, events = make()
    r = await svc.post(JAN, body="@alpha hi", request_id="req-dlv-00001", source="web")
    mid = r.message["id"]
    moved = await svc.mark_delivered("session", "s-alpha", [mid])
    assert [m["message_id"] for m in moved] == [mid]
    assert db.tables["agent_message_deliveries"][0]["state"] == "delivered"
    assert await svc.mark_delivered("session", "s-alpha", [mid]) == []
    assert await svc.mark_delivered("session", "s-beta", [mid]) == []
    assert (await svc.inbox("session", "s-alpha"))["deliveries"] == []
    assert await svc.inbox_count("s-alpha") == 0
    assert [e["event_type"] for e in events.sent].count("message.delivered") == 1


async def test_ack_moves_queued_or_delivered_and_is_repeatable() -> None:
    svc, db, _ = make()
    r = await svc.post(JAN, body="@alpha hi", request_id="req-ack-00001", source="web")
    mid = r.message["id"]
    await svc.mark_delivered("session", "s-alpha", [mid])
    row = await svc.acknowledge(mid, "session", "s-alpha")
    assert row and row["state"] == "acknowledged"
    again = await svc.acknowledge(mid, "session", "s-alpha")
    assert again and again["state"] == "acknowledged"
    with pytest.raises(MessagingError) as err:
        await svc.acknowledge(mid, "session", "s-beta")
    assert err.value.status == 404
    assert db.tables["agent_message_deliveries"][0]["state"] == "acknowledged"


# --------------------------------------------------------------------- reading


async def test_thread_read_includes_per_recipient_states() -> None:
    svc, _, _ = make()
    first = await svc.post(JAN, body="@alpha @beta hi", request_id="req-thr-00001", source="web")
    await svc.mark_delivered("session", "s-alpha", [first.message["id"]])
    thread = await svc.thread(first.message["thread_id"])
    states = {d["recipient_id"]: d["state"] for d in thread[0]["deliveries"]}
    assert states == {"s-alpha": "delivered", "s-beta": "queued"}
    assert await svc.thread(first.message["thread_id"], after_seq=thread[0]["seq"]) == []
    with pytest.raises(MessagingError) as err:
        await svc.thread(str(uuid.uuid4()))
    assert err.value.status == 404


async def test_session_read_returns_what_it_sent_and_received() -> None:
    svc, _, _ = make()
    await svc.post(JAN, body="@alpha in", request_id="req-ses-00001", source="web")
    await svc.post(agent(), body="@beta out", request_id="req-ses-00002", source="mcp")
    await svc.post(JAN, body="@beta other", request_id="req-ses-00003", source="web")
    msgs = await svc.for_recipient("session", "s-alpha")
    assert [m["body"] for m in msgs] == ["@alpha in", "@beta out"]


# ---------------------------------------------------------------------- expiry


async def test_expiry_marks_old_pending_deliveries_undeliverable_and_emits() -> None:
    svc, db, events = make(message_ttl_seconds=3600)
    old = await svc.post(JAN, body="@alpha old", request_id="req-exp-00001", source="web")
    await svc.post(JAN, body="@beta new", request_id="req-exp-00002", source="web")
    db.tables["agent_message_deliveries"][0]["created_at"] = datetime.now(UTC) - timedelta(hours=2)
    assert await svc.expire_stale() == 1
    first, second = db.tables["agent_message_deliveries"]
    assert first["state"] == "undeliverable" and first["expired_at"] is not None
    assert second["state"] == "queued"
    assert events.sent[-1]["event_type"] == "message.expired"
    assert events.sent[-1]["message_id"] == old.message["id"]
    assert await svc.expire_stale() == 0


async def test_an_ended_session_keeps_its_queued_messages_until_expiry() -> None:
    svc, db, _ = make()
    await svc.post(JAN, body="@alpha hi", request_id="req-end-00001", source="web")
    db.tables["agent_sessions"][0]["ended_at"] = datetime.now(UTC)
    assert await svc.inbox_count("s-alpha") == 1
    assert await svc.expire_stale() == 0


# ---------------------------------------------------------------------- events


async def test_events_carry_identifiers_and_states_never_the_body() -> None:
    svc, _, events = make(max_agent_hops=0, rate_limit_count=100)
    secret = "TOPSECRET-BODY-TEXT"
    posted = await svc.post(
        agent(), body=f"@beta {secret}", request_id="req-evt-00001", source="mcp"
    )
    await svc.release(posted.message["id"])
    await svc.mark_delivered("session", "s-beta", [posted.message["id"]])
    await svc.acknowledge(posted.message["id"], "session", "s-beta")
    assert {e["event_type"] for e in events.sent} == {
        "message.posted",
        "message.held",
        "message.released",
        "message.delivered",
        "message.acknowledged",
    }
    for event in events.sent:
        assert secret not in str(event)
        assert set(event) == {
            "event_type",
            "message_id",
            "thread_id",
            "sender_kind",
            "sender_id",
            "recipients",
            "occurred_at",
        }
        for r in event["recipients"]:
            assert set(r) == {"recipient_kind", "recipient_id", "kind", "state"}


async def test_a_failing_event_publisher_does_not_fail_the_post() -> None:
    svc, db, _ = make()

    async def boom(_: dict[str, Any]) -> None:
        raise RuntimeError("bus down")

    svc._emitter = boom
    result = await svc.post(JAN, body="@alpha hi", request_id="req-bad-00001", source="web")
    assert result.message["id"]
    assert len(db.tables["agent_messages"]) == 1


# ------------------------------------------------------------------- event bus


async def test_coordinator_message_channel_is_registered_and_dispatches() -> None:
    import json

    from src.event_bus import CHANNELS, EventBusService

    assert "coordinator_message" in CHANNELS
    bus = EventBusService(dsn="postgresql://unused")
    seen: list[Any] = []

    async def cb(event: Any) -> None:
        seen.append(event)

    bus.on_event("coordinator_message", cb)
    payload = {
        "event_type": "message.posted",
        "message_id": str(uuid.uuid4()),
        "thread_id": str(uuid.uuid4()),
        "sender_kind": "human",
        "sender_id": "jan",
        "recipients": [],
        "occurred_at": datetime.now(UTC).isoformat(),
    }
    await bus._dispatch("coordinator_message", json.dumps(payload))
    import asyncio

    await asyncio.sleep(0.05)
    assert [e.event_type for e in seen] == ["message.posted"]
    assert seen[0].entity_id == payload["message_id"]
    assert seen[0].context == payload


# --- ids that are not message ids -------------------------------------------

BAD_IDS = ["not-a-uuid", "x&state=eq.acknowledged", "", "1 or 1=1"]


@pytest.mark.parametrize("bad", BAD_IDS[:2] + BAD_IDS[3:])
async def test_reply_to_that_is_not_an_id_is_refused_and_stores_nothing(bad: str) -> None:
    svc, db, _ = make()
    with pytest.raises(MessagingError) as err:
        await svc.post(
            JAN, body="@alpha x", reply_to=bad, request_id="req-00000090", source="web"
        )
    assert (err.value.status, err.value.error) == (422, "invalid_id")
    assert db.tables["agent_messages"] == []


@pytest.mark.parametrize("bad", BAD_IDS)
async def test_thread_read_refuses_a_thread_id_that_is_not_an_id(bad: str) -> None:
    svc, _, _ = make()
    with pytest.raises(MessagingError) as err:
        await svc.thread(bad)
    assert (err.value.status, err.value.error) == (422, "invalid_id")


@pytest.mark.parametrize("bad", BAD_IDS)
async def test_receipt_ack_and_release_refuse_ids_that_are_not_ids(bad: str) -> None:
    svc, db, _ = make()
    posted = await svc.post(JAN, body="@alpha a", request_id="req-00000091", source="web")
    before = [dict(d) for d in db.tables["agent_message_deliveries"]]

    for call in (
        svc.mark_delivered("session", "s-alpha", [posted.message["id"], bad]),
        svc.acknowledge(bad, "session", "s-alpha"),
        svc.release(bad),
        svc.delivery_context(bad),
    ):
        with pytest.raises(MessagingError) as err:
            await call
        assert (err.value.status, err.value.error) == (422, "invalid_id")

    # One bad id refuses the whole receipt: the good id beside it is not marked.
    assert db.tables["agent_message_deliveries"] == before


async def test_message_ids_are_accepted_in_any_uuid_spelling() -> None:
    svc, _, _ = make()
    posted = await svc.post(JAN, body="@alpha a", request_id="req-00000092", source="web")
    moved = await svc.mark_delivered("session", "s-alpha", [posted.message["id"].upper()])
    assert [d["message_id"] for d in moved] == [posted.message["id"]]
