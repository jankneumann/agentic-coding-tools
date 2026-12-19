"""Configuration management for Agent Coordinator.

Environment variables:
    COORDINATOR_PROFILE: Active deployment profile (default: "local")
    SUPABASE_URL: Supabase project URL
    SUPABASE_SERVICE_KEY: Service role key for full access
    AGENT_ID: Identifier for this agent instance
    AGENT_TYPE: Type of agent (claude_code, codex, etc.)
    SESSION_ID: Optional session identifier
    LOCK_TTL_MINUTES: Default lock TTL (default: 120)
    DB_BACKEND: Database backend - "postgres" (default) or "supabase"
    POSTGRES_DSN: PostgreSQL connection string (when DB_BACKEND=postgres)
    POSTGRES_POOL_MIN: Minimum pool size (default: 2)
    POSTGRES_POOL_MAX: Maximum pool size (default: 10)
    GUARDRAILS_CACHE_TTL: Guardrail pattern cache TTL in seconds (default: 300)
    GUARDRAILS_CODE_FALLBACK: Use hardcoded patterns if DB unavailable (default: true)
    PROFILES_DEFAULT_TRUST: Default trust level for unregistered agents (default: 2)
    PROFILES_ENFORCE_LIMITS: Enforce resource limits (default: true)
    AUDIT_RETENTION_DAYS: Audit log retention in days (default: 90)
    AUDIT_ASYNC: Use async audit logging (default: true)
    NETWORK_DEFAULT_POLICY: Default network policy - "deny" or "allow" (default: deny)
    POLICY_ENGINE: Policy engine - "native" or "cedar" (default: native)
    POLICY_CACHE_TTL: Policy cache TTL in seconds (default: 300)
    API_HOST: HTTP API host (default: 0.0.0.0)
    API_PORT: HTTP API port (default: 8081)
    API_WORKERS: Number of uvicorn workers (default: 1)
    API_TIMEOUT_KEEP_ALIVE: Keep-alive timeout in seconds (default: 5)
    API_ACCESS_LOG: Enable uvicorn access logging (default: false)
    COORDINATION_API_KEYS: Comma-separated API keys for HTTP API auth
    COORDINATION_API_KEY_IDENTITIES: JSON mapping API keys to agent identities
    PORT_ALLOC_BASE: Base port for port allocator (default: 10000)
    PORT_ALLOC_RANGE: Port range per session (default: 100)
    PORT_ALLOC_TTL_MINUTES: Port allocation TTL in minutes (default: 120)
    PORT_ALLOC_MAX_SESSIONS: Maximum concurrent sessions (default: 20)
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class SupabaseConfig:
    """Supabase connection configuration."""

    url: str
    service_key: str
    rest_prefix: str = "/rest/v1"  # Empty string for direct PostgREST connections

    @classmethod
    def from_env(cls) -> SupabaseConfig:
        url = os.environ.get("SUPABASE_URL")
        key = os.environ.get("SUPABASE_SERVICE_KEY")

        if not url or not key:
            raise ValueError(
                "SUPABASE_URL and SUPABASE_SERVICE_KEY environment variables required"
            )

        return cls(
            url=url,
            service_key=key,
            rest_prefix=os.environ.get("SUPABASE_REST_PREFIX", "/rest/v1"),
        )


@dataclass
class AgentConfig:
    """Agent identity configuration."""

    agent_id: str
    agent_type: str = "claude_code"
    session_id: str | None = None

    @classmethod
    def from_env(cls) -> AgentConfig:
        agent_id = os.environ.get("AGENT_ID")
        if not agent_id:
            # Generate a default agent ID from process info
            import uuid

            agent_id = f"agent-{uuid.uuid4().hex[:8]}"

        return cls(
            agent_id=agent_id,
            agent_type=os.environ.get("AGENT_TYPE", "claude_code"),
            session_id=os.environ.get("SESSION_ID"),
        )


@dataclass
class LockConfig:
    """Lock behavior configuration."""

    default_ttl_minutes: int = 120
    max_ttl_minutes: int = 480  # 8 hours max

    @classmethod
    def from_env(cls) -> LockConfig:
        return cls(
            default_ttl_minutes=int(os.environ.get("LOCK_TTL_MINUTES", "120")),
        )


@dataclass
class PostgresConfig:
    """Direct PostgreSQL connection configuration."""

    dsn: str = ""  # e.g., "postgresql://user:pass@localhost:5432/coordinator"
    pool_min: int = 2
    pool_max: int = 10

    @classmethod
    def from_env(cls) -> PostgresConfig:
        return cls(
            dsn=os.environ.get("POSTGRES_DSN", ""),
            pool_min=int(os.environ.get("POSTGRES_POOL_MIN", "2")),
            pool_max=int(os.environ.get("POSTGRES_POOL_MAX", "10")),
        )


@dataclass
class DatabaseConfig:
    """Database backend selection."""

    backend: str = "supabase"  # "supabase" or "postgres"
    postgres: PostgresConfig = field(default_factory=PostgresConfig)

    @classmethod
    def from_env(cls) -> DatabaseConfig:
        return cls(
            backend=os.environ.get("DB_BACKEND", "postgres"),
            postgres=PostgresConfig.from_env(),
        )


@dataclass
class GuardrailsConfig:
    """Guardrails engine configuration."""

    patterns_cache_ttl_seconds: int = 300  # Refresh DB patterns every 5 min
    enable_code_fallback: bool = True  # Use hardcoded patterns if DB unavailable

    @classmethod
    def from_env(cls) -> GuardrailsConfig:
        return cls(
            patterns_cache_ttl_seconds=int(
                os.environ.get("GUARDRAILS_CACHE_TTL", "300")
            ),
            enable_code_fallback=os.environ.get(
                "GUARDRAILS_CODE_FALLBACK", "true"
            ).lower()
            == "true",
        )


@dataclass
class ProfilesConfig:
    """Agent profiles configuration."""

    default_trust_level: int = 2  # Standard trust for unregistered agents
    enforce_resource_limits: bool = True
    cache_ttl_seconds: int = 300  # Profile cache TTL
    # Startup projection of agents.yaml onto agent_profiles (design D1).
    # Enabled by default — that IS the intended behavior; setting
    # PROFILE_SYNC_ENABLED=false is the documented rollback lever (design D8)
    # that restores pre-sync runtime behavior.
    sync_enabled: bool = True

    @classmethod
    def from_env(cls) -> ProfilesConfig:
        return cls(
            default_trust_level=int(
                os.environ.get("PROFILES_DEFAULT_TRUST", "2")
            ),
            enforce_resource_limits=os.environ.get(
                "PROFILES_ENFORCE_LIMITS", "true"
            ).lower()
            == "true",
            cache_ttl_seconds=int(
                os.environ.get("PROFILES_CACHE_TTL", "300")
            ),
            sync_enabled=os.environ.get(
                "PROFILE_SYNC_ENABLED", "true"
            ).lower()
            == "true",
        )


@dataclass
class AuditConfig:
    """Audit trail configuration."""

    retention_days: int = 90
    async_logging: bool = True  # Non-blocking audit inserts

    @classmethod
    def from_env(cls) -> AuditConfig:
        return cls(
            retention_days=int(os.environ.get("AUDIT_RETENTION_DAYS", "90")),
            async_logging=os.environ.get("AUDIT_ASYNC", "true").lower() == "true",
        )


@dataclass
class NetworkPolicyConfig:
    """Network access policy configuration."""

    default_policy: str = "deny"  # "deny" or "allow" for unspecified domains

    @classmethod
    def from_env(cls) -> NetworkPolicyConfig:
        return cls(
            default_policy=os.environ.get("NETWORK_DEFAULT_POLICY", "deny"),
        )


@dataclass
class PolicyEngineConfig:
    """Policy engine configuration (native or Cedar)."""

    engine: str = "native"  # "native" or "cedar"
    policy_cache_ttl_seconds: int = 300
    enable_code_fallback: bool = True
    schema_path: str | None = None

    @classmethod
    def from_env(cls) -> PolicyEngineConfig:
        return cls(
            engine=os.environ.get("POLICY_ENGINE", "native"),
            policy_cache_ttl_seconds=int(
                os.environ.get("POLICY_CACHE_TTL", "300")
            ),
            enable_code_fallback=os.environ.get(
                "POLICY_CODE_FALLBACK", "true"
            ).lower()
            == "true",
            schema_path=os.environ.get("CEDAR_SCHEMA_PATH"),
        )


@dataclass
class OpenBaoConfig:
    """OpenBao (Vault-compatible) connection configuration.

    Environment variables:
        BAO_ADDR: OpenBao server URL (e.g., http://localhost:8200)
        BAO_INTERNAL_ROLE_ID: Internal AppRole role ID for authentication
        BAO_INTERNAL_SECRET_ID: Internal AppRole secret ID for authentication
        BAO_MOUNT_PATH: KV v2 mount path (default: "secret")
        BAO_SECRET_PATH: Secret data path (default: "coordinator")
        BAO_TIMEOUT: Connection timeout in seconds (default: 5)
        BAO_TOKEN_TTL: Token TTL in seconds (default: 3600)
    """

    addr: str = ""
    role_id: str = ""
    secret_id: str = ""
    mount_path: str = "secret"
    secret_path: str = "coordinator"
    timeout: int = 5
    token_ttl: int = 3600

    @classmethod
    def from_env(cls) -> OpenBaoConfig:
        return cls(
            addr=os.environ.get("BAO_ADDR", ""),
            role_id=os.environ.get("BAO_INTERNAL_ROLE_ID", ""),
            secret_id=os.environ.get("BAO_INTERNAL_SECRET_ID", ""),
            mount_path=os.environ.get("BAO_MOUNT_PATH", "secret"),
            secret_path=os.environ.get("BAO_SECRET_PATH", "coordinator"),
            timeout=int(os.environ.get("BAO_TIMEOUT", "5")),
            token_ttl=int(os.environ.get("BAO_TOKEN_TTL", "3600")),
        )

    def is_enabled(self) -> bool:
        """Return True when BAO_ADDR is set and non-empty."""
        return bool(self.addr)

    def create_client(self) -> Any:
        """Create an authenticated hvac.Client connected to OpenBao.

        Raises:
            RuntimeError: If OpenBao is not configured (BAO_ADDR not set).
            ValueError: If BAO_INTERNAL_ROLE_ID or BAO_INTERNAL_SECRET_ID is missing.
            ConnectionError: If the server is unreachable within the timeout.
        """
        if not self.is_enabled():
            raise RuntimeError("OpenBao is not configured")

        if not self.role_id:
            raise ValueError(
                "BAO_INTERNAL_ROLE_ID environment variable is required when BAO_ADDR is set"
            )
        if not self.secret_id:
            raise ValueError(
                "BAO_INTERNAL_SECRET_ID environment variable is required when BAO_ADDR is set"
            )

        import hvac

        try:
            client = hvac.Client(url=self.addr, timeout=self.timeout)
            client.auth.approle.login(role_id=self.role_id, secret_id=self.secret_id)
        except Exception as exc:
            # Distinguish connection errors from auth errors
            exc_str = str(exc)
            if "connect" in exc_str.lower() or "timeout" in exc_str.lower():
                raise ConnectionError(f"OpenBao unreachable at {self.addr}") from None
            raise RuntimeError(
                f"OpenBao authentication failed at {self.addr} "
                f"(role_id={self.role_id!r})"
            ) from None

        if not client.is_authenticated():
            raise RuntimeError(
                f"OpenBao authentication failed at {self.addr} "
                f"(role_id={self.role_id!r}): client reports unauthenticated"
            )

        return client


@dataclass
class ObservabilityConfig:
    """OpenTelemetry observability configuration."""

    metrics_enabled: bool = False
    traces_enabled: bool = False
    prometheus_enabled: bool = False

    @classmethod
    def from_env(cls) -> ObservabilityConfig:
        return cls(
            metrics_enabled=os.environ.get("OTEL_METRICS_ENABLED", "false").lower() == "true",
            traces_enabled=os.environ.get("OTEL_TRACES_ENABLED", "false").lower() == "true",
            prometheus_enabled=os.environ.get("PROMETHEUS_ENABLED", "false").lower() == "true",
        )


@dataclass
class LangfuseConfig:
    """Langfuse observability configuration.

    Environment variables:
        LANGFUSE_ENABLED: Enable Langfuse tracing (default: false)
        LANGFUSE_PUBLIC_KEY: Project public key
        LANGFUSE_SECRET_KEY: Project secret key
        LANGFUSE_HOST: Langfuse server URL (default: http://localhost:3050)
        LANGFUSE_TRACE_API_REQUESTS: Trace coordinator HTTP API requests (default: true)
        LANGFUSE_DEBUG: Enable debug logging for Langfuse SDK (default: false)
    """

    enabled: bool = False
    public_key: str = ""
    secret_key: str = ""
    host: str = "http://localhost:3050"
    trace_api_requests: bool = True
    debug: bool = False

    @classmethod
    def from_env(cls) -> LangfuseConfig:
        return cls(
            enabled=os.environ.get("LANGFUSE_ENABLED", "false").lower() == "true",
            public_key=os.environ.get("LANGFUSE_PUBLIC_KEY", "pk-lf-local-coding-agents"),
            secret_key=os.environ.get("LANGFUSE_SECRET_KEY", "sk-lf-local-coding-agents"),
            host=os.environ.get("LANGFUSE_HOST", "http://localhost:3050"),
            trace_api_requests=os.environ.get(
                "LANGFUSE_TRACE_API_REQUESTS", "true"
            ).lower() == "true",
            debug=os.environ.get("LANGFUSE_DEBUG", "false").lower() == "true",
        )


@dataclass
class PortAllocatorConfig:
    """Port allocator configuration for parallel docker-compose stacks."""

    base_port: int = 10000
    range_per_session: int = 100
    ttl_minutes: int = 120
    max_sessions: int = 20

    @classmethod
    def from_env(cls) -> PortAllocatorConfig:
        return cls(
            base_port=int(os.environ.get("PORT_ALLOC_BASE", "10000")),
            range_per_session=int(os.environ.get("PORT_ALLOC_RANGE", "100")),
            ttl_minutes=int(os.environ.get("PORT_ALLOC_TTL_MINUTES", "120")),
            max_sessions=int(os.environ.get("PORT_ALLOC_MAX_SESSIONS", "20")),
        )


@dataclass
class ReviewQueueConfig:
    """Cross-host PR review queue (factory Phase 1).

    Environment variables:
        REVIEW_PRODUCER_TOKEN: Submit-only credential for the GitHub Action
            producer. It authorizes ``POST /reviews/jobs`` and nothing else,
            which is why it is not an entry in COORDINATION_API_KEYS.
        REVIEW_ALLOWED_REPOS: Comma-separated ``owner/name`` allowlist. The
            producer token reaches only listed repos (empty = none); API-key
            callers are limited by it only when it is non-empty.
        REVIEW_MAX_PASSES: Claim passes per job before it is published as
            unreachable (default 3).
        REVIEW_GITHUB_APP_ID / REVIEW_GITHUB_APP_INSTALLATION_ID /
        REVIEW_GITHUB_APP_PRIVATE_KEY: GitHub App used to post the
            consolidated review. Publishing is disabled unless all three are set.
        REVIEW_GITHUB_API_URL: GitHub REST base (default https://api.github.com).
    """

    producer_token: str = ""
    allowed_repos: frozenset[str] = frozenset()
    max_passes: int = 3
    github_app_id: str = ""
    github_app_installation_id: str = ""
    github_app_private_key: str = ""
    github_api_url: str = "https://api.github.com"

    @classmethod
    def from_env(cls) -> ReviewQueueConfig:
        raw_repos = os.environ.get("REVIEW_ALLOWED_REPOS", "")
        return cls(
            producer_token=os.environ.get("REVIEW_PRODUCER_TOKEN", "").strip(),
            allowed_repos=frozenset(
                r.strip() for r in raw_repos.split(",") if r.strip()
            ),
            max_passes=max(1, int(os.environ.get("REVIEW_MAX_PASSES", "3"))),
            github_app_id=os.environ.get("REVIEW_GITHUB_APP_ID", "").strip(),
            github_app_installation_id=os.environ.get(
                "REVIEW_GITHUB_APP_INSTALLATION_ID", ""
            ).strip(),
            # Env files commonly carry PEMs with literal "\n" escapes.
            github_app_private_key=os.environ.get(
                "REVIEW_GITHUB_APP_PRIVATE_KEY", ""
            ).replace("\\n", "\n"),
            github_api_url=os.environ.get(
                "REVIEW_GITHUB_API_URL", "https://api.github.com"
            ).rstrip("/"),
        )

    def publisher_enabled(self) -> bool:
        return bool(
            self.github_app_id
            and self.github_app_installation_id
            and self.github_app_private_key
        )


@dataclass
class BoardConfig:
    """Session status board thresholds (add-coordinator-message-board D4).

    Environment variables:
        BOARD_STALE_WORKING_SECONDS: A session that reported mid-turn
            (prompt/tick/subagent_stop) and then went quiet longer than this is
            ``stale`` (default 900).
        BOARD_STALE_WAITING_SECONDS: A session at rest (session_start/stop)
            quiet longer than this is ``stale`` (default 86400).
        BOARD_NOTIFICATION_HUMAN: Person (a ``humans:`` id) that inbound Telegram
            updates and email replies speak for. Unset = inbound posting off.
    """

    stale_working_seconds: int = 900
    stale_waiting_seconds: int = 86400
    # Message board (D13). COORDINATOR_MESSAGING_ENABLED defaults OFF.
    messaging_enabled: bool = False
    max_agent_hops: int = 3
    rate_limit_count: int = 20
    rate_limit_window_seconds: int = 600
    message_ttl_seconds: int = 72 * 3600
    # Person whose words an inbound Telegram update or email reply carries
    # (D7/D12). Empty = inbound posting is off.
    notification_human: str = ""

    @classmethod
    def from_env(cls) -> BoardConfig:
        return cls(
            stale_working_seconds=int(os.environ.get("BOARD_STALE_WORKING_SECONDS", "900")),
            stale_waiting_seconds=int(os.environ.get("BOARD_STALE_WAITING_SECONDS", "86400")),
            messaging_enabled=os.environ.get(
                "COORDINATOR_MESSAGING_ENABLED", ""
            ).strip().lower() in {"1", "true", "yes", "on"},
            max_agent_hops=int(os.environ.get("BOARD_MAX_AGENT_HOPS", "3")),
            rate_limit_count=int(os.environ.get("BOARD_RATE_LIMIT_COUNT", "20")),
            rate_limit_window_seconds=int(
                os.environ.get("BOARD_RATE_LIMIT_WINDOW_SECONDS", "600")
            ),
            message_ttl_seconds=int(
                os.environ.get("BOARD_MESSAGE_TTL_SECONDS", str(72 * 3600))
            ),
        )


@dataclass
class ApiConfig:
    """HTTP API configuration."""

    host: str = "0.0.0.0"  # noqa: S104
    port: int = 8081
    api_keys: list[str] = field(default_factory=list)
    api_key_identities: dict[str, dict[str, str]] = field(default_factory=dict)
    workers: int = 1
    timeout_keep_alive: int = 5
    access_log: bool = False

    @classmethod
    def from_env(cls) -> ApiConfig:
        raw_keys = os.environ.get("COORDINATION_API_KEYS", "")
        api_keys = [k.strip() for k in raw_keys.split(",") if k.strip()]

        raw_identities = os.environ.get("COORDINATION_API_KEY_IDENTITIES")
        identities: dict[str, dict[str, str]] = {}
        if os.environ.get("BAO_ADDR"):
            # A configured Bao reader owns the complete key-to-principal map.
            # Keep static keys for cutover diagnostics, never for auth.
            identities = {}
        elif raw_identities:
            try:
                identities = json.loads(raw_identities)
            except json.JSONDecodeError:
                identities = {}
        else:
            # Auto-populate from agents.yaml when no explicit env var is set.
            try:
                from src.agents_config import (
                    DuplicateApiKeyError,
                    get_api_key_identities,
                )

                identities = get_api_key_identities()
            except FileNotFoundError:
                logger.debug("agents.yaml not found — skipping API key identity auto-population")
            except DuplicateApiKeyError:
                # Deliberately NOT swallowed (design D6): two principals sharing
                # a key is an identity-confusion bug, and degrading to an empty
                # identity map would hide it behind a warning.
                raise
            except Exception:  # noqa: BLE001
                logger.warning(
                    "Could not auto-populate API key identities from agents.yaml",
                    exc_info=True,
                )

        # When COORDINATION_API_KEYS is not set explicitly, derive the
        # allowlist from the auto-populated identity map so that keys
        # from agents.yaml are accepted without redundant env-var config.
        if not api_keys and identities:
            api_keys = list(identities.keys())

        return cls(
            host=os.environ.get("API_HOST", "0.0.0.0"),
            port=int(os.environ.get("API_PORT", "8081")),
            api_keys=api_keys,
            api_key_identities=identities,
            workers=int(os.environ.get("API_WORKERS", "1")),
            timeout_keep_alive=int(os.environ.get("API_TIMEOUT_KEEP_ALIVE", "5")),
            access_log=os.environ.get("API_ACCESS_LOG", "false").lower() == "true",
        )


@dataclass
class CloudflareAccessConfig:
    """Cloudflare Access (Zero Trust) origin-verification configuration.

    When enabled, the HTTP API verifies the ``Cf-Access-Jwt-Assertion`` header
    Cloudflare injects after authenticating a caller at the edge. See
    ``src/cloudflare_access.py`` and ``docs/cloudflare-access-setup.md``.
    """

    enabled: bool = False
    # Full team domain URL, e.g. https://myteam.cloudflareaccess.com
    team_domain: str = ""
    # One or more Access application Audience (AUD) tags. Any match is accepted.
    audiences: list[str] = field(default_factory=list)
    # Paths that bypass verification (health probes, metrics, etc.).
    exempt_paths: list[str] = field(
        default_factory=lambda: ["/live", "/ready", "/health", "/metrics"]
    )
    jwks_cache_seconds: int = 3600
    # Exact peer IPs that skip verification (a local non-Cloudflare proxy).
    trusted_peers: list[str] = field(default_factory=list)

    @classmethod
    def from_env(cls) -> CloudflareAccessConfig:
        team_domain = os.environ.get("CF_ACCESS_TEAM_DOMAIN", "").strip().rstrip("/")
        if team_domain and not team_domain.startswith(("http://", "https://")):
            team_domain = f"https://{team_domain}"

        raw_aud = os.environ.get("CF_ACCESS_AUD", "")
        audiences = [a.strip() for a in raw_aud.split(",") if a.strip()]

        # Explicit toggle wins; otherwise infer from whether both required
        # values are present. This keeps local/dev (no env set) a pass-through.
        explicit = os.environ.get("CF_ACCESS_ENABLED")
        if explicit is not None and explicit.strip() != "":
            enabled = explicit.strip().lower() in {"1", "true", "yes", "on"}
        else:
            enabled = bool(team_domain and audiences)

        raw_exempt = os.environ.get("CF_ACCESS_EXEMPT_PATHS", "").strip()
        if raw_exempt:
            exempt_paths = [p.strip() for p in raw_exempt.split(",") if p.strip()]
        else:
            exempt_paths = ["/live", "/ready", "/health", "/metrics"]

        # Exact addresses only: a CIDR or hostname would widen the exception
        # beyond the one container it exists for. Fail at startup, not later.
        trusted_peers = [
            p.strip()
            for p in os.environ.get("CF_ACCESS_TRUSTED_PEERS", "").split(",")
            if p.strip()
        ]
        for peer in trusted_peers:
            ipaddress.ip_address(peer)

        return cls(
            enabled=enabled,
            team_domain=team_domain,
            audiences=audiences,
            exempt_paths=exempt_paths,
            jwks_cache_seconds=int(
                os.environ.get("CF_ACCESS_JWKS_CACHE_SECONDS", "3600")
            ),
            trusted_peers=trusted_peers,
        )


@dataclass
class ApprovalConfig:
    """Approval gates configuration."""

    enabled: bool = field(
        default_factory=lambda: os.environ.get(
            "APPROVAL_GATES_ENABLED", "false"
        ).lower()
        == "true"
    )
    default_timeout_seconds: int = field(
        default_factory=lambda: int(
            os.environ.get("APPROVAL_DEFAULT_TIMEOUT", "3600")
        )
    )
    auto_deny: bool = field(
        default_factory=lambda: os.environ.get(
            "APPROVAL_AUTO_DENY", "true"
        ).lower()
        == "true"
    )


@dataclass
class PolicySyncConfig:
    """Policy sync configuration."""

    enabled: bool = field(
        default_factory=lambda: os.environ.get(
            "POLICY_SYNC_ENABLED", "false"
        ).lower()
        == "true"
    )
    reconnect_max_retries: int = field(
        default_factory=lambda: int(
            os.environ.get("POLICY_SYNC_MAX_RETRIES", "5")
        )
    )
    reconnect_backoff_seconds: float = field(
        default_factory=lambda: float(
            os.environ.get("POLICY_SYNC_BACKOFF", "1.0")
        )
    )


@dataclass
class RiskScoringConfig:
    """Risk scoring configuration."""

    enabled: bool = field(
        default_factory=lambda: os.environ.get(
            "RISK_SCORING_ENABLED", "false"
        ).lower()
        == "true"
    )
    low_threshold: float = field(
        default_factory=lambda: float(
            os.environ.get("RISK_LOW_THRESHOLD", "0.3")
        )
    )
    high_threshold: float = field(
        default_factory=lambda: float(
            os.environ.get("RISK_HIGH_THRESHOLD", "0.7")
        )
    )
    violation_window_seconds: int = field(
        default_factory=lambda: int(
            os.environ.get("RISK_VIOLATION_WINDOW", "3600")
        )
    )


@dataclass
class SessionGrantsConfig:
    """Session grants configuration."""

    enabled: bool = field(
        default_factory=lambda: os.environ.get(
            "SESSION_GRANTS_ENABLED", "false"
        ).lower()
        == "true"
    )
    require_justification: bool = field(
        default_factory=lambda: os.environ.get(
            "SESSION_GRANTS_REQUIRE_JUSTIFICATION", "true"
        ).lower()
        == "true"
    )


def _default_workdir_root() -> Path:
    """Resolve COORDINATOR_WORKDIR_ROOT — repo root when unset.

    Default: ``Path(__file__).resolve().parents[2]`` (repo root when running
    from the source tree: agent-coordinator/src/config.py → parents[2] = repo).
    Override: set ``COORDINATOR_WORKDIR_ROOT`` env var to an absolute path.
    """
    raw = os.environ.get("COORDINATOR_WORKDIR_ROOT", "")
    if raw.strip():
        return Path(raw.strip()).resolve()
    # config.py lives at agent-coordinator/src/config.py.
    # parents[0] = src/, parents[1] = agent-coordinator/, parents[2] = repo root
    return Path(__file__).resolve().parents[2]


def resolve_workdir_path(*parts: str, root: Path | None = None) -> Path:
    """Join ``parts`` under the configured workdir root and assert containment.

    Raises:
        ValueError: if the resolved path escapes the configured root (path
            traversal attempt) or if any part fails basic sanity checks.

    This helper is shared by the saved-views and audit-event endpoints so the
    path-safety logic is implemented exactly once.
    """
    effective_root = (root or _default_workdir_root()).resolve()
    resolved = (effective_root / Path(*parts)).resolve()
    try:
        resolved.relative_to(effective_root)
    except ValueError:
        raise ValueError(
            f"Resolved path {resolved!r} escapes workdir root {effective_root!r}"
        )
    return resolved


@dataclass
class Config:
    """Complete configuration for Agent Coordinator."""

    supabase: SupabaseConfig | None
    agent: AgentConfig
    lock: LockConfig = field(default_factory=LockConfig.from_env)
    database: DatabaseConfig = field(default_factory=DatabaseConfig.from_env)
    guardrails: GuardrailsConfig = field(default_factory=GuardrailsConfig.from_env)
    profiles: ProfilesConfig = field(default_factory=ProfilesConfig.from_env)
    audit: AuditConfig = field(default_factory=AuditConfig.from_env)
    network_policy: NetworkPolicyConfig = field(
        default_factory=NetworkPolicyConfig.from_env
    )
    policy_engine: PolicyEngineConfig = field(
        default_factory=PolicyEngineConfig.from_env
    )
    api: ApiConfig = field(default_factory=ApiConfig.from_env)
    review_queue: ReviewQueueConfig = field(
        default_factory=ReviewQueueConfig.from_env
    )
    board: BoardConfig = field(default_factory=BoardConfig.from_env)
    cloudflare_access: CloudflareAccessConfig = field(
        default_factory=CloudflareAccessConfig.from_env
    )
    port_allocator: PortAllocatorConfig = field(
        default_factory=PortAllocatorConfig.from_env
    )
    approval: ApprovalConfig = field(default_factory=ApprovalConfig)
    policy_sync: PolicySyncConfig = field(default_factory=PolicySyncConfig)
    risk_scoring: RiskScoringConfig = field(default_factory=RiskScoringConfig)
    session_grants: SessionGrantsConfig = field(
        default_factory=SessionGrantsConfig
    )
    observability: ObservabilityConfig = field(
        default_factory=ObservabilityConfig.from_env
    )
    langfuse: LangfuseConfig = field(default_factory=LangfuseConfig.from_env)
    openbao: OpenBaoConfig = field(default_factory=OpenBaoConfig.from_env)
    active_profile: str | None = None
    transport: str = "none"
    _profile_data: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> Config:
        """Load complete configuration from environment variables.

        When a ``profiles/`` directory exists, loads the active deployment
        profile first (injecting values into ``os.environ`` as defaults)
        before reading the individual config sections.
        """
        # Apply deployment profile (injects defaults into os.environ).
        from src.profile_loader import apply_profile

        try:
            profile_data = apply_profile()
        except (FileNotFoundError, ValueError) as exc:
            profile_name = os.environ.get("COORDINATOR_PROFILE", "local")
            raise RuntimeError(
                f"Failed to load profile '{profile_name}': {exc}"
            ) from exc

        db_backend = os.environ.get("DB_BACKEND", "postgres")
        try:
            supabase_config: SupabaseConfig | None = SupabaseConfig.from_env()
        except ValueError:
            if db_backend == "postgres":
                supabase_config = None
            else:
                raise

        active_profile: str | None = None
        transport = os.environ.get("COORDINATION_TRANSPORT", "none")
        if profile_data is not None:
            active_profile = os.environ.get("COORDINATOR_PROFILE", "local")

        return cls(
            supabase=supabase_config,
            agent=AgentConfig.from_env(),
            lock=LockConfig.from_env(),
            database=DatabaseConfig.from_env(),
            guardrails=GuardrailsConfig.from_env(),
            profiles=ProfilesConfig.from_env(),
            audit=AuditConfig.from_env(),
            network_policy=NetworkPolicyConfig.from_env(),
            policy_engine=PolicyEngineConfig.from_env(),
            api=ApiConfig.from_env(),
            review_queue=ReviewQueueConfig.from_env(),
            board=BoardConfig.from_env(),
            cloudflare_access=CloudflareAccessConfig.from_env(),
            port_allocator=PortAllocatorConfig.from_env(),
            openbao=OpenBaoConfig.from_env(),
            active_profile=active_profile,
            transport=transport,
            _profile_data=profile_data or {},
        )


# Global config instance (lazy-loaded)
_config: Config | None = None


def get_config() -> Config:
    """Get the global configuration instance."""
    global _config
    if _config is None:
        _config = Config.from_env()
    return _config


def reset_config() -> None:
    """Reset the global configuration (for testing)."""
    global _config
    _config = None
