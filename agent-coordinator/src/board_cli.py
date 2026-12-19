"""Board commands for ``coordination-cli`` (add-coordinator-message-board D13).

These talk to the coordinator over HTTP (``COORDINATION_API_URL`` and
``COORDINATION_API_KEY``), so they work from any machine, not only one with
database access.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import stat
import sys
import time
import uuid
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


# ---------------------------------------------------------------- messages


DEFAULT_KEY_FILE = "~/.config/coordination-cli/board-key"


class CliError(Exception):
    """A one-line failure shown to the person at the terminal."""


def _board_key(path_arg: str | None) -> str:
    """Read the board key from a file. Never from an environment value.

    The file must not be readable by group or others, so a key kept next to
    other people's processes is not silently exposed.
    """
    path = path_arg or os.environ.get("COORDINATION_BOARD_KEY_FILE") or DEFAULT_KEY_FILE
    resolved = os.path.expanduser(path)
    try:
        mode = stat.S_IMODE(os.stat(resolved).st_mode)
    except OSError:
        raise CliError(
            f"no board key file at {path}; pass --board-key-file or create it "
            "(`coordination-cli board-key new --human <id>`)"
        ) from None
    if mode & 0o077:
        raise CliError(f"{path} is readable by others (mode {mode:o}); run: chmod 600 {path}")
    try:
        with open(resolved, encoding="utf-8") as handle:
            key = handle.read().strip()
    except OSError:
        raise CliError(f"cannot read board key file {path}") from None
    if not key:
        raise CliError(f"board key file {path} is empty")
    return key


def _call(
    method: str, path: str, args: argparse.Namespace, *, body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    base_url = os.environ.get("COORDINATION_API_URL", "").rstrip("/")
    if not base_url:
        raise CliError("COORDINATION_API_URL is not set")
    headers = {
        "X-API-Key": os.environ.get("COORDINATION_API_KEY", ""),
        "X-Board-Key": _board_key(getattr(args, "board_key_file", None)),
    }
    try:
        response = httpx.request(
            method, f"{base_url}{path}", headers=headers, json=body, params=params, timeout=10.0
        )
    except httpx.HTTPError as exc:
        raise CliError(f"coordinator at {base_url} is unreachable ({type(exc).__name__})") from None
    if response.status_code >= 400:
        try:
            data = response.json()
        except ValueError:
            data = {}
        error = data.get("error") if isinstance(data, dict) else None
        detail = f"HTTP {response.status_code}" + (f" {error}" if error else "")
        if isinstance(data, dict) and error == "unknown_recipient":
            detail += (
                f": unknown {', '.join(data.get('unknown', []))}; "
                f"did you mean {', '.join(data.get('suggestions', [])) or 'none'}?"
            )
        raise CliError(f"{base_url} refused the request ({detail})")
    result: dict[str, Any] = response.json()
    return result


def _post(args: argparse.Namespace, body: str, reply_to: str | None) -> int:
    payload: dict[str, Any] = {
        "body": body,
        "request_id": args.request_id or f"cli-{uuid.uuid4()}",
        "source": "cli",
    }
    if reply_to:
        payload["reply_to"] = reply_to
    if getattr(args, "to", None):
        payload["to"] = args.to
    result = _call("POST", "/messages", args, body=payload)
    message = result.get("message", {})
    note = " (duplicate)" if result.get("duplicate") else ""
    print(f"sent {message.get('id', '?')}{note}")
    return 0


def cmd_msg_send(args: argparse.Namespace) -> int:
    return _post(args, args.body, None)


def cmd_msg_reply(args: argparse.Namespace) -> int:
    return _post(args, args.body, args.message_id)


def cmd_msg_inbox(args: argparse.Namespace) -> int:
    params: dict[str, Any] = {"limit": args.limit}
    if args.session_id:
        params["session_id"] = args.session_id
    inbox = _call("GET", "/messages/inbox", args, params=params)
    items = inbox.get("deliveries", [])
    if not items:
        print("no queued messages")
        return 0
    for item in items:
        who = item.get("sender_handle") or item.get("sender_id") or "?"
        print(f"{item['message_id']}  {item.get('kind', '-')}  {who}  {item.get('body', '')}")
    if inbox.get("remaining"):
        print(f"... {inbox['remaining']} more")
    return 0


def _declared_humans() -> list[str]:
    from .agents_config import load_human_principals

    return [h.name for h in load_human_principals()]


def cmd_board_key_new(args: argparse.Namespace) -> int:
    """Mint a board key for a declared person. The key is shown once."""
    from .agents_config import hash_board_key

    humans = _declared_humans()
    if args.human not in humans:
        return _error(f"{args.human} is not declared under humans: in agents.yaml")
    key = secrets.token_urlsafe(32)
    digest = hash_board_key(key)
    print(f"board key: {key}")
    print("Save it to a file only you can read (chmod 600). It is not shown again.")
    print(f"hash: {digest}")
    print("Add the hash to the coordinator's configuration:")
    print(f"COORDINATION_BOARD_KEYS={json.dumps({args.human: digest})}")
    return 0


def _guarded(func: Any) -> Any:
    def run(args: argparse.Namespace) -> int:
        try:
            result: int = func(args)
            return result
        except CliError as exc:
            return _error(str(exc))

    return run


def register_board_commands(subs: Any) -> None:
    """Add the board subcommands to the top-level subparsers."""
    p = subs.add_parser("agents", help="Show agent sessions grouped by project and change")
    p.add_argument("--watch", action="store_true", help="Redraw until interrupted")
    p.add_argument("--interval", type=float, default=5.0, help="Seconds between redraws")
    p.set_defaults(func=cmd_agents)

    msg = subs.add_parser("msg", help="Send and read board messages as a person")
    msg_subs = msg.add_subparsers(dest="msg_command", required=True)

    def common(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--board-key-file", help="File holding your board key (mode 600)")
        parser.add_argument("--request-id", help="Reuse to make a retry safe")

    p = msg_subs.add_parser("send", help="Post a message; start with @handle to address a session")
    p.add_argument("body")
    p.add_argument("--to", action="append", help="Recipient handle (repeatable)")
    common(p)
    p.set_defaults(func=_guarded(cmd_msg_send))

    p = msg_subs.add_parser("reply", help="Reply to a message")
    p.add_argument("message_id")
    p.add_argument("body")
    common(p)
    p.set_defaults(func=_guarded(cmd_msg_reply))

    p = msg_subs.add_parser("inbox", help="Show messages waiting for you")
    p.add_argument("--session-id", help="Read a session's inbox instead of your own")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--board-key-file", help="File holding your board key (mode 600)")
    p.set_defaults(func=_guarded(cmd_msg_inbox))

    bk = subs.add_parser("board-key", help="Manage board keys")
    bk_subs = bk.add_subparsers(dest="board_key_command", required=True)
    p = bk_subs.add_parser("new", help="Mint a board key for a person declared in agents.yaml")
    p.add_argument("--human", required=True, help="Person's id under humans:")
    p.set_defaults(func=cmd_board_key_new)
