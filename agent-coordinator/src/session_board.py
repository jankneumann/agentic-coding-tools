"""Session status board read model (add-coordinator-message-board D4, D11).

Reads ``agent_sessions`` and returns live sessions plus those that ended in the
last 24 hours, grouped by project then change, each with a derived state.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from .config import get_config
from .db import get_db

ENDED_VISIBLE_FOR = timedelta(hours=24)
_MID_TURN = {"prompt", "tick", "subagent_stop"}


def derive_state(
    *,
    last_event: str | None,
    last_report_at: datetime | None,
    ended_at: datetime | None,
    now: datetime,
    working_limit: float,
    waiting_limit: float,
) -> str:
    """Derive ``ended | stale | working | waiting`` for one session (D4)."""
    if ended_at is not None or last_event == "end":
        return "ended"
    if last_report_at is None:
        return "stale"
    age = (now - last_report_at).total_seconds()
    if last_event in _MID_TURN:
        return "working" if age <= working_limit else "stale"
    return "waiting" if age <= waiting_limit else "stale"


async def fetch_sessions() -> list[dict[str, Any]]:
    """Live sessions plus sessions that ended within the last 24 hours."""
    db = get_db()
    since = (datetime.now(UTC) - ENDED_VISIBLE_FOR).isoformat()
    live = await db.query("agent_sessions", query_params="ended_at=is.null")
    recent = await db.query("agent_sessions", query_params=f"ended_at=gte.{since}")
    return [dict(r) for r in live] + [dict(r) for r in recent]


async def fetch_queued_counts() -> dict[str, int]:
    """Queued deliveries per session id, in one query. Empty while messaging is off."""
    if not get_config().board.messaging_enabled:
        return {}
    rows = await get_db().query(
        "agent_message_deliveries",
        query_params="recipient_kind=eq.session&state=eq.queued",
        select="recipient_id",
    )
    counts: dict[str, int] = {}
    for row in rows:
        key = str(row["recipient_id"])
        counts[key] = counts.get(key, 0) + 1
    return counts


def _iso(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else value


def _session_view(
    row: dict[str, Any], now: datetime, working: int, waiting: int, queued: int = 0
) -> dict[str, Any]:
    last_report_at = row.get("last_report_at")
    return {
        "session_id": str(row["id"]),
        "handle": row.get("handle"),
        "agent_id": row["agent_id"],
        "agent_type": row["agent_type"],
        "phase": row.get("phase"),
        "phase_source": row.get("phase_source"),
        "phase_archetype": row.get("phase_archetype"),
        "tasks_done": row.get("tasks_done"),
        "tasks_total": row.get("tasks_total"),
        "work_package": row.get("work_package"),
        "status_message": row.get("status_message"),
        "needs_human": bool(row.get("needs_human")),
        "last_event": row.get("last_event"),
        "last_report_at": _iso(last_report_at),
        "delivery_mode": row.get("delivery_mode"),
        "queued_messages": queued,
        "state": derive_state(
            last_event=row.get("last_event"),
            last_report_at=last_report_at,
            ended_at=row.get("ended_at"),
            now=now,
            working_limit=working,
            waiting_limit=waiting,
        ),
        "metadata": row.get("metadata") or {},
    }


async def build_agent_status() -> dict[str, Any]:
    """Grouped read model for ``GET /status/agents``."""
    now = datetime.now(UTC)
    board = get_config().board
    projects: dict[str | None, dict[str | None, list[dict[str, Any]]]] = {}
    queued = await fetch_queued_counts()
    for row in await fetch_sessions():
        view = _session_view(
            row,
            now,
            board.stale_working_seconds,
            board.stale_waiting_seconds,
            queued.get(str(row["id"]), 0),
        )
        efforts = projects.setdefault(row.get("project"), {})
        efforts.setdefault(row.get("change_id"), []).append(view)
    return {
        "generated_at": now.isoformat(),
        "projects": [
            {
                "project": project,
                "efforts": [
                    {"change_id": change_id, "sessions": sessions}
                    for change_id, sessions in efforts.items()
                ],
            }
            for project, efforts in projects.items()
        ],
    }
