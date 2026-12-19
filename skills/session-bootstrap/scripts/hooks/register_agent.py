#!/usr/bin/env python3
"""Register agent session on Claude Code session start.

This script is called by Claude Code's SessionStart lifecycle hook.
It registers the agent with the coordination system via the HTTP API
and loads the most recent handoff document for context continuity.

Uses only stdlib (urllib) — no third-party dependencies required.

Usage:
    python agent-coordinator/scripts/register_agent.py

Environment variables:
    COORDINATION_API_URL: Coordinator HTTP API URL (optional; skips if unset)
    COORDINATION_API_KEY: API key for X-API-Key header
    AGENT_ID: Optional legacy agent identifier; API-key identity wins when bound
    AGENT_TYPE: Optional legacy agent type; API-key identity wins when bound
    SESSION_ID: Session identifier when the hook payload has none (optional)
    COORDINATOR_AGENT_HANDLE: Handle to request (optional)
    BOARD_DELIVERY_MODE: hook or tool (optional; codex defaults to tool)
"""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import sys
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

PREFIX = "[register_agent]"


_BOARD_STATUS: object = None


def _board_status() -> object | None:
    """Load board_status.py from beside this script, else from the skill's hook directory.

    Returns None when it cannot be loaded; the board fields are then left out and
    the script behaves as it did before the message board."""
    global _BOARD_STATUS
    if _BOARD_STATUS is None:
        here = Path(__file__).resolve().parent
        skill_hooks = here.parents[1] / "skills" / "session-bootstrap" / "scripts" / "hooks"
        _BOARD_STATUS = False
        for directory in (here, skill_hooks):
            path = directory / "board_status.py"
            if not path.is_file():
                continue
            try:
                spec = importlib.util.spec_from_file_location("board_status_for_lifecycle", path)
                module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
                spec.loader.exec_module(module)  # type: ignore[union-attr]
                _BOARD_STATUS = module
                break
            except Exception:  # noqa: BLE001 - never block a session
                continue
    return _BOARD_STATUS or None


def _hook_payload() -> dict:
    """The JSON Claude Code writes to a hook's stdin, or {} when unavailable."""
    board = _board_status()
    return board.read_hook_payload() if board else {}  # type: ignore[attr-defined]


def _coordinator_url() -> str | None:
    """Resolve coordinator base URL from environment. Returns None when unset."""
    url = os.environ.get("COORDINATION_API_URL")
    return url.rstrip("/") if url else None


def _api_headers() -> dict[str, str]:
    """Build HTTP headers including API key if available.

    The User-Agent header is set to bypass Cloudflare bot filtering on
    proxied hostnames — see docs/cloudflare-setup.md section 6.
    """
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "agentic-coding-tools/0.1",
    }
    api_key = os.environ.get("COORDINATION_API_KEY", "")
    if api_key:
        headers["X-API-Key"] = api_key
    # Behind Cloudflare Access the edge refuses requests without the service token.
    cf_id = os.environ.get("CF_ACCESS_CLIENT_ID", "").strip()
    cf_secret = os.environ.get("CF_ACCESS_CLIENT_SECRET", "").strip()
    if cf_id and cf_secret:
        headers["CF-Access-Client-Id"] = cf_id
        headers["CF-Access-Client-Secret"] = cf_secret
    return headers


def _post(base_url: str, path: str, payload: dict) -> dict | None:
    """POST JSON to coordinator endpoint. Returns parsed response or None."""
    url = f"{base_url}{path}"
    data = json.dumps(payload).encode()
    req = Request(url, data=data, headers=_api_headers(), method="POST")
    try:
        with urlopen(req, timeout=5.0) as resp:
            return json.loads(resp.read())
    except (URLError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"{PREFIX} HTTP request failed ({path}): {exc}", file=sys.stderr)
        return None


def main() -> None:
    base_url = _coordinator_url()
    if not base_url:
        print(f"{PREFIX} No coordinator URL configured, skipping", file=sys.stderr)
        return

    payload = _hook_payload()
    board = _board_status()
    agent_id = os.environ.get("AGENT_ID", "")
    agent_type = os.environ.get("AGENT_TYPE", "")
    session_id = payload.get("session_id") or os.environ.get("SESSION_ID", "")
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None

    # Register the session with its board fields (project, change, stage) and
    # receive its handle. The coordinator's API key decides the identity;
    # AGENT_ID/AGENT_TYPE are legacy hints.
    stage = board.resolve_stage(cwd) if board else {}  # type: ignore[attr-defined]
    delivery_mode = board.delivery_mode() if board else "hook"  # type: ignore[attr-defined]
    result = _post(base_url, "/discovery/register", {
        "agent_id": agent_id or None,
        "agent_type": agent_type or None,
        "session_id": session_id or None,
        "project": stage.get("project"),
        "change_id": stage.get("change_id") or None,
        "phase": stage.get("phase") or None,
        "phase_source": stage.get("phase_source"),
        "tasks_done": stage.get("tasks_done"),
        "tasks_total": stage.get("tasks_total"),
        "delivery_mode": delivery_mode,
        "requested_handle": os.environ.get("COORDINATOR_AGENT_HANDLE") or None,
        "metadata": {
            "host": socket.gethostname(),
            "cwd": cwd or os.getcwd(),
            "branch": stage.get("branch", ""),
        },
    })

    if result:
        handle = result.get("handle")
        suffix = f"; your board handle is {handle}" if handle else ""
        print(f"{PREFIX} Registered session{suffix}")
        if delivery_mode == "tool":
            print(
                f"{PREFIX} Board messages reach you only through the check_inbox tool: "
                "call it at the start of each turn."
            )
    else:
        print(f"{PREFIX} Registration failed (coordinator may be unreachable)", file=sys.stderr)
        # A coordinator that predates the board still records the session start.
        _post(base_url, "/status/report", {
            "agent_id": agent_id,
            "change_id": "",
            "phase": "SESSION_START",
            "message": "Session started",
            "needs_human": False,
            "event_type": "status.phase_transition",
            "metadata": {
                "agent_type": agent_type,
                "session_id": session_id,
                "event": "session.started",
            },
        })

    # Load most recent handoff for context continuity.
    # Pass agent_name=None to read the most recent handoff regardless of
    # which agent wrote it — avoids identity mismatch between AGENT_ID
    # env var and the API key's bound identity on the server.
    handoff_result = _post(base_url, "/handoffs/read", {
        "agent_name": None,
        "limit": 1,
    })

    if handoff_result and handoff_result.get("handoffs"):
        h = handoff_result["handoffs"][0]
        summary = h.get("summary", "")[:80]
        print(f"{PREFIX} Previous handoff loaded: {summary}")
        next_steps = h.get("next_steps") or []
        if next_steps:
            print(f"{PREFIX} Next steps from previous session:")
            for step in next_steps:
                print(f"  - {step}")
    else:
        print(f"{PREFIX} No previous handoff found (first session)")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Must never block Claude Code startup
        pass
