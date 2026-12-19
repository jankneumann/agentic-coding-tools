"""Board commands for ``coordination-cli`` (add-coordinator-message-board D13).

These talk to the coordinator over HTTP (``COORDINATION_API_URL`` and
``COORDINATION_API_KEY``), so they work from any machine, not only one with
database access.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import UTC, datetime
from typing import Any

import httpx

_COLUMNS = ("HANDLE", "PROJECT", "CHANGE", "STAGE", "STATE", "AGE")


def _error(msg: str) -> int:
    print(f"error: {msg}", file=sys.stderr)
    return 1


def _age(iso: str | None, now: datetime) -> str:
    if not iso:
        return "-"
    seconds = max(0, int((now - datetime.fromisoformat(iso)).total_seconds()))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


def _stage(session: dict[str, Any]) -> str:
    phase = session.get("phase") or "-"
    total = session.get("tasks_total")
    if total:
        return f"{phase} {session.get('tasks_done') or 0}/{total}"
    return str(phase)


def render(payload: dict[str, Any]) -> str:
    """One table row per session."""
    now = datetime.now(UTC)
    rows: list[tuple[str, ...]] = []
    for project in payload.get("projects", []):
        for effort in project.get("efforts", []):
            for s in effort.get("sessions", []):
                rows.append(
                    (
                        str(s.get("handle") or "-"),
                        str(project.get("project") or "-"),
                        str(effort.get("change_id") or "-"),
                        _stage(s),
                        str(s.get("state") or "-"),
                        _age(s.get("last_report_at"), now),
                    )
                )
    table = [_COLUMNS, *rows]
    widths = [max(len(r[i]) for r in table) for i in range(len(_COLUMNS))]
    lines = ("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)) for r in table)
    return "\n".join(line.rstrip() for line in lines)


def _fetch(base_url: str, api_key: str) -> dict[str, Any]:
    response = httpx.get(
        f"{base_url}/status/agents",
        headers={"X-API-Key": api_key},
        timeout=10.0,
    )
    response.raise_for_status()
    payload: dict[str, Any] = response.json()
    return payload


def cmd_agents(args: argparse.Namespace) -> int:
    base_url = os.environ.get("COORDINATION_API_URL", "").rstrip("/")
    if not base_url:
        return _error("COORDINATION_API_URL is not set")
    api_key = os.environ.get("COORDINATION_API_KEY", "")
    try:
        while True:
            table = render(_fetch(base_url, api_key))
            if args.watch:
                print("\033[2J\033[H", end="")
            print(table, flush=True)
            if not args.watch:
                return 0
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0
    except httpx.HTTPStatusError as exc:
        return _error(f"{base_url} refused the request (HTTP {exc.response.status_code})")
    except httpx.HTTPError as exc:
        return _error(f"coordinator at {base_url} is unreachable ({type(exc).__name__})")


def register_board_commands(subs: Any) -> None:
    """Add the board subcommands to the top-level subparsers."""
    p = subs.add_parser("agents", help="Show agent sessions grouped by project and change")
    p.add_argument("--watch", action="store_true", help="Redraw until interrupted")
    p.add_argument("--interval", type=float, default=5.0, help="Seconds between redraws")
    p.set_defaults(func=cmd_agents)
