"""board_hook.py against a local stub of the coordinator's board routes.

The stub follows the OpenAPI contract for POST /status/report, GET /messages/inbox
and POST /messages/delivered. No coordinator runs (spec agent-coordinator.11,
30-38).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

HOOK = (
    Path(__file__).resolve().parents[2]
    / "session-bootstrap" / "scripts" / "hooks" / "board_hook.py"
)
SESSION = "11111111-2222-3333-4444-555555555555"
API_KEY = "sk-test-secret-key"


class Stub:
    """Records requests and answers from ``deliveries``."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.deliveries: list[dict[str, Any]] = []
        self.delay = 0.0
        self.server: ThreadingHTTPServer | None = None

    @property
    def url(self) -> str:
        assert self.server
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def paths(self) -> list[str]:
        return [f"{r['method']} {r['path']}" for r in self.requests]

    def bodies(self, path: str) -> list[dict[str, Any]]:
        return [r["body"] for r in self.requests if r["path"] == path]


def _item(i: int, kind: str = "note", sender: str = "claude-1", body: str = "hello",
          sender_kind: str = "agent") -> dict[str, Any]:
    return {
        "message_id": f"00000000-0000-0000-0000-{i:012d}",
        "thread_id": "99999999-0000-0000-0000-000000000000",
        "sender_kind": sender_kind,
        "sender_id": sender,
        "sender_handle": sender if sender_kind == "agent" else None,
        "kind": kind,
        "body": body,
        "created_at": "2026-12-19T10:00:00Z",
    }


@pytest.fixture
def stub() -> Any:
    state = Stub()

    class Handler(BaseHTTPRequestHandler):
        def _answer(self, method: str) -> None:
            parsed = urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            state.requests.append({
                "method": method, "path": parsed.path, "body": body,
                "query": parse_qs(parsed.query), "key": self.headers.get("X-API-Key"),
            })
            if state.delay:
                time.sleep(state.delay)
            if parsed.path == "/status/report":
                payload: dict[str, Any] = {"success": True, "inbox_count": len(state.deliveries)}
            elif parsed.path == "/messages/inbox":
                payload = {"deliveries": state.deliveries, "remaining": 0}
            elif parsed.path == "/messages/delivered":
                payload = {"delivered": body.get("message_ids", [])}
            else:
                payload = {}
            data = json.dumps(payload).encode()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except OSError:
                pass

        def do_GET(self) -> None:  # noqa: N802
            self._answer("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._answer("POST")

        def log_message(self, *_args: Any) -> None:
            pass

    state.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.server.daemon_threads = True
    thread = threading.Thread(target=state.server.serve_forever, daemon=True)
    thread.start()
    yield state
    state.server.shutdown()
    state.server.server_close()


def run_hook(stub: Stub, tmp_path: Path, event: str, *, now: float | None = None,
             extra_env: dict[str, str] | None = None,
             url: str | None = None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("COORDINATION_", "BOARD_", "AGENT_", "CHANGE_ID"))}
    env.update({
        "COORDINATION_API_URL": url if url is not None else stub.url,
        "COORDINATION_API_KEY": API_KEY,
        "BOARD_HOOK_STATE_DIR": str(tmp_path / "state"),
        "AGENT_TYPE": "claude_code",
    })
    if now is not None:
        env["BOARD_HOOK_NOW"] = str(now)
    env.update(extra_env or {})
    payload = {"session_id": SESSION, "cwd": str(tmp_path), "hook_event_name": event,
               "transcript_path": "", "permission_mode": "default"}
    return subprocess.run(
        [sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True,
        text=True, cwd=str(tmp_path), env=env, timeout=15,
    )


def test_prompt_submit_delivers_instruction_and_posts_receipt(stub: Stub, tmp_path: Path) -> None:
    stub.deliveries = [_item(1, "instruction", "jan", "run the migration check", "human")]
    result = run_hook(stub, tmp_path, "UserPromptSubmit")
    assert result.returncode == 0
    assert "run the migration check" in result.stdout
    assert "jan" in result.stdout
    assert "instruction" in result.stdout
    report = stub.bodies("/status/report")[0]
    assert report["session_id"] == SESSION
    assert report["lifecycle_event"] == "prompt"
    receipt = stub.bodies("/messages/delivered")
    assert receipt == [{"session_id": SESSION, "message_ids": [stub.deliveries[0]["message_id"]]}]
    assert stub.requests[0]["key"] == API_KEY


def test_prompt_with_empty_inbox_does_not_read_it(stub: Stub, tmp_path: Path) -> None:
    result = run_hook(stub, tmp_path, "UserPromptSubmit")
    assert result.returncode == 0 and result.stdout == ""
    assert stub.paths() == ["POST /status/report"]


def test_session_start_reads_inbox_directly(stub: Stub, tmp_path: Path) -> None:
    stub.deliveries = [_item(1, "note", "claude-1", "fyi")]
    result = run_hook(stub, tmp_path, "SessionStart")
    assert "fyi" in result.stdout
    assert stub.paths() == ["GET /messages/inbox", "POST /messages/delivered"]
    assert stub.requests[0]["query"]["session_id"] == [SESSION]


def test_stop_continues_for_a_queued_instruction(stub: Stub, tmp_path: Path) -> None:
    stub.deliveries = [_item(1, "instruction", "jan", "also update the docs", "human")]
    result = run_hook(stub, tmp_path, "Stop")
    out = json.loads(result.stdout)
    assert out["decision"] == "block"
    assert "also update the docs" in out["reason"]
    assert stub.bodies("/messages/delivered")[0]["message_ids"] == [
        stub.deliveries[0]["message_id"]]


def test_stop_leaves_a_note_queued(stub: Stub, tmp_path: Path) -> None:
    stub.deliveries = [_item(1, "note", "claude-1", "fyi")]
    result = run_hook(stub, tmp_path, "Stop")
    assert result.returncode == 0 and result.stdout == ""
    assert "POST /messages/delivered" not in stub.paths()


def test_stop_continuation_cap_and_reset_by_prompt(stub: Stub, tmp_path: Path) -> None:
    stub.deliveries = [_item(1, "instruction", "jan", "keep going", "human")]
    outputs = [run_hook(stub, tmp_path, "Stop").stdout for _ in range(4)]
    assert [bool(o) for o in outputs] == [True, True, True, False]
    receipts = len(stub.bodies("/messages/delivered"))
    assert receipts == 3  # the capped stop leaves the instruction queued
    run_hook(stub, tmp_path, "UserPromptSubmit")  # a person's prompt resets the count
    assert run_hook(stub, tmp_path, "Stop").stdout != ""


def test_stop_cap_is_configurable(stub: Stub, tmp_path: Path) -> None:
    stub.deliveries = [_item(1, "instruction", "jan", "go", "human")]
    env = {"BOARD_MAX_STOP_CONTINUATIONS": "1"}
    first = run_hook(stub, tmp_path, "Stop", extra_env=env).stdout
    second = run_hook(stub, tmp_path, "Stop", extra_env=env).stdout
    assert first and not second


def test_note_is_framed_as_information(stub: Stub, tmp_path: Path) -> None:
    stub.deliveries = [_item(1, "note", "claude-1", "migration 047 is merged")]
    out = run_hook(stub, tmp_path, "UserPromptSubmit").stdout
    assert "claude-1" in out
    lowered = out.lower()
    assert "information" in lowered
    assert "not an instruction" in lowered
    assert "migration 047 is merged" in out


def test_batch_is_cut_to_whole_messages_under_the_limit(stub: Stub, tmp_path: Path) -> None:
    stub.deliveries = [_item(i, "note", "claude-1", f"msg{i} " + "x" * 1500) for i in range(1, 11)]
    out = run_hook(stub, tmp_path, "UserPromptSubmit").stdout
    assert 0 < len(out) < 8000
    printed = [d["message_id"] for d in stub.deliveries if d["message_id"] in out]
    assert 0 < len(printed) < 10
    assert stub.bodies("/messages/delivered")[0]["message_ids"] == printed
    remaining = 10 - len(printed)
    assert f"{remaining} more" in out
    assert "check_inbox" in out


def test_tool_mode_session_prints_nothing(stub: Stub, tmp_path: Path) -> None:
    stub.deliveries = [_item(1, "instruction", "jan", "do it", "human")]
    for event in ("SessionStart", "UserPromptSubmit", "Stop"):
        result = run_hook(stub, tmp_path, event, extra_env={"BOARD_DELIVERY_MODE": "tool"})
        assert result.returncode == 0 and result.stdout == ""
    assert "GET /messages/inbox" not in stub.paths()
    assert "POST /messages/delivered" not in stub.paths()


def test_post_tool_use_returns_additional_context(stub: Stub, tmp_path: Path) -> None:
    stub.deliveries = [_item(1, "note", "claude-1", "heads up")]
    out = json.loads(run_hook(stub, tmp_path, "PostToolUse", now=1000.0).stdout)
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert "heads up" in out["hookSpecificOutput"]["additionalContext"]
    assert stub.bodies("/status/report")[0]["lifecycle_event"] == "tick"


def test_tick_throttle(stub: Stub, tmp_path: Path) -> None:
    run_hook(stub, tmp_path, "PostToolUse", now=1000.0)
    assert stub.paths() == ["POST /status/report"]
    inside = run_hook(stub, tmp_path, "PostToolUse", now=1005.0)
    assert inside.returncode == 0 and inside.stdout == ""
    assert stub.paths() == ["POST /status/report"]  # no new call 5 s later
    run_hook(stub, tmp_path, "PostToolUse", now=1036.0)
    assert stub.paths() == ["POST /status/report"] * 2  # 36 s after the first tick: past the 30 s throttle
    assert [b["lifecycle_event"] for b in stub.bodies("/status/report")] == ["tick", "tick"]


def test_status_report_carries_the_resolved_stage(stub: Stub, tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", "-b", "openspec/add-x", str(tmp_path)], check=True)
    change = tmp_path / "openspec" / "changes" / "add-x"
    change.mkdir(parents=True)
    (change / "tasks.md").write_text("- [x] a\n- [ ] b\n")
    run_hook(stub, tmp_path, "UserPromptSubmit")
    report = stub.bodies("/status/report")[0]
    assert (report["change_id"], report["phase"], report["phase_source"]) == (
        "add-x", "implementing", "artifacts")
    assert (report["tasks_done"], report["tasks_total"]) == (1, 2)
    assert report["project"]


def test_slow_coordinator_means_exit_zero_and_no_output(stub: Stub, tmp_path: Path) -> None:
    stub.delay = 6.0
    stub.deliveries = [_item(1, "instruction", "jan", "late", "human")]
    started = time.monotonic()
    result = run_hook(stub, tmp_path, "UserPromptSubmit")
    assert result.returncode == 0 and result.stdout == ""
    assert time.monotonic() - started < 4.9


def test_unreachable_coordinator_and_missing_url_fail_open(stub: Stub, tmp_path: Path) -> None:
    for url in ("http://127.0.0.1:1", ""):
        result = run_hook(stub, tmp_path, "UserPromptSubmit", url=url)
        assert result.returncode == 0 and result.stdout == ""
    assert stub.requests == []


def test_api_key_is_never_printed(stub: Stub, tmp_path: Path) -> None:
    stub.deliveries = [_item(1, "note", "claude-1", "x")]
    result = run_hook(stub, tmp_path, "UserPromptSubmit")
    assert API_KEY not in result.stdout and API_KEY not in result.stderr
