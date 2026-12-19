#!/usr/bin/env python3
"""Deregister agent session on Claude Code session end.

This script is called by Claude Code's SessionEnd lifecycle hook.
It reports session end to the coordinator and writes a final handoff
document for the next session to pick up.

Uses only stdlib (urllib) — no third-party dependencies required.

The hook releases every lock owned by the authenticated coordinator principal
before reporting session end. Cleanup is best effort and never blocks shutdown.

Usage:
    python agent-coordinator/scripts/deregister_agent.py

Environment variables:
    COORDINATION_API_URL: Coordinator HTTP API URL (optional; skips if unset)
    COORDINATION_API_KEY: API key for X-API-Key header
    AGENT_ID: Optional legacy agent identifier; API-key identity wins when bound
    AGENT_TYPE: Optional legacy agent type; API-key identity wins when bound
    SESSION_ID: Session identifier (optional)
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

PREFIX = "[deregister_agent]"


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

    agent_id = os.environ.get("AGENT_ID", "")
    agent_type = os.environ.get("AGENT_TYPE", "")
    session_id = _hook_payload().get("session_id") or os.environ.get("SESSION_ID", "")

    # Write a final handoff document.
    # Use empty agent_id/agent_type to let server resolve from API key,
    # avoiding 403 when AGENT_ID doesn't match the key's bound identity.
    handoff_result = _post(base_url, "/handoffs/write", {
        "agent_id": "",
        "agent_type": "",
        "session_id": session_id or None,
        "summary": "Session ended.",
    })

    if handoff_result and handoff_result.get("success"):
        handoff_id = handoff_result.get("handoff_id", "?")
        print(f"{PREFIX} Final handoff written: {handoff_id}")
    elif handoff_result and handoff_result.get("error"):
        print(f"{PREFIX} Handoff write failed: {handoff_result['error']}", file=sys.stderr)
    else:
        print(f"{PREFIX} Handoff write failed", file=sys.stderr)

    # Match the identity used by legacy unbound-key lock acquisition. Bound
    # keys still enforce their authenticated identity at the API boundary.
    lock_result = _post(base_url, "/locks/release-by-agent", {"agent_id": agent_id})
    if lock_result is not None and "released_count" in lock_result:
        released_count = lock_result.get("released_count")
        print(f"{PREFIX} Released {released_count} session lock(s)")
    else:
        print(f"{PREFIX} Lock release failed", file=sys.stderr)

    # Report session end (triggers heartbeat on the coordinator)
    result = _post(base_url, "/status/report", {
        "agent_id": agent_id,
        "session_id": session_id or None,
        "lifecycle_event": "end",
        "change_id": "",
        "phase": "SESSION_END",
        "message": "Session ended",
        "needs_human": False,
        "event_type": "status.phase_transition",
        "metadata": {
            "agent_type": agent_type,
            "session_id": session_id,
            "event": "session.ended",
        },
    })

    if result:
        print(f"{PREFIX} Deregistered session")
    else:
        print(f"{PREFIX} Deregistration failed (coordinator may be unreachable)", file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Must never block Claude Code shutdown
        pass
