"""Tests for the coordination HTTP API (src/coordination_api.py)."""

from __future__ import annotations

import asyncio
import threading
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from src.coordination_api import (
    create_coordination_api,
    resolve_identity,
)

# =============================================================================
# Fixtures
# =============================================================================

_TEST_KEY = "test-key-001"


@pytest.fixture()
def _api_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patch config so the API accepts our test key."""
    from src.config import reset_config

    monkeypatch.setenv("SUPABASE_URL", "http://localhost:54321")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "test-service-key")
    monkeypatch.setenv("COORDINATION_API_KEYS", _TEST_KEY)
    monkeypatch.setenv("COORDINATION_API_KEY_IDENTITIES", "{}")

    reset_config()

    yield  # type: ignore[misc]

    reset_config()


@pytest.fixture()
def client(_api_config: None) -> TestClient:
    app = create_coordination_api()
    return TestClient(app)


def _auth_headers() -> dict[str, str]:
    return {"X-API-Key": _TEST_KEY}


# =============================================================================
# Auth tests
# =============================================================================


def test_missing_api_key_returns_401(client: TestClient) -> None:
    response = client.post(
        "/locks/acquire",
        json={
            "file_path": "src/main.py",
            "agent_id": "agent-1",
            "agent_type": "codex",
        },
    )
    assert response.status_code == 401


def test_invalid_api_key_returns_401(client: TestClient) -> None:
    response = client.post(
        "/locks/acquire",
        headers={"X-API-Key": "wrong-key"},
        json={
            "file_path": "src/main.py",
            "agent_id": "agent-1",
            "agent_type": "codex",
        },
    )
    assert response.status_code == 401


def test_bao_snapshot_is_only_allowlist_and_ready_uses_same_state(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src import coordination_api
    from src.config import get_config
    from src.openbao_identity import IdentityRuntime

    cfg = get_config()
    cfg.openbao.addr = "http://bao.test:8200"
    reader_keys = {"agent": "bao-key"}

    class Reader:
        def ensure_session(self, *_args: object) -> None:
            pass

        def read_agent_key(self, _name: str) -> str:
            return reader_keys["agent"]

    from src.agents_config import AgentEntry

    agent = AgentEntry(name="agent", type="codex", profile="agent", trust_level=1,
                       transport="mcp", capabilities=[], description="", api_key="${STATIC}")
    runtime = IdentityRuntime(lambda: Reader(), lambda: [agent])
    monkeypatch.setattr(coordination_api, "_identity_runtime", runtime)
    cfg.api.api_key_identities["override-key"] = {"agent_id": "wrong", "agent_type": "codex"}
    cfg.api.api_keys.append("override-key")
    assert client.get("/ready").status_code == 503
    assert client.get("/ready").json()["identity"] == "degraded"
    for key in (_TEST_KEY, "override-key"):
        assert client.post("/locks/acquire", headers={"X-API-Key": key}, json={
            "file_path": "x", "agent_id": "agent", "agent_type": "codex"
        }).status_code == 401

    runtime.reload()
    assert client.get("/ready").json()["identity"] == "ready"
    assert client.get("/ready").status_code == 200
    assert coordination_api._principal_for_api_key("bao-key")["agent_id"] == "agent"
    with pytest.raises(HTTPException) as denied:
        coordination_api._principal_for_api_key("override-key")
    assert denied.value.status_code == 401

    reader_keys["agent"] = ""
    runtime.reload()
    degraded = client.get("/ready")
    assert degraded.status_code == 200
    assert degraded.json()["identity"] == "degraded"


async def _refused(**_kwargs: Any) -> None:
    raise ConnectionRefusedError


async def _unresponsive(**_kwargs: Any) -> None:
    await asyncio.sleep(60)


@pytest.fixture()
def postgres_client(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """`client` with a DSN set; without one the database check is skipped."""
    from src.config import reset_config

    monkeypatch.setenv("DB_BACKEND", "postgres")
    monkeypatch.setenv("POSTGRES_DSN", "postgresql://user:pass@db.test:5432/coordinator")
    monkeypatch.delenv("BAO_ADDR", raising=False)
    reset_config()
    return client


def test_health_and_ready_report_a_reachable_database(
    postgres_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    connect = AsyncMock()
    monkeypatch.setattr("asyncpg.connect", connect)
    for path in ("/health", "/ready"):
        response = postgres_client.get(path)
        assert response.status_code == 200, path
        assert response.json()["status"] == "ok", path
        assert response.json()["db"] == "connected", path
    assert connect.await_count == 2


@pytest.mark.parametrize("connect", [_refused, _unresponsive])
@pytest.mark.parametrize(("path", "status_code"), [("/health", 200), ("/ready", 503)])
def test_only_ready_fails_without_the_database(
    postgres_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    connect: Any,
    path: str,
    status_code: int,
) -> None:
    """/health stays 200 so a database fault cannot fail a liveness check. A
    monitor that reads only its status code misses a dead database."""
    monkeypatch.setattr("asyncpg.connect", connect)
    response = postgres_client.get(path)
    assert response.status_code == status_code
    assert response.json()["status"] == "degraded"
    assert response.json()["db"] == "unreachable"


@pytest.mark.parametrize("path", ["/health", "/ready"])
def test_the_database_gets_two_seconds_to_connect(
    postgres_client: TestClient, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """Reads the limit instead of timing it, so a busy machine cannot fail this.
    The unresponsive case above shows that the limit takes effect."""
    limits: list[float | None] = []
    wait_for = asyncio.wait_for

    async def expire_at_once(awaitable: Any, timeout: float | None) -> Any:
        limits.append(timeout)
        return await wait_for(awaitable, 0.01)

    monkeypatch.setattr(asyncio, "wait_for", expire_at_once)
    monkeypatch.setattr("asyncpg.connect", _unresponsive)
    assert postgres_client.get(path).json()["db"] == "unreachable"
    assert limits == [2.0]


@pytest.mark.parametrize("path", ["/health", "/ready"])
def test_without_a_dsn_the_database_is_not_checked(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """`db: connected` is then a default and says nothing about a database."""
    from src.config import reset_config

    monkeypatch.setenv("DB_BACKEND", "postgres")
    monkeypatch.setenv("POSTGRES_DSN", "")
    monkeypatch.delenv("BAO_ADDR", raising=False)
    reset_config()
    connect = AsyncMock()
    monkeypatch.setattr("asyncpg.connect", connect)
    assert client.get(path).json()["db"] == "connected"
    connect.assert_not_awaited()


def test_ready_can_fail_with_a_reachable_database(
    postgres_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The 503 alone does not say that the database is down; `db` does."""
    from src import coordination_api
    from src.config import get_config

    connect = AsyncMock()
    monkeypatch.setattr("asyncpg.connect", connect)
    monkeypatch.setattr(coordination_api, "_identity_runtime", None)
    monkeypatch.setattr(type(get_config().openbao), "is_enabled", lambda _self: True)
    response = postgres_client.get("/ready")
    connect.assert_awaited_once()
    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["db"] == "connected"
    assert response.json()["identity"] == "degraded"


def test_resolve_identity_blocks_spoofed_agent_id() -> None:
    principal: dict[str, Any] = {"agent_id": "bound-agent", "agent_type": "codex"}
    with pytest.raises(HTTPException) as exc_info:
        resolve_identity(principal, "different-agent", "codex")
    assert exc_info.value.status_code == 403
    assert "agent_id" in str(exc_info.value.detail)


def test_resolve_identity_blocks_spoofed_agent_type() -> None:
    principal: dict[str, Any] = {"agent_id": "agent-1", "agent_type": "codex"}
    with pytest.raises(HTTPException) as exc_info:
        resolve_identity(principal, "agent-1", "claude_code")
    assert exc_info.value.status_code == 403
    assert "agent_type" in str(exc_info.value.detail)


def test_resolve_identity_uses_bound_values() -> None:
    principal: dict[str, Any] = {"agent_id": "bound-agent", "agent_type": "codex"}
    agent_id, agent_type = resolve_identity(principal, None, None)
    assert agent_id == "bound-agent"
    assert agent_type == "codex"


def test_resolve_identity_falls_back_to_request() -> None:
    principal: dict[str, Any] = {"agent_id": None, "agent_type": None}
    agent_id, agent_type = resolve_identity(principal, "req-agent", "req-type")
    assert agent_id == "req-agent"
    assert agent_type == "req-type"


def test_resolve_identity_defaults_to_cloud_agent() -> None:
    principal: dict[str, Any] = {"agent_id": None, "agent_type": None}
    agent_id, agent_type = resolve_identity(principal, None, None)
    assert agent_id == "cloud-agent"
    assert agent_type == "cloud_agent"


def test_local_trust_boundary_returns_403_and_failed_audit(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A local-provider refusal is structured, forbidden, and auditable."""
    from src.agents_config import LocalProviderTrustBoundaryError

    def _refuse(*args: Any, **kwargs: Any) -> None:
        raise LocalProviderTrustBoundaryError("architect", phase="PLAN")

    audit = AsyncMock()
    monkeypatch.setattr("src.agents_config.resolve_archetype_for_phase", _refuse)
    monkeypatch.setattr("src.audit._audit_service", audit)

    response = client.post(
        "/archetypes/resolve_for_phase",
        headers=_auth_headers(),
        json={"phase": "PLAN", "provider": "local", "signals": {}},
    )

    assert response.status_code == 403
    detail = response.json()["detail"]
    assert detail["provider"] == "local"
    assert detail["archetype"] == "architect"
    assert set(detail["permitted_archetypes"]) == {
        "runner",
        "analyst",
        "documenter",
        "validator",
    }
    audit.log_operation.assert_awaited_once()
    call = audit.log_operation.await_args.kwargs
    assert call["operation"] == "resolve_archetype_for_phase"
    assert call["success"] is False
    assert call["result"]["refusal"] == "local_provider_trust_boundary"


@pytest.mark.asyncio
async def test_phase_resolution_does_not_block_api_event_loop(
    _api_config: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sync resolver may self-call this API, so the event loop must stay free."""
    from src.agents_config import ResolvedArchetype

    loop_progressed = threading.Event()
    saw_progress_during_resolution = False

    def _resolve(*_args: Any, **_kwargs: Any) -> ResolvedArchetype:
        nonlocal saw_progress_during_resolution
        saw_progress_during_resolution = loop_progressed.wait(timeout=0.2)
        return ResolvedArchetype(
            model="qwen/qwen3-coder",
            system_prompt="Implement the task.",
            archetype="implementer",
            reasons=["adaptive routing selected"],
            provider="openrouter",
            write_capable=True,
        )

    monkeypatch.setattr("src.agents_config.resolve_archetype_for_phase", _resolve)
    monkeypatch.setattr("src.audit._audit_service", AsyncMock())
    app = create_coordination_api()

    asyncio.get_running_loop().call_later(0.01, loop_progressed.set)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as async_client:
        response = await async_client.post(
            "/archetypes/resolve_for_phase",
            headers=_auth_headers(),
            json={"phase": "IMPLEMENT", "signals": {}},
        )

    assert response.status_code == 200
    assert saw_progress_during_resolution is True


# =============================================================================
# Lock endpoint tests
# =============================================================================


def test_acquire_lock_delegates_to_service(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.locks import LockResult

    mock_service = AsyncMock()
    mock_service.acquire.return_value = LockResult(
        success=True,
        action="acquired",
        file_path="src/main.py",
        expires_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())

    import src.locks

    monkeypatch.setattr(src.locks, "_lock_service", mock_service)

    response = client.post(
        "/locks/acquire",
        headers=_auth_headers(),
        json={
            "file_path": "src/main.py",
            "agent_id": "agent-1",
            "agent_type": "codex",
            "ttl_minutes": 30,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["action"] == "acquired"
    mock_service.acquire.assert_called_once()


def test_release_lock_delegates_to_service(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.locks import LockResult

    mock_service = AsyncMock()
    mock_service.release.return_value = LockResult(
        success=True,
        action="released",
        file_path="src/main.py",
    )
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())

    import src.locks

    monkeypatch.setattr(src.locks, "_lock_service", mock_service)

    response = client.post(
        "/locks/release",
        headers=_auth_headers(),
        json={"file_path": "src/main.py", "agent_id": "agent-1"},
    )
    assert response.status_code == 200
    assert response.json()["success"] is True


def test_lock_status_returns_unlocked(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_service = AsyncMock()
    mock_service.check.return_value = []

    import src.locks

    monkeypatch.setattr(src.locks, "_lock_service", mock_service)

    response = client.get("/locks/status/src/main.py")
    assert response.status_code == 200
    assert response.json()["locked"] is False


def test_lock_status_returns_locked(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.locks import Lock

    now = datetime(2026, 1, 1, tzinfo=UTC)
    mock_service = AsyncMock()
    mock_service.check.return_value = [
        Lock(
            file_path="src/main.py",
            locked_by="agent-1",
            agent_type="codex",
            locked_at=now,
            expires_at=now,
            reason="testing",
        )
    ]

    import src.locks

    monkeypatch.setattr(src.locks, "_lock_service", mock_service)

    response = client.get("/locks/status/src/main.py")
    assert response.status_code == 200
    data = response.json()
    assert data["locked"] is True
    assert data["lock"]["locked_by"] == "agent-1"


def test_list_locks_by_agent_uses_resolved_identity(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_service = AsyncMock()
    mock_service.check.return_value = []
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())

    import src.locks

    monkeypatch.setattr(src.locks, "_lock_service", mock_service)
    response = client.get(
        "/locks",
        headers=_auth_headers(),
        params={"agent_id": "agent-1"},
    )

    assert response.status_code == 200
    assert response.json() == {"locks": []}
    mock_service.check.assert_awaited_once_with(locked_by="agent-1")


def test_release_locks_by_agent_uses_resolved_identity(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_service = AsyncMock()
    mock_service.release_by_agent.return_value = {
        "success": True,
        "released_count": 2,
    }
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())

    import src.locks

    monkeypatch.setattr(src.locks, "_lock_service", mock_service)
    response = client.post(
        "/locks/release-by-agent",
        headers=_auth_headers(),
        json={"agent_id": "agent-1"},
    )

    assert response.status_code == 200
    assert response.json()["released_count"] == 2
    mock_service.release_by_agent.assert_awaited_once_with("agent-1")


@pytest.mark.parametrize(
    ("method", "path", "request_kwargs"),
    [
        ("get", "/locks", {"params": {"agent_id": "other-agent"}}),
        (
            "post",
            "/locks/release-by-agent",
            {"json": {"agent_id": "other-agent"}},
        ),
    ],
)
def test_lock_by_agent_endpoints_reject_bound_identity_mismatch(
    _api_config: None,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
    request_kwargs: dict[str, Any],
) -> None:
    from src.config import reset_config

    monkeypatch.setenv(
        "COORDINATION_API_KEY_IDENTITIES",
        '{"test-key-001":{"agent_id":"bound-agent","agent_type":"codex"}}',
    )
    reset_config()
    with TestClient(create_coordination_api()) as bound_client:
        response = getattr(bound_client, method)(
            path, headers=_auth_headers(), **request_kwargs
        )

    assert response.status_code == 403


# =============================================================================
# Memory endpoint tests
# =============================================================================


def test_store_memory_delegates_to_service(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.memory import MemoryResult

    mock_service = AsyncMock()
    mock_service.remember.return_value = MemoryResult(
        success=True, memory_id="mem-123", action="created"
    )
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())

    import src.memory

    monkeypatch.setattr(src.memory, "_memory_service", mock_service)

    response = client.post(
        "/memory/store",
        headers=_auth_headers(),
        json={
            "agent_id": "agent-1",
            "event_type": "discovery",
            "summary": "Found a pattern",
        },
    )
    assert response.status_code == 200
    assert response.json()["success"] is True
    assert response.json()["memory_id"] == "mem-123"


def test_query_memories_delegates_to_service(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.memory import RecallResult

    mock_service = AsyncMock()
    mock_service.recall.return_value = RecallResult(memories=[])
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())

    import src.memory

    monkeypatch.setattr(src.memory, "_memory_service", mock_service)

    response = client.post(
        "/memory/query",
        headers=_auth_headers(),
        json={"agent_id": "agent-1", "limit": 5},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["memories"] == []
    # AXI-aligned envelope: definitive empty state + truncation flag.
    assert body["count"] == 0
    assert body["truncated"] is False


# =============================================================================
# Work queue endpoint tests
# =============================================================================


def test_claim_work_delegates_to_service(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.work_queue import ClaimResult

    mock_service = AsyncMock()
    mock_service.claim.return_value = ClaimResult(
        success=True,
        task_id=UUID("12345678-1234-1234-1234-123456789abc"),
        task_type="test",
        description="Run tests",
    )
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())

    import src.work_queue

    monkeypatch.setattr(src.work_queue, "_work_queue_service", mock_service)

    response = client.post(
        "/work/claim",
        headers=_auth_headers(),
        json={"agent_id": "agent-1", "agent_type": "codex", "task_types": ["test"]},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["task_type"] == "test"


def test_claim_work_uses_authenticated_fallback_identity_when_body_omits_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.work_queue import ClaimResult

    mock_service = AsyncMock()
    mock_service.claim.return_value = ClaimResult(success=False, reason="empty")
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())

    import src.work_queue

    monkeypatch.setattr(src.work_queue, "_work_queue_service", mock_service)

    response = client.post(
        "/work/claim",
        headers=_auth_headers(),
        json={"task_types": ["vendor-dispatch-correlation"]},
    )

    assert response.status_code == 200
    mock_service.claim.assert_awaited_once_with(
        agent_id="cloud-agent",
        agent_type="cloud_agent",
        task_types=["vendor-dispatch-correlation"],
    )


def test_complete_work_delegates_to_service(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.work_queue import CompleteResult

    task_uuid = UUID("12345678-1234-1234-1234-123456789abc")
    mock_service = AsyncMock()
    mock_service.complete.return_value = CompleteResult(
        success=True, status="completed", task_id=task_uuid
    )
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())

    import src.work_queue

    monkeypatch.setattr(src.work_queue, "_work_queue_service", mock_service)

    response = client.post(
        "/work/complete",
        headers=_auth_headers(),
        json={
            "task_id": str(task_uuid),
            "agent_id": "agent-1",
            "success": True,
            "result": {"ok": True},
        },
    )
    assert response.status_code == 200
    assert response.json()["success"] is True
    assert response.json()["status"] == "completed"


def test_complete_work_passes_resolved_identity_when_body_omits_agent_id(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.work_queue import CompleteResult

    task_uuid = UUID("12345678-1234-1234-1234-123456789abc")
    mock_service = AsyncMock()
    mock_service.complete.return_value = CompleteResult(
        success=True, status="completed", task_id=task_uuid
    )
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())

    import src.work_queue

    monkeypatch.setattr(src.work_queue, "_work_queue_service", mock_service)

    response = client.post(
        "/work/complete",
        headers=_auth_headers(),
        json={"task_id": str(task_uuid), "success": True, "result": {"ok": True}},
    )

    assert response.status_code == 200
    mock_service.complete.assert_awaited_once_with(
        task_id=task_uuid,
        success=True,
        result={"ok": True},
        error_message=None,
        agent_id="cloud-agent",
    )


def test_complete_work_rejects_malformed_task_id(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = AsyncMock()
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())
    monkeypatch.setattr("src.work_queue._work_queue_service", service)

    response = client.post(
        "/work/complete",
        headers=_auth_headers(),
        json={"task_id": "not-a-uuid", "success": False},
    )
    assert response.status_code == 400


def test_submit_work_delegates_to_service(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.work_queue import SubmitResult

    task_uuid = UUID("12345678-1234-1234-1234-123456789abc")
    mock_service = AsyncMock()
    mock_service.submit.return_value = SubmitResult(success=True, task_id=task_uuid)
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())

    import src.work_queue

    monkeypatch.setattr(src.work_queue, "_work_queue_service", mock_service)

    response = client.post(
        "/work/submit",
        headers=_auth_headers(),
        json={
            "task_type": "test",
            "task_description": "Run tests",
            "priority": 4,
        },
    )
    assert response.status_code == 200
    assert response.json()["success"] is True


def test_submit_work_atomic_claim_uses_server_resolved_identity(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.work_queue import SubmitResult

    task_uuid = UUID("12345678-1234-1234-1234-123456789abc")
    mock_service = AsyncMock()
    mock_service.submit.return_value = SubmitResult(
        success=True,
        task_id=task_uuid,
        status="claimed",
    )
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())

    import src.work_queue

    monkeypatch.setattr(src.work_queue, "_work_queue_service", mock_service)
    response = client.post(
        "/work/submit",
        headers=_auth_headers(),
        json={
            "task_type": "vendor-dispatch-correlation",
            "task_description": "Track async dispatch",
            "claim_immediately": True,
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "claimed"
    assert mock_service.submit.await_args.kwargs["claim_immediately"] is True
    assert (
        mock_service.submit.await_args.kwargs["claimant_agent_id"]
        == "cloud-agent"
    )
    assert (
        mock_service.submit.await_args.kwargs["claimant_agent_type"]
        == "cloud_agent"
    )


def test_projection_submit_exposes_additive_result(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.work_queue import SubmitResult

    task_uuid = UUID("12345678-1234-1234-1234-123456789abc")
    mock_service = AsyncMock()
    mock_service.submit.return_value = SubmitResult(
        success=True, task_id=task_uuid, created=False, deduplicated=True, status="pending"
    )
    authorize = AsyncMock()
    monkeypatch.setattr("src.coordination_api.authorize_operation", authorize)
    import src.work_queue

    monkeypatch.setattr(src.work_queue, "_work_queue_service", mock_service)
    response = client.post(
        "/work/submit",
        headers=_auth_headers(),
        json={
            "task_type": "implement",
            "task_description": "project",
            "projection_key": {
                "change_id": "projection-change",
                "phase": "IMPLEMENT",
                "transition_sequence": 3,
            },
        },
    )
    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "task_id": str(task_uuid),
        "created": False,
        "deduplicated": True,
        "status": "pending",
        "cancelled_task_ids": [],
    }
    assert authorize.await_args.kwargs["operation"] == "publish_work_projection"
    assert authorize.await_args.kwargs["resource"] == "projection-change"
    assert authorize.await_args.kwargs["context"]["change_id"] == "projection-change"


@pytest.mark.parametrize("path", ["/work/submit", "/work/reconcile"])
def test_standard_trust_cannot_publish_projection(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    mock_service = AsyncMock()
    import src.work_queue

    monkeypatch.setattr(src.work_queue, "_work_queue_service", mock_service)
    response = client.post(
        path,
        headers=_auth_headers(),
        json={
            "task_type": "issue",
            "task_description": "poison victim projection",
            "projection_key": {
                "change_id": "victim-change",
                "phase": "DONE",
                "transition_sequence": 2147483647,
            },
        },
    )

    assert response.status_code == 403
    mock_service.submit.assert_not_awaited()
    mock_service.reconcile_projection.assert_not_awaited()


def test_reconcile_authorizes_projection_publish_and_returns_cancellations(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.work_queue import ReconcileResult

    authorize = AsyncMock()
    task_uuid = UUID(int=9)
    mock_service = AsyncMock()
    mock_service.reconcile_projection.return_value = ReconcileResult(
        success=True,
        task_id=task_uuid,
        created=True,
        deduplicated=False,
        status="pending",
        cancelled_task_ids=[UUID(int=2)],
    )
    monkeypatch.setattr("src.coordination_api.authorize_operation", authorize)
    import src.work_queue

    monkeypatch.setattr(src.work_queue, "_work_queue_service", mock_service)
    response = client.post(
        "/work/reconcile",
        headers=_auth_headers(),
        json={
            "task_type": "implement",
            "task_description": "resume",
            "projection_key": {
                "change_id": "projection-change",
                "phase": "IMPLEMENT",
                "transition_sequence": 4,
            },
        },
    )
    assert response.status_code == 200
    assert response.json()["cancelled_task_ids"] == [str(UUID(int=2))]
    assert authorize.await_args.kwargs["operation"] == "publish_work_projection"
    assert authorize.await_args.kwargs["resource"] == "projection-change"
    assert authorize.await_args.kwargs["context"]["change_id"] == "projection-change"
    assert authorize.await_args.kwargs["context"]["mode"] == "reconcile"


@pytest.mark.parametrize("reason", ["stale_projection", "projection_mode_mismatch"])
def test_projection_conflict_returns_409_problem(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    from src.work_queue import SubmitResult

    mock_service = AsyncMock()
    mock_service.submit.return_value = SubmitResult(success=False, reason=reason)
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())
    import src.work_queue

    monkeypatch.setattr(src.work_queue, "_work_queue_service", mock_service)
    response = client.post(
        "/work/submit",
        headers=_auth_headers(),
        json={
            "task_type": "implement",
            "task_description": "stale",
            "projection_key": {
                "change_id": "projection-change",
                "phase": "IMPLEMENT",
                "transition_sequence": 1,
            },
        },
    )
    assert response.status_code == 409
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["type"].endswith(f":{reason}")


# =============================================================================
# Policy denial test
# =============================================================================


def test_policy_denial_returns_403(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def deny(*_args: Any, **_kwargs: Any) -> None:
        raise HTTPException(status_code=403, detail="denied-by-policy")

    monkeypatch.setattr("src.coordination_api.authorize_operation", deny)

    response = client.post(
        "/work/claim",
        headers=_auth_headers(),
        json={"agent_id": "agent-1", "agent_type": "codex", "task_types": ["test"]},
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "denied-by-policy"


# =============================================================================
# Health endpoint test
# =============================================================================


def test_health_endpoint(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "version" in data


# =============================================================================
# Guardrails endpoint test
# =============================================================================


def test_guardrails_check_delegates_to_service(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.guardrails import GuardrailResult

    mock_service = AsyncMock()
    mock_service.check_operation.return_value = GuardrailResult(
        safe=True, violations=[]
    )
    authorize = AsyncMock()
    monkeypatch.setattr("src.coordination_api.authorize_operation", authorize)
    monkeypatch.setattr(
        "src.coordination_api.resolve_trust_level",
        AsyncMock(return_value=2),
    )

    import src.guardrails

    monkeypatch.setattr(src.guardrails, "_guardrails_service", mock_service)

    response = client.post(
        "/guardrails/check",
        headers=_auth_headers(),
        json={"operation_text": "echo hello"},
    )
    assert response.status_code == 200
    assert response.json()["safe"] is True
    authorize.assert_called_once()
    mock_service.check_operation.assert_called_once_with(
        operation_text="echo hello",
        file_paths=None,
        agent_id="cloud-agent",
        agent_type="cloud_agent",
        trust_level=2,
    )


# =============================================================================
# Profiles endpoint test
# =============================================================================


def test_profiles_me_delegates_to_service(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.profiles import AgentProfile, ProfileResult

    mock_service = AsyncMock()
    mock_service.get_profile.return_value = ProfileResult(
        success=True,
        profile=AgentProfile(
            id="prof-1",
            name="cloud-agent",
            agent_type="cloud_agent",
            trust_level=2,
            allowed_operations=["acquire_lock"],
            blocked_operations=[],
            max_file_modifications=50,
        ),
        source="default",
    )

    import src.profiles

    monkeypatch.setattr(src.profiles, "_profiles_service", mock_service)

    response = client.get("/profiles/me", headers=_auth_headers())
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["profile"]["trust_level"] == 2


# =============================================================================
# Handoff endpoint tests
# =============================================================================


def test_write_handoff_resolves_missing_identity_from_api_key(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Clients may omit identity fields and let API-key binding resolve them."""
    from src.handoffs import WriteHandoffResult

    mock_service = AsyncMock()
    mock_service.write.return_value = WriteHandoffResult(success=True)

    import src.handoffs

    monkeypatch.setattr(src.handoffs, "_handoff_service", mock_service)

    response = client.post(
        "/handoffs/write",
        headers=_auth_headers(),
        json={
            "summary": "Session ended.",
            "decisions": [{"summary": "preserve structured decision"}],
            "relevant_files": [{"path": "agent-coordinator/src/handoffs.py"}],
        },
    )

    assert response.status_code == 200
    assert response.json()["success"] is True
    mock_service.write.assert_awaited_once_with(
        summary="Session ended.",
        agent_name="cloud-agent",
        agent_type="cloud_agent",
        session_id=None,
        completed_work=None,
        in_progress=None,
        decisions=[{"summary": "preserve structured decision"}],
        next_steps=None,
        relevant_files=[{"path": "agent-coordinator/src/handoffs.py"}],
    )


# =============================================================================
# Audit endpoint test
# =============================================================================


def test_audit_query_delegates_to_service(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_service = AsyncMock()
    mock_service.query.return_value = []

    import src.audit

    monkeypatch.setattr(src.audit, "_audit_service", mock_service)

    response = client.get("/audit", headers=_auth_headers())
    assert response.status_code == 200
    body = response.json()
    assert body["entries"] == []
    # AXI-aligned envelope: definitive empty state + truncation flag.
    assert body["count"] == 0
    assert body["truncated"] is False
    # Truncation detection fetches limit+1 from the service (default limit 20).
    assert mock_service.query.await_args.kwargs["limit"] == 21


# =============================================================================
# Identity spoofing integration test
# =============================================================================


def test_acquire_lock_rejects_identity_spoofing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """API key bound to one agent cannot be used to act as another."""
    from src.config import reset_config

    reset_config()
    monkeypatch.setenv("SUPABASE_URL", "http://localhost:54321")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "test-service-key")
    monkeypatch.setenv("COORDINATION_API_KEYS", _TEST_KEY)
    monkeypatch.setenv(
        "COORDINATION_API_KEY_IDENTITIES",
        '{"' + _TEST_KEY + '": {"agent_id": "bound-agent", "agent_type": "codex"}}',
    )
    reset_config()

    app = create_coordination_api()
    test_client = TestClient(app)

    response = test_client.post(
        "/locks/acquire",
        headers=_auth_headers(),
        json={
            "file_path": "src/main.py",
            "agent_id": "different-agent",
            "agent_type": "codex",
        },
    )
    assert response.status_code == 403
    assert "agent_id" in response.json()["detail"]

    reset_config()


def test_discovery_register_uses_api_key_identity_when_body_omits_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A bound API key can register without client-supplied agent_id."""
    from src.config import reset_config
    from src.discovery import RegisterResult

    reset_config()
    monkeypatch.setenv("SUPABASE_URL", "http://localhost:54321")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "test-service-key")
    monkeypatch.setenv("COORDINATION_API_KEYS", _TEST_KEY)
    monkeypatch.setenv(
        "COORDINATION_API_KEY_IDENTITIES",
        '{"' + _TEST_KEY + '": {"agent_id": "bound-agent", "agent_type": "codex"}}',
    )
    reset_config()

    mock_service = AsyncMock()
    mock_service.register.return_value = RegisterResult(
        success=True,
        session_id="session-1",
    )
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())

    import src.discovery

    monkeypatch.setattr(src.discovery, "_discovery_service", mock_service)

    app = create_coordination_api()
    test_client = TestClient(app)

    response = test_client.post(
        "/discovery/register",
        headers=_auth_headers(),
        json={"capabilities": ["coding"], "current_task": "testing"},
    )

    assert response.status_code == 200
    assert response.json()["success"] is True
    mock_service.register.assert_awaited_once()
    assert mock_service.register.await_args.kwargs["agent_id"] == "bound-agent"
    assert mock_service.register.await_args.kwargs["agent_type"] == "codex"

    reset_config()


# =============================================================================
# Fail-loud trust resolution (design D3)
# =============================================================================


def _profile_result(
    *,
    success: bool,
    trust_level: int = 3,
    enabled: bool = True,
) -> Any:
    from src.profiles import AgentProfile, ProfileResult

    profile = None
    if success:
        profile = AgentProfile(
            id="profile-1",
            name="grok_local",
            agent_type="grok",
            trust_level=trust_level,
            enabled=enabled,
        )
    return ProfileResult(success=success, profile=profile, source="default")


@pytest.mark.asyncio
async def test_unknown_principal_gets_default_trust(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A principal absent from agents.yaml still defaults low (unchanged)."""
    from src.config import reset_config
    from src.coordination_api import resolve_trust_level

    monkeypatch.setenv("PROFILES_DEFAULT_TRUST", "2")
    reset_config()

    monkeypatch.setattr(
        "src.agents_config.get_agent_config", lambda _agent_id: None
    )
    service = AsyncMock()
    service.get_profile.return_value = _profile_result(success=False)
    monkeypatch.setattr("src.profiles._profiles_service", service)

    assert await resolve_trust_level("env-var-agent", "codex") == 2
    reset_config()


@pytest.mark.asyncio
async def test_unknown_principal_default_on_lookup_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.config import reset_config
    from src.coordination_api import resolve_trust_level

    monkeypatch.setenv("PROFILES_DEFAULT_TRUST", "2")
    reset_config()

    monkeypatch.setattr(
        "src.agents_config.get_agent_config", lambda _agent_id: None
    )
    service = AsyncMock()
    service.get_profile.side_effect = RuntimeError("db down")
    monkeypatch.setattr("src.profiles._profiles_service", service)

    assert await resolve_trust_level("env-var-agent", "codex") == 2
    reset_config()


def _registry_entry() -> Any:
    from src.agents_config import AgentEntry

    return AgentEntry(
        name="grok-local",
        type="grok",
        profile="grok_local",
        trust_level=3,
        transport="mcp",
        capabilities=["lock"],
        description="d",
    )


@pytest.mark.asyncio
async def test_registry_agent_missing_profile_fails_loud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A declared agent with no profile row is a 500-class configuration fault."""
    from src.coordination_api import TrustResolutionError, resolve_trust_level

    monkeypatch.setattr(
        "src.agents_config.get_agent_config", lambda _agent_id: _registry_entry()
    )
    service = AsyncMock()
    service.get_profile.return_value = _profile_result(success=False)
    monkeypatch.setattr("src.profiles._profiles_service", service)

    audit = AsyncMock()
    monkeypatch.setattr("src.audit._audit_service", audit)

    with pytest.raises(TrustResolutionError) as excinfo:
        await resolve_trust_level("grok-local", "grok")

    assert excinfo.value.status_code == 500
    assert "grok_local" in str(excinfo.value.detail)
    audit.log_operation.assert_awaited_once()
    assert (
        audit.log_operation.await_args.kwargs["operation"]
        == "trust_resolution_failed"
    )
    assert audit.log_operation.await_args.kwargs["success"] is False


@pytest.mark.asyncio
async def test_registry_agent_disabled_profile_fails_loud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.coordination_api import TrustResolutionError, resolve_trust_level

    monkeypatch.setattr(
        "src.agents_config.get_agent_config", lambda _agent_id: _registry_entry()
    )
    service = AsyncMock()
    service.get_profile.return_value = _profile_result(success=True, enabled=False)
    monkeypatch.setattr("src.profiles._profiles_service", service)
    monkeypatch.setattr("src.audit._audit_service", AsyncMock())

    with pytest.raises(TrustResolutionError, match="disabled"):
        await resolve_trust_level("grok-local", "grok")


@pytest.mark.asyncio
async def test_registry_agent_lookup_error_fails_loud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.coordination_api import TrustResolutionError, resolve_trust_level

    monkeypatch.setattr(
        "src.agents_config.get_agent_config", lambda _agent_id: _registry_entry()
    )
    service = AsyncMock()
    service.get_profile.side_effect = RuntimeError("db down")
    monkeypatch.setattr("src.profiles._profiles_service", service)
    monkeypatch.setattr("src.audit._audit_service", AsyncMock())

    with pytest.raises(TrustResolutionError, match="profile lookup failed"):
        await resolve_trust_level("grok-local", "grok")


@pytest.mark.asyncio
async def test_registry_agent_with_healthy_profile_resolves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.coordination_api import resolve_trust_level

    monkeypatch.setattr(
        "src.agents_config.get_agent_config", lambda _agent_id: _registry_entry()
    )
    service = AsyncMock()
    service.get_profile.return_value = _profile_result(success=True, trust_level=3)
    monkeypatch.setattr("src.profiles._profiles_service", service)

    assert await resolve_trust_level("grok-local", "grok") == 3


# =============================================================================
# Startup registry projection wiring (design D1/D3)
# =============================================================================
#
# tests/conftest.py disables PROFILE_SYNC_ENABLED for the suite so that app
# construction does not attempt the projection against the fake Supabase URL.
# These two tests re-enable it and pin the wiring itself, so the conftest
# default cannot quietly leave the fail-loud contract untested.


@pytest.mark.asyncio
async def test_lifespan_runs_registry_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    """Startup invokes the registry projection when sync is enabled."""
    monkeypatch.delenv("PROFILE_SYNC_ENABLED", raising=False)
    monkeypatch.setattr("src.migrations.ensure_schema", AsyncMock(return_value=[]))
    sync = AsyncMock()
    monkeypatch.setattr("src.agents_config.sync_profiles", sync)

    with TestClient(create_coordination_api()):
        pass

    sync.assert_awaited_once()


@pytest.mark.asyncio
async def test_lifespan_fails_boot_when_registry_sync_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sync failure propagates out of startup rather than warning and continuing.

    Every other startup step in the lifespan swallows its exception. This one
    deliberately does not: a coordinator whose authorization state diverges from
    the registry must not serve. If someone converts the sync call to the
    surrounding warn-and-continue pattern, this test fails.
    """
    from src.agents_config import ProfileSyncError

    monkeypatch.delenv("PROFILE_SYNC_ENABLED", raising=False)
    monkeypatch.setattr("src.migrations.ensure_schema", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        "src.agents_config.sync_profiles",
        AsyncMock(side_effect=ProfileSyncError("projection unavailable")),
    )

    with pytest.raises(ProfileSyncError, match="projection unavailable"):
        with TestClient(create_coordination_api()):
            pass


def test_projection_validation_returns_422_problem(client: TestClient) -> None:
    response = client.post(
        "/work/submit",
        headers=_auth_headers(),
        json={
            "task_type": "implement",
            "task_description": "invalid",
            "projection_key": {
                "change_id": "projection-change",
                "phase": "IMPLEMENT",
                "transition_sequence": True,
            },
        },
    )
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["status"] == 422


@pytest.mark.parametrize(
    ("path", "extra_path"),
    [
        ("/work/submit", "top_level"),
        ("/work/submit", "projection_key"),
        ("/work/reconcile", "top_level"),
        ("/work/reconcile", "projection_key"),
    ],
)
def test_projection_requests_reject_undeclared_fields_as_422_problem(
    client: TestClient,
    path: str,
    extra_path: str,
) -> None:
    payload: dict[str, Any] = {
        "task_type": "implement",
        "task_description": "invalid extra field",
        "projection_key": {
            "change_id": "projection-change",
            "phase": "IMPLEMENT",
            "transition_sequence": 2,
        },
    }
    if extra_path == "top_level":
        payload["undeclared"] = True
    else:
        payload["projection_key"]["undeclared"] = True

    response = client.post(path, headers=_auth_headers(), json=payload)

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["status"] == 422


def test_projection_submit_rejects_malformed_dependency_as_422_problem(
    client: TestClient,
) -> None:
    response = client.post(
        "/work/submit",
        headers=_auth_headers(),
        json={
            "task_type": "implement",
            "task_description": "invalid dependency",
            "depends_on": ["not-a-uuid"],
        },
    )

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["status"] == 422


@pytest.mark.parametrize(
    ("reason", "expected_status"),
    [
        ("operation_not_permitted", 403),
        ("guardrail_denied", 422),
    ],
)
def test_projection_submit_maps_service_denial_to_problem(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    reason: str,
    expected_status: int,
) -> None:
    from src.work_queue import SubmitResult

    mock_service = AsyncMock()
    mock_service.submit.return_value = SubmitResult(
        success=False,
        created=False,
        reason=reason,
    )
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())
    import src.work_queue

    monkeypatch.setattr(src.work_queue, "_work_queue_service", mock_service)

    response = client.post(
        "/work/submit",
        headers=_auth_headers(),
        json={"task_type": "implement", "task_description": "denied by service"},
    )

    assert response.status_code == expected_status
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["status"] == expected_status
    assert response.json()["detail"] == reason


def test_projection_submit_maps_prefixed_policy_denial_to_403_problem(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.work_queue import SubmitResult

    reason = "write_denied: trust_level=1 < 2"
    mock_service = AsyncMock()
    mock_service.submit.return_value = SubmitResult(
        success=False,
        created=False,
        reason=reason,
        failure_category="policy",
    )
    monkeypatch.setattr("src.coordination_api.authorize_operation", AsyncMock())
    import src.work_queue

    monkeypatch.setattr(src.work_queue, "_work_queue_service", mock_service)

    response = client.post(
        "/work/submit",
        headers=_auth_headers(),
        json={"task_type": "implement", "task_description": "denied by policy"},
    )

    assert response.status_code == 403
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["status"] == 403
    assert response.json()["detail"] == reason


def test_projection_authentication_returns_401_problem(client: TestClient) -> None:
    response = client.post(
        "/work/reconcile",
        json={
            "task_type": "implement",
            "task_description": "resume",
            "projection_key": {
                "change_id": "projection-change",
                "phase": "IMPLEMENT",
                "transition_sequence": 2,
            },
        },
    )
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["status"] == 401


@pytest.mark.parametrize(
    ("path", "method", "payload", "reason"),
    [
        (
            "/issues/create",
            "create",
            {
                "title": "spoof",
                "labels": ["change:victim", "projection:autopilot-phase"],
            },
            "reserved_projection_label",
        ),
        (
            "/issues/update",
            "update",
            {"issue_id": str(UUID(int=91)), "title": "tampered"},
            "projection_issue_immutable",
        ),
        (
            "/issues/close",
            "close",
            {"issue_id": str(UUID(int=91)), "reason": "tampered"},
            "projection_issue_immutable",
        ),
    ],
)
def test_ordinary_issue_api_cannot_cross_projection_boundary(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    method: str,
    payload: dict[str, Any],
    reason: str,
) -> None:
    from src.issue_service import ProjectionIssueMutationError

    service = AsyncMock()
    getattr(service, method).side_effect = ProjectionIssueMutationError(reason)
    import src.issue_service

    monkeypatch.setattr(src.issue_service, "_issue_service", service)

    response = client.post(path, headers=_auth_headers(), json=payload)

    assert response.status_code == 403
    assert response.json()["detail"] == reason
