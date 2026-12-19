"""Message board end to end (add-coordinator-message-board, task 8.1).

A real coordinator HTTP API process on a real Postgres, driven over HTTP, with
the real ``board_hook.py`` run as a subprocess for each session. Covers
coordinator-messaging.1, .15, .16 and agent-coordinator.17, .32.

Needs the local Postgres (``POSTGRES_DSN``, default port 54322) with migrations
applied. Without it the module skips; with ``REQUIRE_POSTGRES_TESTS=1`` a missing
database fails the run instead.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import asyncpg
import pytest

POSTGRES_DSN = os.environ.get(
    "POSTGRES_DSN", "postgresql://postgres:postgres@localhost:54322/postgres"
)
ROOT = Path(__file__).resolve().parents[3]
COORDINATOR_DIR = ROOT / "agent-coordinator"
HOOK = ROOT / "skills" / "session-bootstrap" / "scripts" / "hooks" / "board_hook.py"
AGENT_ID = "e2e-board-agent"


def _postgres_up() -> bool:
    async def check() -> bool:
        try:
            conn = await asyncpg.connect(dsn=POSTGRES_DSN, timeout=2.0)
            try:
                await conn.fetchval("SELECT 1 FROM agent_messages LIMIT 1")
            finally:
                await conn.close()
            return True
        except Exception:  # noqa: BLE001
            return False

    return asyncio.run(check())


_AVAILABLE = _postgres_up()
if not _AVAILABLE and os.environ.get("REQUIRE_POSTGRES_TESTS") != "1":
    pytest.skip("PostgreSQL with the board schema is not available", allow_module_level=True)

pytestmark = pytest.mark.e2e


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _http(
    base: str, method: str, path: str, key: str, body: dict | None = None,
    board_key: str | None = None,
) -> tuple[int, dict[str, Any]]:
    headers = {"X-API-Key": key, "Content-Type": "application/json"}
    if board_key:
        headers["X-Board-Key"] = board_key
    data = json.dumps(body).encode() if body is not None else None
    try:
        request = Request(base + path, data=data, headers=headers, method=method)
        with urlopen(request, timeout=10) as r:  # noqa: S310
            return r.status, json.loads(r.read() or b"{}")
    except HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


@pytest.fixture(scope="module")
def keys() -> dict[str, str]:
    return {"api": secrets.token_urlsafe(24), "board": secrets.token_urlsafe(24)}


@pytest.fixture(scope="module")
def coordinator(keys):
    port = _free_port()
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "DB_BACKEND": "postgres",
        "POSTGRES_DSN": POSTGRES_DSN,
        "API_HOST": "127.0.0.1",
        "API_PORT": str(port),
        "COORDINATION_API_KEYS": keys["api"],
        "COORDINATION_API_KEY_IDENTITIES": json.dumps(
            {keys["api"]: {"agent_id": AGENT_ID, "agent_type": "claude_code"}}
        ),
        "COORDINATOR_MESSAGING_ENABLED": "1",
        "COORDINATION_BOARD_KEYS": json.dumps(
            {"jan": hashlib.sha256(keys["board"].encode()).hexdigest()}
        ),
        "COORDINATOR_PROFILE": "local",
        "NOTIFICATION_CHANNELS": "",
    }
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "src.coordination_api"],
        cwd=COORDINATOR_DIR, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                pytest.fail("coordinator process exited during startup")
            try:
                with urlopen(base + "/health", timeout=2):  # noqa: S310
                    break
            except OSError:
                time.sleep(0.3)
        else:
            pytest.fail("coordinator did not become healthy")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


@pytest.fixture
def cleanup():
    created: list[str] = []
    yield created

    async def purge() -> None:
        sessions = [c for c in created if not c.startswith("tag:")]
        patterns = [f"%{c[4:]}%" for c in created if c.startswith("tag:")]
        conn = await asyncpg.connect(dsn=POSTGRES_DSN, timeout=5.0)
        try:
            ids = "SELECT id FROM agent_messages WHERE sender_id = ANY($1) OR body LIKE ANY($2)"
            await conn.execute(
                f"DELETE FROM agent_message_deliveries WHERE message_id IN ({ids})",
                sessions, patterns,
            )
            await conn.execute(
                "DELETE FROM agent_message_deliveries WHERE recipient_id = ANY($1)", sessions
            )
            await conn.execute(
                "DELETE FROM agent_messages WHERE sender_id = ANY($1) OR body LIKE ANY($2)",
                sessions, patterns,
            )
            await conn.execute("DELETE FROM agent_sessions WHERE id = ANY($1)", sessions)
        finally:
            await conn.close()

    asyncio.run(purge())


class _Flaky(BaseHTTPRequestHandler):
    """Forwards to the coordinator but fails every receipt (POST /messages/delivered)."""

    upstream = ""
    fail_receipts = True

    def _forward(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        is_receipt = self.command == "POST" and self.path.startswith("/messages/delivered")
        if is_receipt and self.fail_receipts:
            self.send_response(503)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        headers = {k: v for k, v in self.headers.items() if k.lower() != "host"}
        try:
            with urlopen(Request(self.upstream + self.path, data=body, headers=headers,  # noqa: S310
                                 method=self.command), timeout=10) as r:
                status, payload = r.status, r.read()
        except HTTPError as exc:
            status, payload = exc.code, exc.read()
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = do_POST = _forward  # noqa: N815

    def log_message(self, *args: object) -> None:
        pass


def _run_hook(url: str, key: str, session_id: str, cwd: Path, event: str, state: Path):
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(state),
        "COORDINATION_API_URL": url,
        "COORDINATION_API_KEY": key,
        "AGENT_ID": AGENT_ID,
        "AGENT_TYPE": "claude_code",
        "BOARD_HOOK_STATE_DIR": str(state),
    }
    payload = {"hook_event_name": event, "session_id": session_id, "cwd": str(cwd),
               "prompt": "go"}
    return subprocess.run(  # noqa: S603
        [sys.executable, str(HOOK)], input=json.dumps(payload), env=env,
        capture_output=True, text=True, timeout=30, check=False,
    )


def _sessions_by_id(base: str, key: str) -> dict[str, dict[str, Any]]:
    status, view = _http(base, "GET", "/status/agents", key)
    assert status == 200
    found: dict[str, dict[str, Any]] = {}
    for project in view["projects"]:
        for effort in project["efforts"]:
            for session in effort["sessions"]:
                found[session["session_id"]] = {
                    **session, "_project": project["project"], "_change": effort["change_id"],
                }
    return found


@pytest.mark.parametrize(
    "session_id_for",
    [
        pytest.param(lambda tag, name: f"e2e-{tag}-{name}", id="plain-session-id"),
        # Claude Code names its sessions with a UUID; the id column is TEXT.
        pytest.param(lambda tag, name: str(uuid.uuid4()), id="uuid-session-id"),
    ],
)
def test_message_board_end_to_end(coordinator, keys, cleanup, tmp_path, session_id_for):
    base, api, board = coordinator, keys["api"], keys["board"]
    tag = uuid.uuid4().hex[:8]
    change = f"e2e-change-{tag}"
    cleanup.append(f"tag:{tag}")
    sessions: dict[str, dict[str, Any]] = {}
    for name in ("alpha", "beta"):
        sid = session_id_for(tag, name)
        cleanup.append(sid)
        status, reg = _http(base, "POST", "/discovery/register", api, {
            "agent_id": AGENT_ID, "agent_type": "claude_code", "session_id": sid,
            "project": f"proj-{name}-{tag}", "change_id": change, "phase": "IMPLEMENT",
        })
        assert status == 200 and reg["success"] and reg["handle"], reg
        cwd = tmp_path / f"cwd-{name}"
        cwd.mkdir()
        (cwd / "loop-state.json").write_text(
            json.dumps({"current_phase": "IMPLEMENT", "change_id": change})
        )
        status, _ = _http(base, "POST", "/status/report", api, {
            "agent_id": AGENT_ID, "session_id": sid, "project": f"proj-{name}-{tag}",
            "change_id": change, "phase": "IMPLEMENT", "lifecycle_event": "prompt",
            "event_type": "status.heartbeat",
        })
        assert status == 200
        sessions[name] = {"id": sid, "handle": reg["handle"], "cwd": cwd,
                          "state": tmp_path / f"state-{name}"}

    # Status view: project, change, phase and handle per session (agent-coordinator.17/.32).
    seen = _sessions_by_id(base, api)
    for name, info in sessions.items():
        row = seen[info["id"]]
        assert row["handle"] == info["handle"]
        assert row["phase"] == "IMPLEMENT"
        assert row["_project"] == f"proj-{name}-{tag}"
        assert row["_change"] == change

    alpha, beta = sessions["alpha"], sessions["beta"]
    marker = f"please-rebase-{tag}"
    status, posted = _http(base, "POST", "/messages", api, {
        "body": f"@{alpha['handle']} {marker}", "request_id": f"req-{tag}-1",
    }, board_key=board)
    assert status == 200, posted
    message_id = posted["message"]["id"]
    assert [d["recipient_id"] for d in posted["message"]["deliveries"]] == [alpha["id"]]

    assert _sessions_by_id(base, api)[alpha["id"]]["queued_messages"] == 1

    # Print-then-receipt: the receipt call fails, so the message prints but stays queued.
    handler = type("Flaky", (_Flaky,), {"upstream": base, "fail_receipts": True})
    proxy = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    try:
        proxy_url = f"http://127.0.0.1:{proxy.server_address[1]}"
        first = _run_hook(proxy_url, api, alpha["id"], alpha["cwd"], "UserPromptSubmit",
                          alpha["state"])
        assert first.returncode == 0
        assert marker in first.stdout
    finally:
        proxy.shutdown()
        proxy.server_close()

    status, inbox = _http(base, "GET", f"/messages/inbox?session_id={alpha['id']}", api)
    assert status == 200
    assert [d["message_id"] for d in inbox["deliveries"]] == [message_id]  # still queued

    # The other session's hook prints nothing for it.
    other = _run_hook(base, api, beta["id"], beta["cwd"], "UserPromptSubmit", beta["state"])
    assert other.returncode == 0
    assert marker not in other.stdout
    assert other.stdout.strip() == ""

    # Direct run: printed again, then receipted.
    second = _run_hook(base, api, alpha["id"], alpha["cwd"], "UserPromptSubmit", alpha["state"])
    assert marker in second.stdout
    assert message_id in second.stdout
    status, thread = _http(base, "GET", f"/messages?thread_id={posted['message']['thread_id']}",
                           api, board_key=board)
    assert status == 200
    delivery = [d for d in thread["messages"][0]["deliveries"] if d["recipient_id"] == alpha["id"]]
    assert delivery[0]["state"] == "delivered"

    status, inbox = _http(base, "GET", f"/messages/inbox?session_id={alpha['id']}", api)
    assert inbox["deliveries"] == []
    again = _run_hook(base, api, alpha["id"], alpha["cwd"], "UserPromptSubmit", alpha["state"])
    assert marker not in again.stdout

    # Reply from the session reaches the sender and is recorded in the thread.
    reply_text = f"rebased-{tag}"
    status, reply = _http(base, "POST", "/messages", api, {
        "body": reply_text, "request_id": f"req-{tag}-2", "session_id": alpha["id"],
        "reply_to": message_id,
    })
    assert status == 200, reply
    assert reply["message"]["thread_id"] == posted["message"]["thread_id"]
    assert [d["recipient_id"] for d in reply["message"]["deliveries"]] == ["jan"]
    status, thread = _http(base, "GET", f"/messages?thread_id={posted['message']['thread_id']}",
                           api, board_key=board)
    assert [m["body"] for m in thread["messages"]][-1] == reply_text
    status, human_inbox = _http(base, "GET", "/messages/inbox", api, board_key=board)
    assert reply_text in [d.get("body") for d in human_inbox["deliveries"]]

    # The session's own thread view, as the web panel reads it.
    status, by_session = _http(base, "GET", f"/messages?session_id={alpha['id']}",
                               api, board_key=board)
    assert status == 200, by_session
    assert reply_text in [m["body"] for m in by_session["messages"]]
    status, unknown = _http(base, "GET", f"/messages?session_id={uuid.uuid4()}",
                            api, board_key=board)
    assert (status, unknown["error"]) == (404, "unknown_session"), unknown

    # Status view still reflects the session after the hook runs.
    seen = _sessions_by_id(base, api)
    assert seen[alpha["id"]]["queued_messages"] == 0
    assert seen[alpha["id"]]["state"] == "working"
    assert seen[alpha["id"]]["phase"] == "IMPLEMENT"
    assert seen[alpha["id"]]["handle"] == alpha["handle"]
