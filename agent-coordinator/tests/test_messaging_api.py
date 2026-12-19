"""HTTP routes for the message board (add-coordinator-message-board, 4.7/4.8)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from src import coordination_api, messaging_api
from src import messaging as messaging_module
from src.config import BoardConfig, reset_config
from src.coordination_api import create_coordination_api
from src.messaging import MessageService
from tests.test_messaging import Events, MemoryDb

BOARD_KEY = "board-secret-for-jan"
CLAUDE = {"X-API-Key": "k-claude"}
CODEX = {"X-API-Key": "k-codex"}
JAN = {"X-API-Key": "k-claude", "X-Board-Key": BOARD_KEY}


class FakeAudit:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def log_operation(self, **kw: Any) -> None:
        self.calls.append(kw)


class World:
    def __init__(self, client: TestClient, db: MemoryDb, events: Events, audit: FakeAudit):
        self.client, self.db, self.events, self.audit = client, db, events, audit
        self.denied: set[str] = set()


def _build(monkeypatch: pytest.MonkeyPatch, enabled: bool) -> World:
    monkeypatch.setenv("SUPABASE_URL", "http://localhost:54321")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "test-service-key")
    monkeypatch.setenv("COORDINATION_API_KEYS", "k-claude,k-codex")
    monkeypatch.setenv(
        "COORDINATION_API_KEY_IDENTITIES",
        json.dumps(
            {
                "k-claude": {"agent_id": "claude-local", "agent_type": "claude_code"},
                "k-codex": {"agent_id": "codex-local", "agent_type": "codex"},
            }
        ),
    )
    monkeypatch.setenv(
        "COORDINATION_BOARD_KEYS",
        json.dumps({"jan": hashlib.sha256(BOARD_KEY.encode()).hexdigest()}),
    )
    if enabled:
        monkeypatch.setenv("COORDINATOR_MESSAGING_ENABLED", "true")
    else:
        monkeypatch.delenv("COORDINATOR_MESSAGING_ENABLED", raising=False)
    reset_config()

    db = MemoryDb()
    db.add_session("s-alpha", "alpha")
    db.add_session("s-beta", "beta", agent_id="codex-local")
    events = Events()
    service = MessageService(
        db, config=BoardConfig(messaging_enabled=enabled), humans=lambda: ["jan"], emitter=events
    )
    audit = FakeAudit()
    monkeypatch.setattr(messaging_module, "get_message_service", lambda: service)
    monkeypatch.setattr(messaging_api, "get_message_service", lambda: service)
    monkeypatch.setattr(messaging_api, "get_db", lambda: db)
    import src.audit as audit_module

    monkeypatch.setattr(audit_module, "get_audit_service", lambda: audit)

    class _Discovery:
        async def record_status(self, *a: Any, **kw: Any) -> str:
            return "ok"

        async def heartbeat(self, *a: Any, **kw: Any) -> None:
            return None

    from src import discovery as discovery_module

    monkeypatch.setattr(discovery_module, "get_discovery_service", lambda: _Discovery())

    world: dict[str, World] = {}
    real_authorize = coordination_api.authorize_operation

    async def authorize(agent_id: str, agent_type: str, operation: str, *a: Any, **kw: Any):
        if operation in world["w"].denied:
            raise HTTPException(status_code=403, detail="policy says no")
        return None

    monkeypatch.setattr(coordination_api, "authorize_operation", authorize)
    client = TestClient(create_coordination_api())
    monkeypatch.setattr(coordination_api, "authorize_operation", real_authorize)
    world["w"] = World(client, db, events, audit)
    return world["w"]


@pytest.fixture
def on(monkeypatch: pytest.MonkeyPatch):
    w = _build(monkeypatch, True)
    yield w
    reset_config()


@pytest.fixture
def off(monkeypatch: pytest.MonkeyPatch):
    w = _build(monkeypatch, False)
    yield w
    reset_config()


ROUTES = [
    ("post", "/messages", {"body": "hi", "request_id": "req-00000001", "session_id": "s-alpha"}),
    ("get", "/messages?session_id=s-alpha", None),
    ("get", "/messages/inbox?session_id=s-alpha", None),
    ("post", "/messages/delivered", {"session_id": "s-alpha", "message_ids": ["x"]}),
    ("post", "/messages/abc/ack", {"session_id": "s-alpha"}),
    ("get", "/messages/held", None),
    ("post", "/messages/abc/release", None),
]


def _call(client: TestClient, method: str, url: str, body: Any, headers: dict[str, str]):
    return getattr(client, method)(
        url, headers=headers, **({"json": body} if body is not None else {})
    )


# ------------------------------------------------------------- flag and auth


@pytest.mark.parametrize(("method", "url", "body"), ROUTES)
def test_every_route_is_404_when_messaging_is_off(off: World, method, url, body) -> None:
    # Even without a key and with an invalid body: the flag is checked first.
    for headers in ({}, CLAUDE, JAN):
        r = _call(off.client, method, url, body, headers)
        assert r.status_code == 404
        assert r.json()["error"] == "messaging_disabled"


def test_bridge_probe_is_422_when_on(on: World) -> None:
    assert on.client.post("/messages/delivered", headers=CLAUDE, json={}).status_code == 422


def test_bridge_probe_is_404_when_off(off: World) -> None:
    r = off.client.post("/messages/delivered", headers=CLAUDE, json={})
    assert r.status_code == 404 and r.json()["error"] == "messaging_disabled"


@pytest.mark.parametrize(("method", "url", "body"), ROUTES)
def test_every_route_needs_the_coordinator_key(on: World, method, url, body) -> None:
    r = _call(on.client, method, url, body, {})
    assert r.status_code == 401
    assert r.json()["error"] == "unauthorized"


@pytest.mark.parametrize(("method", "url", "body"), ROUTES)
def test_a_wrong_board_key_is_403_never_a_downgrade(on: World, method, url, body) -> None:
    r = _call(on.client, method, url, body, {**CLAUDE, "X-Board-Key": "nope"})
    assert r.status_code == 403
    assert r.json()["error"] == "invalid_board_key"
    assert "nope" not in r.text


def test_cors_preflight_allows_the_board_key_header(on: World) -> None:
    r = on.client.options(
        "/messages",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-board-key,authorization,content-type",
        },
    )
    assert r.status_code == 200
    assert "x-board-key" in r.headers["access-control-allow-headers"].lower()


# --------------------------------------------------------------- posting


def test_an_agent_posts_a_note_to_another_session(on: World) -> None:
    r = on.client.post(
        "/messages",
        headers=CLAUDE,
        json={"body": "@beta look at this", "request_id": "req-00000001", "session_id": "s-alpha"},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["duplicate"] is False
    assert data["message"]["sender_id"] == "s-alpha"
    assert data["message"]["source"] == "mcp"
    assert [d["kind"] for d in data["message"]["deliveries"]] == ["note"]
    assert on.audit.calls == []  # no human intervention


def test_a_repeated_request_id_is_a_duplicate(on: World) -> None:
    body = {"body": "@beta hi", "request_id": "req-00000002", "session_id": "s-alpha"}
    first = on.client.post("/messages", headers=CLAUDE, json=body).json()
    again = on.client.post("/messages", headers=CLAUDE, json=body).json()
    assert again["duplicate"] is True
    assert again["message"]["id"] == first["message"]["id"]


def test_the_kind_in_the_request_is_ignored(on: World) -> None:
    r = on.client.post(
        "/messages",
        headers=CLAUDE,
        json={
            "body": "@beta do it",
            "request_id": "req-00000003",
            "session_id": "s-alpha",
            "kind": "instruction",
        },
    )
    assert r.json()["message"]["deliveries"][0]["kind"] == "note"


def test_a_person_with_a_board_key_posts_an_instruction(on: World) -> None:
    r = on.client.post(
        "/messages",
        headers=JAN,
        json={"body": "@alpha stop", "request_id": "req-00000004", "source": "web"},
    )
    assert r.status_code == 200, r.text
    msg = r.json()["message"]
    assert (msg["sender_kind"], msg["sender_id"], msg["source"]) == ("human", "jan", "web")
    assert msg["deliveries"][0]["kind"] == "instruction"
    assert on.audit.calls and on.audit.calls[0]["parameters"]["human"] == "jan"
    assert "stop" not in json.dumps(on.audit.calls, default=str)


def test_session_handle_alone_never_makes_an_instruction(on: World) -> None:
    r = on.client.post(
        "/messages",
        headers=CLAUDE,
        json={
            "body": "@beta from jan",
            "request_id": "req-00000005",
            "session_id": "s-alpha",
            "source": "web",
        },
    )
    assert r.json()["message"]["deliveries"][0]["kind"] == "note"


def test_an_agent_post_needs_a_session(on: World) -> None:
    r = on.client.post(
        "/messages", headers=CLAUDE, json={"body": "hi", "request_id": "req-00000006"}
    )
    assert r.status_code == 422 and r.json()["error"] == "session_required"


def test_a_key_cannot_post_as_someone_elses_session(on: World) -> None:
    r = on.client.post(
        "/messages",
        headers=CLAUDE,
        json={"body": "@alpha hi", "request_id": "req-00000007", "session_id": "s-beta"},
    )
    assert r.status_code == 403


def test_an_unknown_session_is_404(on: World) -> None:
    r = on.client.post(
        "/messages",
        headers=CLAUDE,
        json={"body": "hi", "request_id": "req-00000008", "session_id": "s-ghost"},
    )
    assert r.status_code == 404 and r.json()["error"] == "unknown_session"


def test_unknown_recipient_is_422_with_suggestions(on: World) -> None:
    r = on.client.post(
        "/messages",
        headers=JAN,
        json={"body": "@alpah hi", "request_id": "req-00000009", "source": "web"},
    )
    assert r.status_code == 422
    data = r.json()
    assert data["error"] == "unknown_recipient"
    assert data["unknown"] == ["alpah"]
    assert "alpha" in data["suggestions"]


def test_policy_denial_is_403(on: World) -> None:
    on.denied.add("send_message")
    r = on.client.post(
        "/messages",
        headers=CLAUDE,
        json={"body": "@beta hi", "request_id": "req-00000010", "session_id": "s-alpha"},
    )
    assert r.status_code == 403


# ------------------------------------------------------- inbox, receipt, ack


def _send_to_alpha(w: World, rid: str = "req-00000020") -> dict[str, Any]:
    return w.client.post(
        "/messages", headers=JAN, json={"body": "@alpha stop", "request_id": rid, "source": "web"}
    ).json()["message"]


def test_inbox_receipt_and_ack_roundtrip(on: World) -> None:
    msg = _send_to_alpha(on)
    inbox = on.client.get("/messages/inbox?session_id=s-alpha&limit=5", headers=CLAUDE).json()
    assert inbox["remaining"] == 0
    item = inbox["deliveries"][0]
    assert item["message_id"] == msg["id"] and item["kind"] == "instruction"

    # Reading marks nothing.
    again = on.client.get("/messages/inbox?session_id=s-alpha", headers=CLAUDE).json()
    assert len(again["deliveries"]) == 1

    on.audit.calls.clear()
    r = on.client.post(
        "/messages/delivered",
        headers=CLAUDE,
        json={"session_id": "s-alpha", "message_ids": [msg["id"]]},
    )
    assert r.status_code == 200 and r.json()["delivered"] == [msg["id"]]
    assert (
        on.client.get("/messages/inbox?session_id=s-alpha", headers=CLAUDE).json()["deliveries"]
        == []
    )
    # Delivering an instruction is audited, without its body.
    assert len(on.audit.calls) == 1
    params = on.audit.calls[0]["parameters"]
    assert params["human"] == "jan" and params["message_id"] == msg["id"]
    assert "stop" not in json.dumps(on.audit.calls, default=str)

    ack = on.client.post(
        f"/messages/{msg['id']}/ack", headers=CLAUDE, json={"session_id": "s-alpha"}
    )
    assert ack.status_code == 200 and ack.json()["state"] == "acknowledged"


def test_delivering_a_note_writes_no_audit_entry(on: World) -> None:
    posted = on.client.post(
        "/messages",
        headers=CODEX,
        json={"body": "@alpha fyi", "request_id": "req-00000021", "session_id": "s-beta"},
    ).json()["message"]
    on.client.post(
        "/messages/delivered",
        headers=CLAUDE,
        json={"session_id": "s-alpha", "message_ids": [posted["id"]]},
    )
    assert on.audit.calls == []


def test_one_agent_cannot_read_anothers_inbox(on: World) -> None:
    _send_to_alpha(on)
    assert on.client.get("/messages/inbox?session_id=s-alpha", headers=CODEX).status_code == 403
    r = on.client.post(
        "/messages/delivered", headers=CODEX, json={"session_id": "s-alpha", "message_ids": ["x"]}
    )
    assert r.status_code == 403


def test_inbox_needs_a_session_or_a_board_key(on: World) -> None:
    assert on.client.get("/messages/inbox", headers=CLAUDE).status_code == 422


def test_delivered_rejects_an_empty_id_list(on: World) -> None:
    r = on.client.post(
        "/messages/delivered", headers=CLAUDE, json={"session_id": "s-alpha", "message_ids": []}
    )
    assert r.status_code == 422


def test_ack_of_an_unknown_message_is_404(on: World) -> None:
    r = on.client.post(
        "/messages/00000000-0000-0000-0000-000000000000/ack",
        headers=CLAUDE,
        json={"session_id": "s-alpha"},
    )
    assert r.status_code == 404 and r.json()["error"] == "unknown_delivery"


# ------------------------------------------------------------ reads, release


def test_reading_messages_for_a_session(on: World) -> None:
    msg = _send_to_alpha(on)
    r = on.client.get("/messages?session_id=s-alpha", headers=CLAUDE)
    assert r.status_code == 200
    assert [m["id"] for m in r.json()["messages"]] == [msg["id"]]
    assert on.client.get("/messages?session_id=s-alpha", headers=CODEX).status_code == 403
    assert on.client.get("/messages?session_id=s-alpha", headers=JAN).status_code == 200


def test_reading_a_thread_needs_a_board_key(on: World) -> None:
    msg = _send_to_alpha(on)
    url = f"/messages?thread_id={msg['thread_id']}"
    assert on.client.get(url, headers=CLAUDE).status_code == 403
    r = on.client.get(url, headers=JAN)
    assert r.status_code == 200 and len(r.json()["messages"]) == 1
    assert on.client.get("/messages", headers=JAN).status_code == 422


def test_held_and_release_need_a_board_key(on: World) -> None:
    assert on.client.get("/messages/held", headers=CLAUDE).status_code == 403
    assert on.client.post("/messages/x/release", headers=CLAUDE).status_code == 403
    assert on.client.get("/messages/held", headers=JAN).json() == {"messages": []}


def test_a_held_message_can_be_released_by_a_person(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = _build(monkeypatch, True)
    try:
        service = messaging_api.get_message_service()
        service.config.max_agent_hops = 0  # type: ignore[misc]
        r = w.client.post(
            "/messages",
            headers=CLAUDE,
            json={"body": "@beta hop", "request_id": "req-00000030", "session_id": "s-alpha"},
        )
        mid = r.json()["message"]["id"]
        assert r.json()["message"]["deliveries"][0]["state"] == "held"
        held = w.client.get("/messages/held", headers=JAN).json()["messages"]
        assert [m["id"] for m in held] == [mid]
        out = w.client.post(f"/messages/{mid}/release", headers=JAN)
        assert out.status_code == 200
        assert out.json()["deliveries"][0]["state"] == "queued"
        assert w.audit.calls[-1]["operation"] == "message_released_by_human"
        again = w.client.post(f"/messages/{mid}/release", headers=JAN)
        assert again.status_code == 409
    finally:
        reset_config()


def test_release_denied_by_policy_is_403(on: World) -> None:
    on.denied.add("release_message")
    assert on.client.post("/messages/x/release", headers=JAN).status_code == 403


# --------------------------------------------------------------- inbox_count


def _report(w: World, **extra: Any):
    return w.client.post(
        "/status/report",
        headers=CLAUDE,
        json={"event_type": "status.heartbeat", "agent_id": "claude-local", **extra},
    )


def test_status_report_returns_the_real_inbox_count(
    on: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _send_to_alpha(on)
    _send_to_alpha(on, "req-00000022")
    r = _report(on, session_id="s-alpha")
    assert r.status_code == 200, r.text
    assert r.json()["inbox_count"] == 2
    assert _report(on).json()["inbox_count"] == 0  # no session id


def test_status_report_inbox_count_is_zero_when_off(off: World) -> None:
    r = _report(off, session_id="s-alpha")
    assert r.status_code == 200 and r.json()["inbox_count"] == 0


# ------------------------------------------------------------ ids that are not ids


def test_an_id_that_is_not_an_id_is_a_422_on_every_route_that_takes_one(on: World) -> None:
    msg = _send_to_alpha(on)
    bad = "x&state=eq.acknowledged"
    calls = [
        on.client.post("/messages/not-a-uuid/ack", headers=CLAUDE, json={"session_id": "s-alpha"}),
        on.client.post("/messages/not-a-uuid/release", headers=JAN),
        on.client.get("/messages", headers=JAN, params={"thread_id": bad}),
        on.client.post(
            "/messages/delivered",
            headers=CLAUDE,
            json={"session_id": "s-alpha", "message_ids": [msg["id"], bad]},
        ),
        on.client.post(
            "/messages",
            headers=CLAUDE,
            json={
                "body": "@alpha hello",
                "request_id": "req-bad-reply-1",
                "session_id": "s-alpha",
                "reply_to": bad,
            },
        ),
    ]
    assert [(r.status_code, r.json().get("error")) for r in calls] == [(422, "invalid_id")] * 5
    # the receipt that carried one bad id marked nothing
    inbox = on.client.get("/messages/inbox?session_id=s-alpha", headers=CLAUDE).json()
    assert [d["message_id"] for d in inbox["deliveries"]] == [msg["id"]]
