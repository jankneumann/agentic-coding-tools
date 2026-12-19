"""Agent discovery service for Agent Coordinator.

Provides agent registration, discovery, heartbeat monitoring,
and dead agent cleanup for multi-agent coordination.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from .audit import get_audit_service
from .config import get_config
from .db import DatabaseClient, get_db

logger = logging.getLogger(__name__)


@dataclass
class AgentInfo:
    """Represents a discovered agent."""

    agent_id: str
    agent_type: str
    session_id: str
    capabilities: list[str] = field(default_factory=list)
    status: str = "active"
    current_task: str | None = None
    last_heartbeat: datetime | None = None
    started_at: datetime | None = None
    delegated_from: str | None = None
    # wire-autopilot-phase-subagents (D-1): the resolved per-phase archetype
    # for the agent's most recent autopilot phase. ``None`` for legacy agents
    # that pre-date the migration or for agents whose phases are state-only.
    phase_archetype: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentInfo":
        def parse_dt(val: Any) -> datetime | None:
            if val is None:
                return None
            if isinstance(val, datetime):
                return val
            return datetime.fromisoformat(str(val).replace("Z", "+00:00"))

        return cls(
            agent_id=data["agent_id"],
            agent_type=data["agent_type"],
            session_id=data["session_id"],
            capabilities=data.get("capabilities", []),
            status=data.get("status", "active"),
            current_task=data.get("current_task"),
            last_heartbeat=parse_dt(data.get("last_heartbeat")),
            started_at=parse_dt(data.get("started_at")),
            delegated_from=data.get("delegated_from"),
            phase_archetype=data.get("phase_archetype"),
        )


@dataclass
class RegisterResult:
    """Result of agent registration."""

    success: bool
    session_id: str | None = None
    handle: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RegisterResult":
        return cls(
            success=data["success"],
            session_id=data.get("session_id"),
            handle=data.get("handle"),
        )


@dataclass
class DiscoverResult:
    """Result of agent discovery."""

    agents: list[AgentInfo]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DiscoverResult":
        agents = [AgentInfo.from_dict(a) for a in data.get("agents", [])]
        return cls(agents=agents)


@dataclass
class HeartbeatResult:
    """Result of a heartbeat update."""

    success: bool
    session_id: str | None = None
    error: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "HeartbeatResult":
        return cls(
            success=data["success"],
            session_id=data.get("session_id"),
            error=data.get("error"),
        )


@dataclass
class CleanupResult:
    """Result of dead agent cleanup."""

    success: bool
    agents_cleaned: int = 0
    locks_released: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CleanupResult":
        return cls(
            success=data["success"],
            agents_cleaned=data.get("agents_cleaned", 0),
            locks_released=data.get("locks_released", 0),
        )


def _reserved_handle_names() -> list[str]:
    """Ids and names a session handle must never equal (D2).

    The human ids and agent names from ``agents.yaml``; the database does not
    hold them, so the service passes them to ``register_agent_session``.
    """
    try:
        from .agents_config import get_agents_config, load_human_principals

        names = {a.name for a in get_agents_config()}
        names.update(h.name for h in load_human_principals())
    except Exception:  # noqa: BLE001 - no registry means nothing is reserved
        logger.debug("Could not load reserved handle names", exc_info=True)
        return []
    return sorted(names)


class DiscoveryService:
    """Service for agent discovery and lifecycle management."""

    def __init__(self, db: DatabaseClient | None = None):
        self._db = db

    @property
    def db(self) -> DatabaseClient:
        if self._db is None:
            self._db = get_db()
        return self._db

    async def register(
        self,
        agent_id: str | None = None,
        agent_type: str | None = None,
        session_id: str | None = None,
        capabilities: list[str] | None = None,
        current_task: str | None = None,
        delegated_from: str | None = None,
        requested_handle: str | None = None,
        project: str | None = None,
        change_id: str | None = None,
        phase: str | None = None,
        phase_source: str | None = None,
        tasks_done: int | None = None,
        tasks_total: int | None = None,
        work_package: str | None = None,
        delivery_mode: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> RegisterResult:
        """Register an agent session for discovery.

        Args:
            agent_id: Agent identifier (default: from config)
            agent_type: Type of agent (default: from config)
            session_id: Session identifier (default: from config)
            capabilities: List of agent capabilities
            current_task: Description of current task
            delegated_from: Agent ID that delegated authority to this agent
            requested_handle: Handle the session would like (D2); ignored when
                taken, reserved or malformed
            project, change_id, phase, phase_source, tasks_done, tasks_total,
            work_package, delivery_mode: Optional board fields (D3)
            metadata: Host, working directory and branch; shown only

        Returns:
            RegisterResult with session_id and handle
        """
        config = get_config()

        result = await self.db.rpc(
            "register_agent_session",
            {
                "p_agent_id": agent_id or config.agent.agent_id,
                "p_agent_type": agent_type or config.agent.agent_type,
                "p_session_id": session_id or config.agent.session_id,
                "p_capabilities": capabilities or [],
                "p_current_task": current_task,
                "p_delegated_from": delegated_from,
                "p_requested_handle": requested_handle,
                "p_reserved_handles": _reserved_handle_names(),
                "p_project": project,
                "p_change_id": change_id,
                "p_phase": phase,
                "p_phase_source": phase_source,
                "p_tasks_done": tasks_done,
                "p_tasks_total": tasks_total,
                "p_work_package": work_package,
                "p_delivery_mode": delivery_mode,
                "p_metadata": metadata,
            },
        )

        reg_result = RegisterResult.from_dict(result)

        try:
            await get_audit_service().log_operation(
                agent_id=agent_id or config.agent.agent_id,
                agent_type=agent_type or config.agent.agent_type,
                operation="register_agent",
                parameters={"capabilities": capabilities or []},
                success=reg_result.success,
            )
        except Exception:
            logger.warning("Audit log failed for register_agent", exc_info=True)

        return reg_result

    async def discover(
        self,
        capability: str | None = None,
        status: str | None = None,
    ) -> DiscoverResult:
        """Discover active agents with optional filtering.

        Args:
            capability: Filter by capability (e.g., 'coding', 'review')
            status: Filter by status ('active', 'idle', 'disconnected')

        Returns:
            DiscoverResult with list of matching agents
        """
        result = await self.db.rpc(
            "discover_agents",
            {
                "p_capability": capability,
                "p_status": status,
            },
        )

        return DiscoverResult.from_dict(result)

    async def heartbeat(
        self,
        session_id: str | None = None,
        agent_id: str | None = None,
        phase_archetype: str | None = None,
    ) -> HeartbeatResult:
        """Send a heartbeat to indicate the agent is still alive.

        Args:
            session_id: Session to heartbeat (takes priority if set).
            agent_id: Agent whose most recent active session should be
                heartbeated.  Ignored when *session_id* is provided.
                Falls back to the coordinator's own config when both are None.
            phase_archetype: Optional resolved archetype name
                (``architect | reviewer | implementer | analyst | runner |
                gatekeeper``) for the agent's current autopilot phase. When provided, the
                value is forwarded to the ``agent_heartbeat`` RPC and persisted
                via ``COALESCE``-on-the-SQL-side, so passing ``None`` does
                NOT clear an existing value (wire-autopilot-phase-subagents,
                deferred D-1).

        Returns:
            HeartbeatResult indicating success
        """
        config = get_config()
        resolved_session_id = session_id

        # Resolve agent_id → session_id via DB lookup
        if resolved_session_id is None and agent_id is not None:
            try:
                rows = await self.db.query(
                    "agent_sessions",
                    query_params=(
                        f"agent_id=eq.{agent_id}"
                        "&status=eq.active"
                        "&order=last_heartbeat.desc"
                        "&limit=1"
                    ),
                    select="id",
                )
                if rows:
                    resolved_session_id = str(rows[0]["id"])
            except Exception:
                pass  # Fall through to config default

        rpc_params: dict[str, Any] = {
            "p_session_id": resolved_session_id or config.agent.session_id,
        }
        if phase_archetype is not None:
            rpc_params["p_phase_archetype"] = phase_archetype

        try:
            result = await self.db.rpc("agent_heartbeat", rpc_params)
        except Exception:
            return HeartbeatResult(success=False, error="database_unavailable")

        return HeartbeatResult.from_dict(result)

    async def record_status(
        self, session_id: str, agent_id: str, fields: dict[str, Any]
    ) -> str:
        """Store a status report on one session row (design D3).

        Returns ``"missing"`` when there is no such session and ``"forbidden"``
        when it was registered under a different agent_id; nothing is stored
        in either case. Otherwise stores *fields* (unsent fields are simply
        absent, so stored values are kept), refreshes ``last_report_at``, sets
        ``ended_at`` for ``last_event == "end"``, and returns ``"ok"``.
        """
        rows = await self.db.query(
            "agent_sessions",
            query_params=f"id=eq.{session_id}&limit=1",
            select="id,agent_id",
        )
        if not rows:
            return "missing"
        if rows[0]["agent_id"] != agent_id:
            return "forbidden"
        now = datetime.now(UTC)
        data = dict(fields)
        data["last_report_at"] = now
        if data.get("last_event") == "end":
            data["ended_at"] = now
        await self.db.update("agent_sessions", {"id": session_id}, data, return_data=False)
        return "ok"

    async def cleanup_dead_agents(
        self,
        stale_threshold_minutes: int = 15,
    ) -> CleanupResult:
        """Clean up dead agents and release their locks.

        Args:
            stale_threshold_minutes: Minutes before an agent is considered dead

        Returns:
            CleanupResult with counts of cleaned agents and released locks
        """
        result = await self.db.rpc(
            "cleanup_dead_agents",
            {
                # timedelta: asyncpg binds INTERVAL only from timedelta (#634).
                "p_stale_threshold": timedelta(minutes=stale_threshold_minutes),
            },
        )

        cleanup_result = CleanupResult.from_dict(result)

        try:
            await get_audit_service().log_operation(
                operation="cleanup_dead_agents",
                parameters={
                    "stale_threshold_minutes": stale_threshold_minutes
                },
                result={
                    "agents_cleaned": cleanup_result.agents_cleaned,
                    "locks_released": cleanup_result.locks_released,
                },
                success=cleanup_result.success,
            )
        except Exception:
            logger.warning("Audit log failed for cleanup_dead_agents", exc_info=True)

        return cleanup_result


# Global service instance
_discovery_service: DiscoveryService | None = None


def get_discovery_service() -> DiscoveryService:
    """Get the global discovery service instance."""
    global _discovery_service
    if _discovery_service is None:
        _discovery_service = DiscoveryService()
    return _discovery_service
