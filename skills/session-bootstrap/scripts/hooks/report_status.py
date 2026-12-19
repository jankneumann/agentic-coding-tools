#!/usr/bin/env python3
"""Report agent status on Claude Code Stop/SubagentStop events.

This script is called by Claude Code's Stop and SubagentStop lifecycle hooks.
It reads loop-state.json from the current directory if it exists, compares
against a status cache to avoid duplicate reports, and calls POST /status/report
on the coordinator HTTP API.

Uses only stdlib (urllib) — no third-party dependencies required.

Usage:
    python agent-coordinator/scripts/report_status.py [--subagent]

Environment variables:
    AGENT_ID: Optional legacy agent identifier; API-key identity wins when bound
    AGENT_TYPE: Optional legacy agent type; API-key identity wins when bound
    CHANGE_ID: Fallback change_id if loop-state.json is missing
    COORDINATION_API_URL: Coordinator HTTP API URL (optional; skips if unset)
    COORDINATION_API_KEY: API key for auth header
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen


_BOARD_STATUS = None


def _board_status():
    """Load board_status.py from beside this script; None when it cannot be loaded."""
    global _BOARD_STATUS
    if _BOARD_STATUS is None:
        _BOARD_STATUS = False
        try:
            spec = importlib.util.spec_from_file_location(
                "board_status", Path(__file__).resolve().parent / "board_status.py"
            )
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _BOARD_STATUS = mod
        except Exception:
            pass
    return _BOARD_STATUS or None


def _coordinator_url() -> str | None:
    """Resolve coordinator base URL from environment. Returns None when unset."""
    url = os.environ.get("COORDINATION_API_URL")
    return url.rstrip("/") if url else None


def _read_loop_state() -> dict:
    """Read loop-state.json from the current directory. Returns {} on failure."""
    path = Path.cwd() / "loop-state.json"
    if not path.exists():
        print(
            f"report_status: loop-state.json not found at {path}, using phase=UNKNOWN",
            file=sys.stderr,
        )
        return {}
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        print(
            f"report_status: invalid JSON in {path}: {exc}, using phase=UNKNOWN",
            file=sys.stderr,
        )
        return {}
    except OSError as exc:
        print(
            f"report_status: cannot read {path}: {exc}, using phase=UNKNOWN",
            file=sys.stderr,
        )
        return {}


def _read_status_cache() -> dict:
    """Read .status-cache.json from the current directory."""
    path = Path.cwd() / ".status-cache.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return {}


def _write_status_cache(data: dict) -> None:
    """Write .status-cache.json to the current directory."""
    path = Path.cwd() / ".status-cache.json"
    try:
        path.write_text(json.dumps(data, indent=2) + "\n")
    except OSError:
        pass


def main() -> None:
    is_subagent = "--subagent" in sys.argv

    agent_id = os.environ.get("AGENT_ID", "")
    agent_type = os.environ.get("AGENT_TYPE", "")
    base_url = _coordinator_url()
    if not base_url:
        print(
            "report_status: COORDINATION_API_URL not set, skipping",
            file=sys.stderr,
        )
        return

    api_key = os.environ.get("COORDINATION_API_KEY", "")

    # Read loop state
    loop_state = _read_loop_state()
    phase = loop_state.get("current_phase", "UNKNOWN")
    change_id = loop_state.get("change_id") or os.environ.get("CHANGE_ID", "unknown")
    findings_trend = loop_state.get("findings_trend", [])

    # Build message
    if findings_trend:
        message = f"Findings trend: {findings_trend[-3:]}"
    else:
        message = "Phase transition"

    needs_human = phase == "ESCALATE"
    event_type = "status.escalated" if needs_human else "status.phase_transition"

    # Message board: with a session id the report also carries the resolved
    # stage and always goes out, so the coordinator sees the session is alive.
    hook_payload: dict = {}
    board = _board_status()
    if board is not None:
        hook_payload = board.read_hook_payload()
    session_id = hook_payload.get("session_id") or os.environ.get("SESSION_ID", "")
    cache = _read_status_cache()
    board_fields: dict = {}
    if session_id and board is not None:
        stage = board.resolve_stage(
            hook_payload.get("cwd") if isinstance(hook_payload.get("cwd"), str) else None
        )
        phase = stage.get("phase") or ""
        change_id = stage.get("change_id") or ""
        changed = cache.get("last_phase") != phase or cache.get("change_id") != change_id
        if not changed:
            event_type = "status.heartbeat"
        board_fields = {
            "session_id": session_id,
            "lifecycle_event": "subagent_stop" if is_subagent else "stop",
            "project": stage.get("project"),
            "phase_source": stage.get("phase_source"),
            "tasks_done": stage.get("tasks_done"),
            "tasks_total": stage.get("tasks_total"),
        }

    # Check cache to avoid duplicate reports
    if not session_id and cache.get("last_phase") == phase and cache.get("change_id") == change_id:
        # Same phase, skip duplicate report
        return

    # Build request payload
    payload = {
        "agent_id": agent_id,
        "change_id": change_id,
        "phase": phase,
        "message": message,
        "needs_human": needs_human,
        "event_type": event_type,
        "metadata": {
            "is_subagent": is_subagent,
            "agent_type": agent_type,
        },
    }

    payload.update(board_fields)

    # Send report via stdlib urllib
    url = f"{base_url}/status/report"
    data = json.dumps(payload).encode()
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "agentic-coding-tools/0.1",
    }
    if api_key:
        headers["X-API-Key"] = api_key
    # Behind Cloudflare Access the edge refuses requests without the service token.
    cf_id = os.environ.get("CF_ACCESS_CLIENT_ID", "").strip()
    cf_secret = os.environ.get("CF_ACCESS_CLIENT_SECRET", "").strip()
    if cf_id and cf_secret:
        headers["CF-Access-Client-Id"] = cf_id
        headers["CF-Access-Client-Secret"] = cf_secret

    req = Request(url, data=data, headers=headers, method="POST")
    try:
        with urlopen(req, timeout=2.0) as resp:
            if resp.status < 300:
                _write_status_cache({"last_phase": phase, "change_id": change_id})
    except URLError as exc:
        # HTTPError (subclass of URLError) carries a status code
        if hasattr(exc, "code") and exc.code == 422:  # type: ignore[attr-defined]
            # Validation error will never recover; cache to prevent infinite retries
            _write_status_cache({"last_phase": phase, "change_id": change_id})
    except (OSError, ValueError):
        # Must not block Claude Code — swallow all errors
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Top-level guard: never block Claude Code
        pass
