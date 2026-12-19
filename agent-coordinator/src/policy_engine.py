"""Policy engine for Agent Coordinator.

Provides a unified authorization interface with two backends:
- NativePolicyEngine: delegates to ProfilesService + NetworkPolicyService
- CedarPolicyEngine: uses cedarpy for Cedar-based authorization

Selected via POLICY_ENGINE env var ('native' or 'cedar').
"""

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import get_config
from .db import DatabaseClient, get_db
from .telemetry import get_policy_meter, start_span
from .trust_levels import MIN_ADMIN_TRUST, MIN_WRITE_TRUST, TrustLevel

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lazy metric instruments — initialised on first use, None when OTel disabled
# ---------------------------------------------------------------------------

_policy_instruments: tuple[Any, Any, Any] | None = None


def _ensure_policy_instruments() -> tuple[Any, Any, Any]:
    global _policy_instruments
    if _policy_instruments is None:
        meter = get_policy_meter()
        if meter is None:
            _policy_instruments = (None, None, None)
        else:
            _policy_instruments = (
                meter.create_histogram(
                    "policy.evaluate.duration_ms",
                    unit="ms",
                    description="Policy evaluation latency",
                ),
                meter.create_counter(
                    "policy.decision.total",
                    unit="1",
                    description="Policy decisions",
                ),
                meter.create_counter(
                    "policy.cache.total",
                    unit="1",
                    description="Policy cache hits/misses",
                ),
            )
    return _policy_instruments

# Read actions that all agents can perform
READ_ACTIONS = frozenset({
    "check_locks", "get_work", "recall", "discover_agents",
    "read_handoff", "query_audit",
    "check_approval", "list_policy_versions",
    "read_messages",
})

# Write actions requiring trust_level >= MIN_WRITE_TRUST (TrustLevel.STANDARD)
WRITE_ACTIONS = frozenset({
    "acquire_lock", "release_lock", "complete_work", "submit_work",
    "remember", "write_handoff", "check_guardrails",
    "request_approval", "request_permission",
    "register_feature", "deregister_feature",
    "send_message", "release_message",
})

# Admin actions requiring trust_level >= MIN_ADMIN_TRUST (TrustLevel.ELEVATED)
ADMIN_ACTIONS = frozenset({
    "force_push", "delete_branch", "cleanup_agents",
    "rollback_policy", "publish_work_projection",
})

# Known-allowed network domains (matches default Cedar policies)
ALLOWED_DOMAINS = frozenset({
    "github.com", "api.github.com", "raw.githubusercontent.com",
    "registry.npmjs.org", "pypi.org",
})


@dataclass
class PolicyDecision:
    """Result of a policy authorization check."""

    allowed: bool
    reason: str = ""
    policy_id: str | None = None
    diagnostics: list[str] = field(default_factory=list)

    @classmethod
    def allow(cls, reason: str = "permitted") -> "PolicyDecision":
        return cls(allowed=True, reason=reason)

    @classmethod
    def deny(cls, reason: str = "denied") -> "PolicyDecision":
        return cls(allowed=False, reason=reason)


@dataclass
class ValidationResult:
    """Result of validating a Cedar policy."""

    valid: bool
    errors: list[str] = field(default_factory=list)


class NativePolicyEngine:
    """Policy engine using native ProfilesService + NetworkPolicyService.

    This is the default engine that delegates to the existing
    profile-based authorization and network policy services.
    """

    def __init__(self, db: DatabaseClient | None = None):
        self._db = db

    @property
    def db(self) -> DatabaseClient:
        if self._db is None:
            self._db = get_db()
        return self._db

    async def check_operation(
        self,
        agent_id: str,
        agent_type: str,
        operation: str,
        resource: str = "",
        context: dict[str, Any] | None = None,
    ) -> PolicyDecision:
        """Check if an operation is authorized using native profiles.

        Args:
            agent_id: Agent requesting authorization
            agent_type: Type of agent
            operation: Operation name (e.g., 'acquire_lock')
            resource: Target resource (file path, domain, etc.)
            context: Additional context (trust_level, files_modified, etc.)

        Returns:
            PolicyDecision indicating allowed/denied
        """
        t0 = time.monotonic()
        with start_span("policy.evaluate", {"engine": "native", "operation": operation}):
            decision = await self._do_check_operation(
                agent_id, agent_type, operation, resource, context,
            )

        # Record metrics (best-effort)
        try:
            duration_hist, decision_counter, _ = _ensure_policy_instruments()
            decision_label = "allow" if decision.allowed else "deny"
            labels = {"engine": "native", "operation": operation, "decision": decision_label}
            if duration_hist is not None:
                duration_ms = (time.monotonic() - t0) * 1000
                duration_hist.record(duration_ms, labels)
            if decision_counter is not None:
                decision_counter.add(1, labels)
        except Exception:
            logger.debug("Failed to record policy metrics", exc_info=True)

        return decision

    async def _do_check_operation(
        self,
        agent_id: str,
        agent_type: str,
        operation: str,
        resource: str = "",
        context: dict[str, Any] | None = None,
    ) -> PolicyDecision:
        """Internal check_operation logic (no metrics)."""
        from .profiles import get_profiles_service

        profiles = get_profiles_service()
        ctx = context or {}
        trust_level = ctx.get("trust_level")

        # If trust_level provided in context, use it directly. Otherwise resolve
        # it through the single shared resolver (design D12) rather than a local
        # copy: this path previously accepted whatever profile resolved, with no
        # registry check, no `enabled` check, and `except Exception` falling back
        # to the default trust level. That was the third copy of the fail-open
        # this change exists to remove, and the most dangerous one — it feeds the
        # suspension check immediately below, so a projection failure promoted a
        # suspended agent (trust 0) to the default and un-suspended it.
        #
        # `resolve_trust_level` still returns the default for principals the
        # registry does not name; it raises only when a *declared* agent's
        # projection is broken. Here that becomes a deny, because this method's
        # contract is to return a decision, never to raise.
        if trust_level is None:
            from .trust_resolution import TrustResolutionError, resolve_trust_level

            try:
                trust_level = await resolve_trust_level(agent_id, agent_type)
            except TrustResolutionError as exc:
                decision = PolicyDecision.deny(f"trust_resolution_failed: {exc}")
                await self._log_policy_decision(
                    agent_id=agent_id,
                    agent_type=agent_type,
                    operation=operation,
                    resource=resource,
                    context=ctx,
                    decision=decision,
                    engine="native",
                )
                return decision

        # Suspended agents (TrustLevel.UNTRUSTED) are denied all operations
        if trust_level == TrustLevel.UNTRUSTED:
            decision = PolicyDecision.deny(
                f"agent_suspended: trust_level={int(TrustLevel.UNTRUSTED)}"
            )
            await self._log_policy_decision(
                agent_id=agent_id,
                agent_type=agent_type,
                operation=operation,
                resource=resource,
                context=ctx,
                decision=decision,
                engine="native",
            )
            return decision

        # Risk score check: high risk denies non-read operations
        risk_score = ctx.get("risk_score")
        if risk_score is not None and risk_score > 0.7 and operation not in READ_ACTIONS:
            decision = PolicyDecision.deny("risk_score_exceeded")
            await self._log_policy_decision(
                agent_id=agent_id,
                agent_type=agent_type,
                operation=operation,
                resource=resource,
                context=ctx,
                decision=decision,
                engine="native",
            )
            return decision

        # Session grants: elevate access for granted operations
        session_grants = ctx.get("session_grants")
        if session_grants and operation in session_grants:
            decision = PolicyDecision.allow(
                f"session_grant_permitted: {operation}"
            )
            await self._log_policy_decision(
                agent_id=agent_id,
                agent_type=agent_type,
                operation=operation,
                resource=resource,
                context=ctx,
                decision=decision,
                engine="native",
            )
            return decision

        # Check by action category
        if operation in READ_ACTIONS:
            decision = PolicyDecision.allow("read_permitted")
            await self._log_policy_decision(
                agent_id=agent_id,
                agent_type=agent_type,
                operation=operation,
                resource=resource,
                context=ctx,
                decision=decision,
                engine="native",
            )
            return decision

        if operation in WRITE_ACTIONS:
            if trust_level >= MIN_WRITE_TRUST:
                decision = PolicyDecision.allow(
                    f"write_permitted: trust_level={trust_level}"
                )
                await self._log_policy_decision(
                    agent_id=agent_id,
                    agent_type=agent_type,
                    operation=operation,
                    resource=resource,
                    context=ctx,
                    decision=decision,
                    engine="native",
                )
                return decision
            decision = PolicyDecision.deny(
                f"write_denied: trust_level={trust_level} < {int(MIN_WRITE_TRUST)}"
            )
            await self._log_policy_decision(
                agent_id=agent_id,
                agent_type=agent_type,
                operation=operation,
                resource=resource,
                context=ctx,
                decision=decision,
                engine="native",
            )
            return decision

        if operation in ADMIN_ACTIONS:
            if trust_level >= MIN_ADMIN_TRUST:
                decision = PolicyDecision.allow(
                    f"admin_permitted: trust_level={trust_level}"
                )
                await self._log_policy_decision(
                    agent_id=agent_id,
                    agent_type=agent_type,
                    operation=operation,
                    resource=resource,
                    context=ctx,
                    decision=decision,
                    engine="native",
                )
                return decision
            decision = PolicyDecision.deny(
                f"admin_denied: trust_level={trust_level} < {int(MIN_ADMIN_TRUST)}"
            )
            await self._log_policy_decision(
                agent_id=agent_id,
                agent_type=agent_type,
                operation=operation,
                resource=resource,
                context=ctx,
                decision=decision,
                engine="native",
            )
            return decision

        # Unknown operation — check via profile service
        try:
            check = await profiles.check_operation(
                agent_id=agent_id,
                operation=operation,
                context=ctx,
            )
            if check.allowed:
                decision = PolicyDecision.allow(
                    f"profile_permitted: {check.reason or operation}"
                )
            else:
                decision = PolicyDecision.deny(
                f"profile_denied: {check.reason or operation}"
            )
            await self._log_policy_decision(
                agent_id=agent_id,
                agent_type=agent_type,
                operation=operation,
                resource=resource,
                context=ctx,
                decision=decision,
                engine="native",
            )
            return decision
        except Exception:
            decision = PolicyDecision.deny(f"unknown_operation: {operation}")
            await self._log_policy_decision(
                agent_id=agent_id,
                agent_type=agent_type,
                operation=operation,
                resource=resource,
                context=ctx,
                decision=decision,
                engine="native",
            )
            return decision

    async def check_network_access(
        self,
        agent_id: str,
        domain: str,
    ) -> PolicyDecision:
        """Check network access using native NetworkPolicyService.

        The service is built over *this engine's* database client. It used to
        call ``get_network_policy_service()``, a process-global that resolves
        its own client via ``get_db()`` — so an engine constructed with an
        explicit client silently made its network decisions against a
        different database. When the two disagree the RPC raises and
        ``check_domain`` falls back to the default policy, which denies; a
        wrong-database read therefore surfaced as ordinary denials rather than
        as an error, and stayed invisible. Flipping the ``DB_BACKEND`` default
        is what finally exposed it.
        """
        from .network_policies import NetworkPolicyService, get_network_policy_service

        service = (
            NetworkPolicyService(self._db)
            if self._db is not None
            else get_network_policy_service()
        )
        try:
            decision = await service.check_domain(
                domain=domain, agent_id=agent_id
            )
            if decision.allowed:
                return PolicyDecision.allow(
                    reason=decision.reason or "network_permitted"
                )
            return PolicyDecision.deny(
                reason=decision.reason or "network_denied"
            )
        except Exception as e:
            return PolicyDecision.deny(f"network_error: {e}")

    async def list_policy_versions(
        self, policy_name: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        """List version history for a Cedar policy."""
        rows = await self.db.query(
            "cedar_policies_history",
            f"policy_name=eq.{policy_name}&order=version.desc&limit={limit}",
        )
        return [
            {
                "version": r["version"],
                "policy_text": r["policy_text"],
                "changed_by": r.get("changed_by"),
                "changed_at": str(r.get("changed_at", "")),
                "change_type": r["change_type"],
            }
            for r in rows
        ]

    async def rollback_policy(
        self, policy_name: str, version: int
    ) -> dict[str, Any]:
        """Rollback a Cedar policy to a previous version."""
        history = await self.db.query(
            "cedar_policies_history",
            f"policy_name=eq.{policy_name}&version=eq.{version}",
        )
        if not history:
            return {
                "success": False,
                "error": f"Version {version} not found for {policy_name}",
            }

        policy_text = history[0]["policy_text"]
        await self.db.update(
            "cedar_policies",
            {"name": policy_name},
            {"policy_text": policy_text},
        )
        return {
            "success": True,
            "policy_name": policy_name,
            "restored_version": version,
        }

    async def _log_policy_decision(
        self,
        agent_id: str,
        agent_type: str,
        operation: str,
        resource: str,
        context: dict[str, Any],
        decision: PolicyDecision,
        engine: str,
    ) -> None:
        """Best-effort policy decision audit logging."""
        try:
            from .audit import get_audit_service

            await get_audit_service().log_operation(
                agent_id=agent_id,
                agent_type=agent_type,
                operation="policy_decision",
                parameters={
                    "operation": operation,
                    "resource": resource,
                    "engine": engine,
                    "context": context,
                },
                result={
                    "allowed": decision.allowed,
                    "reason": decision.reason,
                    "policy_id": decision.policy_id,
                    "diagnostics": decision.diagnostics,
                },
                success=True,
            )
        except Exception:
            logger.debug("Failed to audit policy decision", exc_info=True)


class CedarPolicyEngine:
    """Policy engine using Cedar (cedarpy) for authorization.

    Cedar provides a declarative policy language with PARC model
    (Principal/Action/Resource/Context). Policies are loaded from
    database with file fallback.

    Requires: pip install agent-coordinator[cedar]
    """

    def __init__(self, db: DatabaseClient | None = None):
        try:
            import cedarpy
            self._cedarpy = cedarpy
        except ImportError:
            raise ImportError(
                "cedarpy is required for Cedar policy engine. "
                "Install with: pip install agent-coordinator[cedar]"
            )

        self._db = db
        self._policies_cache: str | None = None
        self._policies_cache_time: float = 0.0
        self._schema_cache: str | None = None

    @property
    def db(self) -> DatabaseClient:
        if self._db is None:
            self._db = get_db()
        return self._db

    def _load_default_policies(self) -> str:
        """Load default policies from cedar/default_policies.cedar."""
        # Try relative to this file's package
        candidates = [
            Path(__file__).parent.parent / "cedar" / "default_policies.cedar",
            Path("cedar") / "default_policies.cedar",
        ]
        for path in candidates:
            if path.exists():
                return path.read_text()
        raise FileNotFoundError(
            "Cannot find cedar/default_policies.cedar"
        )

    def _load_schema(self) -> str:
        """Load Cedar schema from file."""
        if self._schema_cache is not None:
            return self._schema_cache

        config = get_config()
        schema_path = config.policy_engine.schema_path

        if schema_path:
            path = Path(schema_path)
        else:
            path = Path(__file__).parent.parent / "cedar" / "schema.cedarschema"

        if path.exists():
            self._schema_cache = path.read_text()
            return self._schema_cache
        return ""

    async def _load_policies(self) -> str:
        """Load Cedar policies with caching.

        Tries database first, falls back to default file policies.
        """
        config = get_config()
        ttl = config.policy_engine.policy_cache_ttl_seconds
        now = time.monotonic()

        if (
            self._policies_cache is not None
            and (now - self._policies_cache_time) < ttl
        ):
            # Record cache hit
            try:
                _, _, cache_counter = _ensure_policy_instruments()
                if cache_counter is not None:
                    cache_counter.add(1, {"result": "hit"})
            except Exception:
                pass
            return self._policies_cache

        # Record cache miss
        try:
            _, _, cache_counter = _ensure_policy_instruments()
            if cache_counter is not None:
                cache_counter.add(1, {"result": "miss"})
        except Exception:
            pass

        # Try loading from database
        try:
            rows = await self.db.query(
                "cedar_policies",
                "enabled=eq.true&order=priority.asc",
            )
            if rows:
                policies = "\n\n".join(
                    row["policy_text"] for row in rows
                )
                self._policies_cache = policies
                self._policies_cache_time = now
                return policies
        except Exception:
            pass

        # Fallback to file-based policies
        if config.policy_engine.enable_code_fallback:
            policies = self._load_default_policies()
            self._policies_cache = policies
            self._policies_cache_time = now
            return policies

        raise RuntimeError("No Cedar policies available")

    def _build_entity(
        self,
        agent_id: str,
        agent_type: str,
        trust_level: int,
        context: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Build Cedar entity list for authorization request."""
        ctx = context or {}
        entities: list[dict[str, Any]] = [
            {
                "uid": {"type": "Agent", "id": agent_id},
                "attrs": {
                    "trust_level": trust_level,
                    "agent_type": agent_type,
                    "session_id": ctx.get("session_id", ""),
                    "max_file_modifications": ctx.get(
                        "max_file_modifications", 100
                    ),
                    "max_execution_time_seconds": ctx.get(
                        "max_execution_time_seconds", 3600
                    ),
                    "delegated_by": ctx.get("delegated_from", ""),
                    "session_grants": list(
                        ctx.get("session_grants", [])
                    ),
                },
                "parents": [{"type": "AgentType", "id": agent_type}],
            },
            {
                "uid": {"type": "AgentType", "id": agent_type},
                "attrs": {},
                "parents": [],
            },
        ]
        return entities

    def _build_resource_entity(
        self,
        resource: str,
        resource_type: str = "File",
    ) -> dict[str, Any]:
        """Build a resource entity."""
        if resource_type == "Domain":
            return {
                "uid": {"type": "Domain", "id": resource},
                "attrs": {"name": resource},
                "parents": [],
            }
        if resource_type == "Task":
            return {
                "uid": {"type": "Task", "id": resource or "default"},
                "attrs": {
                    "task_type": "general",
                    "priority": 5,
                },
                "parents": [],
            }
        return {
            "uid": {"type": "File", "id": resource or "unknown"},
            "attrs": {"path": resource},
            "parents": [],
        }

    def _determine_resource_type(self, operation: str) -> str:
        """Determine Cedar resource type based on operation."""
        if operation == "network_access":
            return "Domain"
        file_ops = {
            "acquire_lock", "release_lock", "check_locks",
            "force_push", "delete_branch",
        }
        if operation in file_ops:
            return "File"
        return "Task"

    async def check_operation(
        self,
        agent_id: str,
        agent_type: str,
        operation: str,
        resource: str = "",
        context: dict[str, Any] | None = None,
    ) -> PolicyDecision:
        """Check if an operation is authorized using Cedar.

        Args:
            agent_id: Agent requesting authorization
            agent_type: Type of agent
            operation: Operation name (Cedar action)
            resource: Target resource identifier
            context: Additional context (trust_level, etc.)

        Returns:
            PolicyDecision from Cedar evaluation
        """
        t0 = time.monotonic()
        with start_span("policy.evaluate", {"engine": "cedar", "operation": operation}):
            decision = await self._do_check_operation(
                agent_id, agent_type, operation, resource, context,
            )

        # Record metrics (best-effort)
        try:
            duration_hist, decision_counter, _ = _ensure_policy_instruments()
            decision_label = "allow" if decision.allowed else "deny"
            labels = {"engine": "cedar", "operation": operation, "decision": decision_label}
            if duration_hist is not None:
                duration_ms = (time.monotonic() - t0) * 1000
                duration_hist.record(duration_ms, labels)
            if decision_counter is not None:
                decision_counter.add(1, labels)
        except Exception:
            logger.debug("Failed to record policy metrics", exc_info=True)

        return decision

    async def _do_check_operation(
        self,
        agent_id: str,
        agent_type: str,
        operation: str,
        resource: str = "",
        context: dict[str, Any] | None = None,
    ) -> PolicyDecision:
        """Internal check_operation logic (no metrics)."""
        ctx = context or {}
        trust_level = ctx.get("trust_level")
        if trust_level is None:
            from .trust_resolution import TrustResolutionError, resolve_trust_level

            try:
                trust_level = await resolve_trust_level(agent_id, agent_type)
            except TrustResolutionError as exc:
                decision = PolicyDecision.deny(f"trust_resolution_failed: {exc}")
                await self._log_policy_decision(
                    agent_id=agent_id,
                    agent_type=agent_type,
                    operation=operation,
                    resource=resource,
                    context=ctx,
                    decision=decision,
                    engine="cedar",
                )
                return decision

        try:
            policies = await self._load_policies()
        except Exception as e:
            decision = PolicyDecision.deny(f"policy_load_error: {e}")
            await self._log_policy_decision(
                agent_id=agent_id,
                agent_type=agent_type,
                operation=operation,
                resource=resource,
                context=ctx,
                decision=decision,
                engine="cedar",
            )
            return decision

        resource_type = self._determine_resource_type(operation)
        resource_entity = self._build_resource_entity(
            resource, resource_type
        )
        entities = self._build_entity(
            agent_id, agent_type, trust_level, ctx
        )
        entities.append(resource_entity)

        request = {
            "principal": f'Agent::"{agent_id}"',
            "action": f'Action::"{operation}"',
            "resource": f'{resource_type}::"{resource or "default"}"',
            "context": {},
        }

        try:
            response = self._cedarpy.is_authorized(
                request, policies, entities
            )
        except Exception as e:
            decision = PolicyDecision(
                allowed=False,
                reason=f"cedar_evaluation_error: {e}",
                diagnostics=[str(e)],
            )
            await self._log_policy_decision(
                agent_id=agent_id,
                agent_type=agent_type,
                operation=operation,
                resource=resource,
                context=ctx,
                decision=decision,
                engine="cedar",
            )
            return decision

        allowed = response.decision == self._cedarpy.Decision.Allow
        reason_parts: list[str] = []
        if hasattr(response, "diagnostics"):
            diag = response.diagnostics
            if hasattr(diag, "reasons") and diag.reasons:
                reason_parts.extend(str(r) for r in diag.reasons)
            if hasattr(diag, "errors") and diag.errors:
                reason_parts.extend(str(e) for e in diag.errors)

        decision = PolicyDecision(
            allowed=allowed,
            reason=f"cedar:{'allow' if allowed else 'deny'}",
            diagnostics=reason_parts,
        )
        await self._log_policy_decision(
            agent_id=agent_id,
            agent_type=agent_type,
            operation=operation,
            resource=resource,
            context=ctx,
            decision=decision,
            engine="cedar",
        )
        return decision

    async def check_network_access(
        self,
        agent_id: str,
        domain: str,
        agent_type: str = "unknown",
        trust_level: int = 1,
    ) -> PolicyDecision:
        """Check network access using Cedar policies.

        Maps to: is_authorized(Agent, Action::"network_access", Domain::domain)
        """
        return await self.check_operation(
            agent_id=agent_id,
            agent_type=agent_type,
            operation="network_access",
            resource=domain,
            context={"trust_level": trust_level},
        )

    def validate_policy(self, policy_text: str) -> ValidationResult:
        """Validate Cedar policy text against schema.

        Args:
            policy_text: Cedar policy text to validate

        Returns:
            ValidationResult with validity and any errors
        """
        try:
            schema = self._load_schema()
            result = self._cedarpy.validate_policies(policy_text, schema)
            if result.validation_passed:
                return ValidationResult(valid=True)
            return ValidationResult(
                valid=False,
                errors=[str(e) for e in result.errors],
            )
        except Exception as e:
            return ValidationResult(valid=False, errors=[str(e)])

    async def list_policies(self) -> list[dict[str, Any]]:
        """List all active Cedar policies from the database."""
        try:
            rows = await self.db.query(
                "cedar_policies",
                "order=priority.asc",
            )
            return [
                {
                    "id": row.get("id"),
                    "name": row.get("name", ""),
                    "enabled": row.get("enabled", True),
                    "priority": row.get("priority", 0),
                }
                for row in rows
            ]
        except Exception:
            return []

    def invalidate_cache(self) -> None:
        """Invalidate the policy cache, forcing reload on next check."""
        self._policies_cache = None
        self._policies_cache_time = 0.0

    async def list_policy_versions(
        self, policy_name: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        """List version history for a Cedar policy."""
        rows = await self.db.query(
            "cedar_policies_history",
            f"policy_name=eq.{policy_name}&order=version.desc&limit={limit}",
        )
        return [
            {
                "version": r["version"],
                "policy_text": r["policy_text"],
                "changed_by": r.get("changed_by"),
                "changed_at": str(r.get("changed_at", "")),
                "change_type": r["change_type"],
            }
            for r in rows
        ]

    async def rollback_policy(
        self, policy_name: str, version: int
    ) -> dict[str, Any]:
        """Rollback a Cedar policy to a previous version."""
        history = await self.db.query(
            "cedar_policies_history",
            f"policy_name=eq.{policy_name}&version=eq.{version}",
        )
        if not history:
            return {
                "success": False,
                "error": f"Version {version} not found for {policy_name}",
            }

        policy_text = history[0]["policy_text"]
        await self.db.update(
            "cedar_policies",
            {"name": policy_name},
            {"policy_text": policy_text},
        )
        self.invalidate_cache()
        return {
            "success": True,
            "policy_name": policy_name,
            "restored_version": version,
        }

    async def _log_policy_decision(
        self,
        agent_id: str,
        agent_type: str,
        operation: str,
        resource: str,
        context: dict[str, Any],
        decision: PolicyDecision,
        engine: str,
    ) -> None:
        """Best-effort policy decision audit logging."""
        try:
            from .audit import get_audit_service

            await get_audit_service().log_operation(
                agent_id=agent_id,
                agent_type=agent_type,
                operation="policy_decision",
                parameters={
                    "operation": operation,
                    "resource": resource,
                    "engine": engine,
                    "context": context,
                },
                result={
                    "allowed": decision.allowed,
                    "reason": decision.reason,
                    "policy_id": decision.policy_id,
                    "diagnostics": decision.diagnostics,
                },
                success=True,
            )
        except Exception:
            logger.debug("Failed to audit policy decision", exc_info=True)


# Global engine instance
_policy_engine: NativePolicyEngine | CedarPolicyEngine | None = None


def get_policy_engine() -> NativePolicyEngine | CedarPolicyEngine:
    """Get the global policy engine based on configuration.

    Returns NativePolicyEngine for POLICY_ENGINE=native (default),
    or CedarPolicyEngine for POLICY_ENGINE=cedar.
    """
    global _policy_engine
    if _policy_engine is None:
        config = get_config()
        engine = config.policy_engine.engine
        if engine == "cedar":
            _policy_engine = CedarPolicyEngine()
        else:
            _policy_engine = NativePolicyEngine()
    return _policy_engine


def reset_policy_engine() -> None:
    """Reset the global policy engine (for testing)."""
    global _policy_engine
    _policy_engine = None


def reset_policy_instruments() -> None:
    """Reset cached metric instruments (for testing)."""
    global _policy_instruments
    _policy_instruments = None
