"""Tests for coordination_bridge.py."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import coordination_bridge


def _state(**overrides: Any) -> dict[str, Any]:
    base = {
        "status": "ok",
        "COORDINATOR_AVAILABLE": True,
        "COORDINATION_TRANSPORT": "http",
        "http_url": "http://coord.example",
        "CAN_LOCK": False,
        "CAN_QUEUE_WORK": False,
        "CAN_HANDOFF": False,
        "CAN_MEMORY": False,
        "CAN_GUARDRAILS": False,
        "CAN_FEATURE_REGISTRY": False,
        "CAN_MERGE_QUEUE": False,
        "CAN_ISSUES": False,
        "CAN_CODE_SEARCH": False,
        "CAN_MESSAGE": False,
    }
    base.update(overrides)
    return base


def test_validate_url_allows_localhost() -> None:
    assert coordination_bridge._validate_url("http://localhost:3000") is not None
    assert coordination_bridge._validate_url("http://127.0.0.1:3000") is not None
    assert coordination_bridge._validate_url("https://localhost:3000") is not None


def test_validate_url_rejects_external_hosts() -> None:
    assert coordination_bridge._validate_url("http://evil.example.com:3000") is None
    assert coordination_bridge._validate_url("http://attacker.internal") is None


def test_validate_url_rejects_bad_schemes() -> None:
    assert coordination_bridge._validate_url("ftp://localhost:3000") is None
    assert coordination_bridge._validate_url("file:///etc/passwd") is None


def test_validate_url_allows_extra_hosts(monkeypatch) -> None:
    monkeypatch.setenv("COORDINATION_ALLOWED_HOSTS", "coordinator.internal,10.0.0.5")
    assert coordination_bridge._validate_url("http://coordinator.internal:3000") is not None
    assert coordination_bridge._validate_url("http://10.0.0.5:3000") is not None
    assert coordination_bridge._validate_url("http://evil.example.com") is None


def test_resolve_http_url_rejects_invalid_port(monkeypatch) -> None:
    monkeypatch.delenv("COORDINATION_API_URL", raising=False)
    monkeypatch.delenv("COORDINATOR_HTTP_URL", raising=False)
    monkeypatch.delenv("AGENT_COORDINATOR_API_URL", raising=False)
    monkeypatch.delenv("AGENT_COORDINATOR_HTTP_URL", raising=False)
    monkeypatch.setenv("AGENT_COORDINATOR_REST_PORT", "99999")
    assert coordination_bridge._resolve_http_url() is None


def test_resolve_http_url_rejects_non_numeric_port(monkeypatch) -> None:
    monkeypatch.delenv("COORDINATION_API_URL", raising=False)
    monkeypatch.delenv("COORDINATOR_HTTP_URL", raising=False)
    monkeypatch.delenv("AGENT_COORDINATOR_API_URL", raising=False)
    monkeypatch.delenv("AGENT_COORDINATOR_HTTP_URL", raising=False)
    monkeypatch.setenv("AGENT_COORDINATOR_REST_PORT", "abc")
    assert coordination_bridge._resolve_http_url() is None


def test_detect_coordination_missing_url(monkeypatch) -> None:
    monkeypatch.setattr(coordination_bridge, "_resolve_http_url", lambda http_url=None: None)

    result = coordination_bridge.detect_coordination()

    assert result["status"] == "skipped"
    assert result["COORDINATOR_AVAILABLE"] is False
    assert result["COORDINATION_TRANSPORT"] == "none"
    assert result["CAN_LOCK"] is False
    assert result["CAN_QUEUE_WORK"] is False
    assert result["CAN_HANDOFF"] is False
    assert result["CAN_MEMORY"] is False
    assert result["CAN_GUARDRAILS"] is False


def test_detect_coordination_partial_capabilities(monkeypatch) -> None:
    monkeypatch.setattr(
        coordination_bridge,
        "_resolve_http_url",
        lambda http_url=None: "http://coord.example",
    )
    monkeypatch.setattr(coordination_bridge, "_resolve_api_key", lambda api_key=None: "token")

    def fake_http_request(*, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        del method, kwargs
        responses: dict[str, dict[str, Any]] = {
            "/health": {"status_code": 200, "data": {"status": "ok"}, "error": None},
            "/locks/acquire": {"status_code": 422, "data": {}, "error": "validation"},
            "/work/claim": {"status_code": 404, "data": {}, "error": "not found"},
            "/memory/query": {"status_code": 422, "data": {}, "error": "validation"},
            "/guardrails/check": {"status_code": 401, "data": {}, "error": "unauthorized"},
            "/handoffs/write": {"status_code": 404, "data": {}, "error": "not found"},
            "/features/active": {"status_code": 404, "data": {}, "error": "not found"},
            "/merge-queue": {"status_code": 404, "data": {}, "error": "not found"},
            "/messages/delivered": {"status_code": 404, "data": {"error": "messaging_disabled"}, "error": "not found"},
            "/issues/list": {"status_code": 200, "data": {"success": True, "issues": [], "count": 0}, "error": None},
            "/search/code/status": {
                "status_code": 200,
                "data": {
                    "available": False,
                    "state": "unavailable",
                    "reason": "no_usable_index",
                    "usable_index_count": 0,
                },
                "error": None,
            },
        }
        return responses[path]

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    result = coordination_bridge.detect_coordination()

    assert result["status"] == "ok"
    assert result["COORDINATOR_AVAILABLE"] is True
    assert result["COORDINATION_TRANSPORT"] == "http"
    assert result["CAN_LOCK"] is True
    assert result["CAN_MEMORY"] is True
    assert result["CAN_QUEUE_WORK"] is False
    assert result["CAN_HANDOFF"] is False
    assert result["CAN_GUARDRAILS"] is False
    assert result["CAN_FEATURE_REGISTRY"] is False
    assert result["CAN_MERGE_QUEUE"] is False
    assert result["CAN_ISSUES"] is True
    assert result["CAN_CODE_SEARCH"] is False
    assert result["CAN_MESSAGE"] is False


def test_try_lock_skips_when_capability_missing(monkeypatch) -> None:
    monkeypatch.setattr(coordination_bridge, "detect_coordination", lambda **_: _state(CAN_LOCK=False))

    result = coordination_bridge.try_lock(
        file_path="a.py",
        agent_id="agent-1",
        agent_type="codex",
    )

    assert result["status"] == "skipped"
    assert result["reason"] == "capability_unavailable"


def test_try_lock_returns_ok(monkeypatch) -> None:
    monkeypatch.setattr(coordination_bridge, "detect_coordination", lambda **_: _state(CAN_LOCK=True))
    monkeypatch.setattr(
        coordination_bridge,
        "_http_request",
        lambda **_: {"status_code": 200, "data": {"success": True}, "error": None},
    )

    result = coordination_bridge.try_lock(
        file_path="a.py",
        agent_id="agent-1",
        agent_type="codex",
    )

    assert result["status"] == "ok"
    assert result["status_code"] == 200
    assert result["response"] == {"success": True}


def test_try_lock_degrades_on_unreachable(monkeypatch) -> None:
    monkeypatch.setattr(coordination_bridge, "detect_coordination", lambda **_: _state(CAN_LOCK=True))
    monkeypatch.setattr(
        coordination_bridge,
        "_http_request",
        lambda **_: {"status_code": None, "data": None, "error": "timed out"},
    )

    result = coordination_bridge.try_lock(
        file_path="a.py",
        agent_id="agent-1",
        agent_type="codex",
    )

    assert result["status"] == "skipped"
    assert result["reason"] == "coordinator_unreachable"


def test_try_handoff_write_skips_when_endpoints_missing(monkeypatch) -> None:
    monkeypatch.setattr(coordination_bridge, "detect_coordination", lambda **_: _state(CAN_HANDOFF=True))
    monkeypatch.setattr(
        coordination_bridge,
        "_http_request",
        lambda **_: {"status_code": 404, "data": {}, "error": "not found"},
    )

    result = coordination_bridge.try_handoff_write(
        agent_id="agent-1",
        session_id="session-1",
        summary="done",
    )

    assert result["status"] == "skipped"
    assert result["reason"] == "capability_unavailable"


def test_try_handoff_write_sends_http_contract_payload(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []

    monkeypatch.delenv("COORDINATION_API_KEY", raising=False)
    monkeypatch.delenv("COORDINATOR_API_KEY", raising=False)
    monkeypatch.setattr(
        coordination_bridge,
        "detect_coordination",
        lambda **_: _state(CAN_HANDOFF=True),
    )

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {"status_code": 200, "data": {"success": True}, "error": None}

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    result = coordination_bridge.try_handoff_write(
        agent_id="agent-1",
        agent_type="codex",
        session_id="session-1",
        summary="done",
        content={
            "completed_work": ["finished"],
            "decisions": [{"summary": "structured"}],
            "next_steps": ["ship"],
            "relevant_files": [{"path": "a.py"}],
            "ignored": "legacy",
        },
    )

    assert result["status"] == "ok"
    payload = captured[0]["payload"]
    assert payload == {
        "agent_id": "agent-1",
        "agent_type": "codex",
        "session_id": "session-1",
        "summary": "done",
        "completed_work": ["finished"],
        "in_progress": None,
        "decisions": [{"summary": "structured"}],
        "next_steps": ["ship"],
        "relevant_files": [{"path": "a.py"}],
    }


def test_try_handoff_write_omits_identity_when_bound_api_key(monkeypatch) -> None:
    """Bound-key path: server resolves identity from the principal, so the
    bridge must not send caller-provided agent_id / agent_type — that path
    triggers a 403 in resolve_identity when the bound identity differs."""
    captured: list[dict[str, Any]] = []

    monkeypatch.delenv("COORDINATION_API_KEY", raising=False)
    monkeypatch.delenv("COORDINATOR_API_KEY", raising=False)
    monkeypatch.setattr(
        coordination_bridge,
        "detect_coordination",
        lambda **_: _state(CAN_HANDOFF=True),
    )
    monkeypatch.setattr(
        coordination_bridge,
        "_http_request",
        lambda **kwargs: (captured.append(kwargs) or {"status_code": 200, "data": {"success": True}, "error": None}),
    )

    # Explicit api_key — should suppress identity fields in the payload.
    result = coordination_bridge.try_handoff_write(
        agent_id="claude-code-local",
        agent_type="claude_code",
        session_id="session-1",
        summary="done",
        api_key="bound-key-xyz",
    )

    assert result["status"] == "ok"
    payload = captured[0]["payload"]
    assert "agent_id" not in payload
    assert "agent_type" not in payload
    # Other fields still propagate.
    assert payload["session_id"] == "session-1"
    assert payload["summary"] == "done"

    # Same suppression when api_key arrives via COORDINATION_API_KEY env var.
    captured.clear()
    monkeypatch.setenv("COORDINATION_API_KEY", "env-bound-key")
    coordination_bridge.try_handoff_write(
        agent_id="claude-code-local",
        agent_type="claude_code",
        session_id="session-2",
        summary="done",
    )
    payload = captured[0]["payload"]
    assert "agent_id" not in payload
    assert "agent_type" not in payload


def test_try_submit_work_passes_payload(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []

    monkeypatch.setattr(
        coordination_bridge,
        "detect_coordination",
        lambda **_: _state(CAN_QUEUE_WORK=True),
    )

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {"status_code": 200, "data": {"task_id": "t-1"}, "error": None}

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    result = coordination_bridge.try_submit_work(
        task_type="implementation",
        task_description="Update docs",
        input_data={"files": ["docs/skills-workflow.md"]},
        priority=3,
        depends_on=["a", "b"],
    )

    assert result["status"] == "ok"
    assert captured
    payload = captured[0]["payload"]
    assert captured[0]["path"] == "/work/submit"
    assert payload["task_type"] == "implementation"
    assert payload["priority"] == 3
    assert payload["depends_on"] == ["a", "b"]
    assert "claim_immediately" not in payload

def test_try_submit_work_passes_atomic_claim_flag_without_client_identity(
    monkeypatch,
) -> None:
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(
        coordination_bridge,
        "detect_coordination",
        lambda **_: _state(CAN_QUEUE_WORK=True),
    )

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {
            "status_code": 200,
            "data": {"success": True, "task_id": "t-1", "status": "claimed"},
            "error": None,
        }

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)
    result = coordination_bridge.try_submit_work(
        task_type="vendor-dispatch-correlation",
        task_description="Track async dispatch",
        claim_immediately=True,
    )

    assert result["status"] == "ok"
    assert captured[0]["payload"]["claim_immediately"] is True
    assert "agent_id" not in captured[0]["payload"]

def test_work_lifecycle_helpers_allow_server_resolved_identity(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(
        coordination_bridge,
        "detect_coordination",
        lambda **_: _state(CAN_QUEUE_WORK=True),
    )

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {
            "status_code": 200,
            "data": {"success": True, "task_id": "ledger-1"},
            "error": None,
        }

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    coordination_bridge.try_get_work(
        agent_id=None,
        agent_type=None,
        task_types=["vendor-dispatch-correlation"],
    )
    coordination_bridge.try_complete_work(
        task_id="ledger-1",
        agent_id=None,
        success=True,
        result={"vendor_result": {"version": 1, "state": "succeeded"}},
    )

    assert captured[0]["payload"] == {
        "task_types": ["vendor-dispatch-correlation"],
    }
    assert captured[1]["payload"] == {
        "task_id": "ledger-1",
        "success": True,
        "result": {"vendor_result": {"version": 1, "state": "succeeded"}},
        "error_message": None,
    }


def test_validate_url_allows_custom_domain(monkeypatch) -> None:
    """Custom domain in COORDINATION_ALLOWED_HOSTS is accepted."""
    monkeypatch.setenv("COORDINATION_ALLOWED_HOSTS", "coord.example.com")
    assert coordination_bridge._validate_url("https://coord.example.com/health") is not None
    assert coordination_bridge._validate_url("https://coord.example.com:443/health") is not None
    # Unlisted hosts still blocked
    assert coordination_bridge._validate_url("https://evil.example.com") is None


def test_validate_url_allows_wildcard_subdomain(monkeypatch) -> None:
    """Wildcard *.domain.com matches any subdomain."""
    monkeypatch.setenv("COORDINATION_ALLOWED_HOSTS", "*.example.com")
    assert coordination_bridge._validate_url("https://coord.example.com") is not None
    assert coordination_bridge._validate_url("https://mcp.example.com") is not None
    assert coordination_bridge._validate_url("https://vault.example.com:8200") is not None
    # Bare domain should NOT match wildcard (*.example.com != example.com)
    assert coordination_bridge._validate_url("https://example.com") is None
    # Unlisted domains still blocked
    assert coordination_bridge._validate_url("https://evil.other.com") is None


def test_validate_url_wildcard_deep_subdomain(monkeypatch) -> None:
    """Wildcard *.domain.com matches multi-level subdomains (a.b.domain.com)."""
    monkeypatch.setenv("COORDINATION_ALLOWED_HOSTS", "*.example.com")
    assert coordination_bridge._validate_url("https://deep.sub.example.com") is not None
    assert coordination_bridge._validate_url("https://a.b.c.example.com") is not None


def test_validate_url_wildcard_mixed_with_exact(monkeypatch) -> None:
    """Wildcard and exact entries can coexist in COORDINATION_ALLOWED_HOSTS."""
    monkeypatch.setenv(
        "COORDINATION_ALLOWED_HOSTS",
        "*.example.com,specific.railway.app",
    )
    assert coordination_bridge._validate_url("https://coord.example.com") is not None
    assert coordination_bridge._validate_url("https://specific.railway.app") is not None
    assert coordination_bridge._validate_url("https://other.railway.app") is None


def test_try_recall_skips_when_coordinator_unavailable(monkeypatch) -> None:
    monkeypatch.setattr(
        coordination_bridge,
        "detect_coordination",
        lambda **_: _state(
            status="skipped",
            COORDINATOR_AVAILABLE=False,
            COORDINATION_TRANSPORT="none",
        ),
    )

    result = coordination_bridge.try_recall(agent_id="agent-1")

    assert result["status"] == "skipped"
    assert result["reason"] == "coordinator_unavailable"


# --------------------------------------------------------------------------- #
# try_issue_* helpers
# --------------------------------------------------------------------------- #


def test_can_issues_is_in_capability_flags() -> None:
    assert "CAN_ISSUES" in coordination_bridge._CAPABILITY_FLAGS
    assert "CAN_ISSUES" in coordination_bridge._CAPABILITY_PROBES


def test_try_issue_create_skips_when_capability_missing(monkeypatch) -> None:
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_ISSUES=False)
    )

    result = coordination_bridge.try_issue_create(title="Fix CORS")

    assert result["status"] == "skipped"
    assert result["reason"] == "capability_unavailable"


def test_try_issue_create_passes_payload(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_ISSUES=True)
    )

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {
            "status_code": 200,
            "data": {"success": True, "issue": {"id": "i-1"}},
            "error": None,
        }

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    result = coordination_bridge.try_issue_create(
        title="Fix CORS",
        description="Add CORS middleware",
        issue_type="bug",
        priority=3,
        labels=["api", "followup"],
        parent_id="epic-1",
        depends_on=["a", "b"],
    )

    assert result["status"] == "ok"
    assert captured[0]["path"] == "/issues/create"
    payload = captured[0]["payload"]
    assert payload["title"] == "Fix CORS"
    assert payload["issue_type"] == "bug"
    assert payload["priority"] == 3
    assert payload["labels"] == ["api", "followup"]
    assert payload["parent_id"] == "epic-1"
    assert payload["depends_on"] == ["a", "b"]
    # Optional fields that weren't passed must NOT appear in the payload:
    assert "assignee" not in payload


def test_try_issue_create_degrades_on_unreachable(monkeypatch) -> None:
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_ISSUES=True)
    )
    monkeypatch.setattr(
        coordination_bridge,
        "_http_request",
        lambda **_: {"status_code": None, "data": None, "error": "timed out"},
    )

    result = coordination_bridge.try_issue_create(title="Fix CORS")

    assert result["status"] == "skipped"
    assert result["reason"] == "coordinator_unreachable"


def test_try_issue_list_omits_none_filters(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_ISSUES=True)
    )

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {
            "status_code": 200,
            "data": {"success": True, "issues": [], "count": 0},
            "error": None,
        }

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    result = coordination_bridge.try_issue_list(status="open", limit=20)

    assert result["status"] == "ok"
    payload = captured[0]["payload"]
    assert payload == {"status": "open", "limit": 20}


def test_try_issue_show_uses_get_with_id_in_path(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_ISSUES=True)
    )

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {
            "status_code": 200,
            "data": {"success": True, "issue": {"id": "i-1"}},
            "error": None,
        }

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    result = coordination_bridge.try_issue_show(issue_id="i-1")

    assert result["status"] == "ok"
    assert captured[0]["method"] == "GET"
    assert captured[0]["path"] == "/issues/i-1"
    assert captured[0]["payload"] is None


def test_try_issue_update_always_includes_issue_id(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_ISSUES=True)
    )

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {"status_code": 200, "data": {"success": True}, "error": None}

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    coordination_bridge.try_issue_update(issue_id="i-1", status="in_progress")

    payload = captured[0]["payload"]
    assert payload["issue_id"] == "i-1"
    assert payload["status"] == "in_progress"
    assert "labels" not in payload  # omitted because None


def test_try_issue_close_single(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_ISSUES=True)
    )

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {"status_code": 200, "data": {"success": True, "count": 1}, "error": None}

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    coordination_bridge.try_issue_close(issue_id="i-1", reason="merged")
    payload = captured[0]["payload"]
    assert payload == {"issue_id": "i-1", "reason": "merged"}


def test_try_issue_close_batch(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_ISSUES=True)
    )

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {"status_code": 200, "data": {"success": True, "count": 2}, "error": None}

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    coordination_bridge.try_issue_close(issue_ids=["a", "b"])
    payload = captured[0]["payload"]
    assert payload == {"issue_ids": ["a", "b"]}


def test_try_issue_comment_payload(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_ISSUES=True)
    )

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {"status_code": 200, "data": {"success": True}, "error": None}

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    coordination_bridge.try_issue_comment(issue_id="i-1", body="started")
    payload = captured[0]["payload"]
    assert payload == {"issue_id": "i-1", "body": "started"}


def test_try_issue_ready_scoped_to_parent(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_ISSUES=True)
    )

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {
            "status_code": 200,
            "data": {"success": True, "issues": [], "count": 0},
            "error": None,
        }

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    coordination_bridge.try_issue_ready(parent_id="epic-1", limit=5)
    payload = captured[0]["payload"]
    assert payload == {"parent_id": "epic-1", "limit": 5}


def test_try_issue_blocked_uses_query_param(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_ISSUES=True)
    )

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {
            "status_code": 200,
            "data": {"success": True, "issues": [], "count": 0},
            "error": None,
        }

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    coordination_bridge.try_issue_blocked(limit=7)
    assert captured[0]["method"] == "GET"
    assert captured[0]["path"] == "/issues/blocked?limit=7"
    assert captured[0]["payload"] is None


def test_try_issue_blocked_without_limit(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_ISSUES=True)
    )

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {
            "status_code": 200,
            "data": {"success": True, "issues": [], "count": 0},
            "error": None,
        }

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    coordination_bridge.try_issue_blocked()
    assert captured[0]["path"] == "/issues/blocked"


def test_try_issue_search_required_query(monkeypatch) -> None:
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_ISSUES=True)
    )

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {
            "status_code": 200,
            "data": {"success": True, "issues": [], "count": 0},
            "error": None,
        }

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    coordination_bridge.try_issue_search(query="CORS", limit=10)
    payload = captured[0]["payload"]
    assert payload == {"query": "CORS", "limit": 10}


def test_try_issue_create_unauthorized_returns_skipped(monkeypatch) -> None:
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_ISSUES=True)
    )
    monkeypatch.setattr(
        coordination_bridge,
        "_http_request",
        lambda **_: {"status_code": 401, "data": {}, "error": "unauthorized"},
    )

    result = coordination_bridge.try_issue_create(title="x")

    assert result["status"] == "skipped"
    assert result["reason"] == "unauthorized"


def test_vendor_registry_helpers_use_native_response_envelope(monkeypatch) -> None:
    monkeypatch.setattr(coordination_bridge, "detect_coordination", lambda **_: _state())
    calls: list[dict[str, Any]] = []

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return {"status_code": 200, "data": {"vendors": []}, "error": None}

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    result = coordination_bridge.try_list_vendors(
        capability="review", available_only=True
    )

    assert result["status"] == "ok"
    assert result["operation"] == "list_vendors"
    assert result["response"] == {"vendors": []}
    assert calls[0]["path"] == "/vendors?capability=review&available_only=true"


def test_vendor_availability_preserves_unknown_lane_problem(monkeypatch) -> None:
    monkeypatch.setattr(coordination_bridge, "detect_coordination", lambda **_: _state())
    monkeypatch.setattr(
        coordination_bridge,
        "_http_request",
        lambda **_: {
            "status_code": 404,
            "data": {"detail": "unknown_vendor_lane"},
            "error": "HTTP 404",
        },
    )

    result = coordination_bridge.try_get_vendor_availability("missing")

    assert result["status"] == "error"
    assert result["operation"] == "get_vendor_availability"
    assert result["status_code"] == 404
    assert result["error"] == "unknown_vendor_lane"


def test_report_vendor_rate_limit_posts_exact_lane_and_payload(monkeypatch) -> None:
    monkeypatch.setattr(coordination_bridge, "detect_coordination", lambda **_: _state())
    calls: list[dict[str, Any]] = []

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return {
            "status_code": 202,
            "data": {"observation_id": "obs-1", "status": "accepted"},
            "error": None,
        }

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)
    payload = {"observation_id": "obs-1", "reason": "capacity"}

    result = coordination_bridge.try_report_vendor_rate_limit("codex-local", payload)

    assert result["status"] == "ok"
    assert result["operation"] == "report_vendor_rate_limit"
    assert calls[0]["path"] == "/vendors/codex-local/rate-limit-observations"
    assert calls[0]["payload"] == payload


def test_vendor_registry_malformed_success_is_not_empty_success(monkeypatch) -> None:
    monkeypatch.setattr(coordination_bridge, "detect_coordination", lambda **_: _state())
    monkeypatch.setattr(
        coordination_bridge,
        "_http_request",
        lambda **_: {"status_code": 200, "data": [], "error": None},
    )

    result = coordination_bridge.try_list_vendors()

    assert result["status"] == "error"
    assert result["reason"] == "malformed_response"


def test_vendor_registry_server_error_remains_distinct_from_timeout(monkeypatch) -> None:
    monkeypatch.setattr(coordination_bridge, "detect_coordination", lambda **_: _state())
    monkeypatch.setattr(
        coordination_bridge,
        "_http_request",
        lambda **_: {
            "status_code": 503,
            "data": {"detail": "vendor_registry_unavailable"},
            "error": "HTTP 503",
        },
    )

    result = coordination_bridge.try_list_vendors()

    assert result["status"] == "error"
    assert result["reason"] == "server_error"
    assert result["status_code"] == 503

def _refusal() -> dict[str, Any]:
    return {
        "status_code": 403,
        "data": {"detail": "API key is not permitted to act as requested agent_id"},
        "error": "forbidden",
    }


def _ok() -> dict[str, Any]:
    return {"status_code": 200, "data": {"success": True}, "error": None}


def _capture_bridge(monkeypatch, responses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    captured: list[dict[str, Any]] = []
    queue = list(responses)
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_LOCK=True)
    )
    monkeypatch.setattr(
        coordination_bridge,
        "_http_request",
        lambda **kwargs: (captured.append(kwargs) or queue.pop(0)),
    )
    return captured


def test_try_lock_sends_caller_identity_first(monkeypatch) -> None:
    """An unbound key is the only identity the server has; do not discard it.

    A deployment may list a key in COORDINATION_API_KEYS with no entry in
    COORDINATION_API_KEY_IDENTITIES. Blanking identity there resolves every
    agent to the `cloud-agent` default, so two agents would share one lock
    owner and could release each other's locks.
    """
    captured = _capture_bridge(monkeypatch, [_ok()])

    coordination_bridge.try_lock(
        file_path="f", agent_id="local-agent", agent_type="claude_code", api_key="k"
    )

    assert len(captured) == 1
    assert captured[0]["payload"]["agent_id"] == "local-agent"
    assert captured[0]["payload"]["agent_type"] == "claude_code"


def test_try_lock_retries_without_identity_when_the_key_is_bound(monkeypatch) -> None:
    """A bound key may only act as itself, and the caller cannot know its name.

    The refusal is the only signal that the key is bound, so it drives one
    retry with the identity dropped.
    """
    captured = _capture_bridge(monkeypatch, [_refusal(), _ok()])

    result = coordination_bridge.try_lock(
        file_path="f",
        agent_id="merge-pull-requests-sync-point",
        agent_type="merge-pull-requests",
        api_key="bound-key-xyz",
    )

    assert [c["payload"]["agent_id"] for c in captured] == [
        "merge-pull-requests-sync-point",
        "",
    ]
    assert captured[1]["payload"]["agent_type"] == ""
    assert result["status"] == "ok"


def test_try_unlock_retries_without_identity_when_the_key_is_bound(monkeypatch) -> None:
    """A refused release strands the lock until its TTL expires."""
    captured = _capture_bridge(monkeypatch, [_refusal(), _ok()])

    coordination_bridge.try_unlock(
        file_path="f", agent_id="merge-pull-requests-sync-point", api_key="bound-key-xyz"
    )

    assert [c["payload"]["agent_id"] for c in captured] == [
        "merge-pull-requests-sync-point",
        "",
    ]


def test_an_unrelated_403_is_not_retried(monkeypatch) -> None:
    """Only the identity refusal means "you are bound"; other 403s are real."""
    denied = {
        "status_code": 403,
        "data": {"detail": "agent is not permitted to acquire locks"},
        "error": "forbidden",
    }
    captured = _capture_bridge(monkeypatch, [denied])

    result = coordination_bridge.try_lock(
        file_path="f", agent_id="a", agent_type="t", api_key="k"
    )

    assert len(captured) == 1
    assert result["reason"] == "forbidden"


def test_a_forbidden_response_is_distinguished_from_a_rejected_key(monkeypatch) -> None:
    """403 and 401 want different fixes, so they must not share one reason."""
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_LOCK=True)
    )
    monkeypatch.setattr(
        coordination_bridge, "_http_request", lambda **_: _refusal()
    )

    result = coordination_bridge.try_lock(
        file_path="f", agent_id="a", agent_type="t", api_key="k"
    )

    assert result["reason"] == "forbidden"
    assert result["status_code"] == 403
    assert "not permitted to act as requested agent_id" in result["detail"]


# --- message board helpers (coordinator-messaging bridge) -------------------

_MSG_ID = "11111111-1111-4111-8111-111111111111"


def _detect_with_messages(monkeypatch, status_code: int) -> list[dict[str, Any]]:
    """Run detect_coordination with /messages/delivered answering ``status_code``."""
    monkeypatch.setattr(
        coordination_bridge, "_resolve_http_url", lambda http_url=None: "http://coord.example"
    )
    monkeypatch.setattr(coordination_bridge, "_resolve_api_key", lambda api_key=None: "token")
    calls: list[dict[str, Any]] = []

    def fake_http_request(*, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        calls.append({"method": method, "path": path, **kwargs})
        if path == "/health":
            return {"status_code": 200, "data": {}, "error": None}
        if path == "/messages/delivered":
            return {"status_code": status_code, "data": {}, "error": None}
        return {"status_code": 404, "data": {}, "error": "not found"}

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)
    return calls


def test_can_message_true_when_route_exists(monkeypatch) -> None:
    _detect_with_messages(monkeypatch, 422)
    assert coordination_bridge.detect_coordination()["CAN_MESSAGE"] is True


def test_can_message_false_when_route_answers_404(monkeypatch) -> None:
    _detect_with_messages(monkeypatch, 404)
    assert coordination_bridge.detect_coordination()["CAN_MESSAGE"] is False


def test_try_send_message_returns_message_id(monkeypatch) -> None:
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_MESSAGE=True)
    )
    seen: dict[str, Any] = {}

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return {
            "status_code": 200,
            "data": {"message": {"id": _MSG_ID}, "duplicate": False},
            "error": None,
        }

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    result = coordination_bridge.try_send_message(
        body="hello", to=["codex-1"], session_id="s-1", request_id="req-12345678"
    )

    assert result["status"] == "ok"
    assert result["response"]["message"]["id"] == _MSG_ID
    assert seen["method"] == "POST"
    assert seen["path"] == "/messages"
    assert seen["payload"] == {
        "body": "hello",
        "request_id": "req-12345678",
        "to": ["codex-1"],
        "session_id": "s-1",
    }


def test_try_send_message_never_sends_a_board_key(monkeypatch) -> None:
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_MESSAGE=True)
    )
    seen: dict[str, Any] = {}

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return {"status_code": 200, "data": {}, "error": None}

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)
    monkeypatch.setenv("COORDINATION_BOARD_KEY", "secret-board-key")

    coordination_bridge.try_send_message(body="hi", to=["a-1"], session_id="s-1")

    assert "X-Board-Key" not in str(seen)
    assert "secret-board-key" not in str(seen)
    assert len(seen["payload"]["request_id"]) >= 8


def test_try_send_message_skips_without_post_when_capability_missing(monkeypatch) -> None:
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_MESSAGE=False)
    )

    def boom(**_: Any) -> dict[str, Any]:
        raise AssertionError("no request may be made")

    monkeypatch.setattr(coordination_bridge, "_http_request", boom)

    result = coordination_bridge.try_send_message(body="hi", to=["a-1"], session_id="s-1")

    assert result["status"] == "skipped"
    assert result["reason"] == "capability_unavailable"


def test_try_send_message_skips_when_route_answers_404(monkeypatch) -> None:
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_MESSAGE=True)
    )
    monkeypatch.setattr(
        coordination_bridge,
        "_http_request",
        lambda **_: {
            "status_code": 404,
            "data": {"error": "messaging_disabled"},
            "error": "not found",
        },
    )

    result = coordination_bridge.try_send_message(body="hi", to=["a-1"], session_id="s-1")

    assert result["status"] == "skipped"


def test_try_check_inbox_reads_then_receipts_exactly_the_returned_ids(monkeypatch) -> None:
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_MESSAGE=True)
    )
    other = "22222222-2222-4222-8222-222222222222"
    calls: list[dict[str, Any]] = []

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        if kwargs["method"] == "GET":
            return {
                "status_code": 200,
                "data": {
                    "deliveries": [
                        {"message_id": _MSG_ID, "kind": "note", "body": "a"},
                        {"message_id": other, "kind": "instruction", "body": "b"},
                    ],
                    "remaining": 3,
                },
                "error": None,
            }
        return {"status_code": 200, "data": {"delivered": [_MSG_ID, other]}, "error": None}

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    result = coordination_bridge.try_check_inbox(session_id="s-1", limit=2)

    assert result["status"] == "ok"
    assert [d["message_id"] for d in result["response"]["deliveries"]] == [_MSG_ID, other]
    assert calls[0]["method"] == "GET"
    assert calls[0]["path"].startswith("/messages/inbox?")
    assert "session_id=s-1" in calls[0]["path"] and "limit=2" in calls[0]["path"]
    assert calls[1]["method"] == "POST"
    assert calls[1]["path"] == "/messages/delivered"
    assert calls[1]["payload"] == {"session_id": "s-1", "message_ids": [_MSG_ID, other]}


def test_try_check_inbox_empty_inbox_posts_no_receipt(monkeypatch) -> None:
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_MESSAGE=True)
    )
    calls: list[dict[str, Any]] = []

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return {"status_code": 200, "data": {"deliveries": [], "remaining": 0}, "error": None}

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    result = coordination_bridge.try_check_inbox(session_id="s-1")

    assert result["status"] == "ok"
    assert len(calls) == 1


def test_try_check_inbox_skips_when_coordinator_unreachable(monkeypatch) -> None:
    monkeypatch.setattr(
        coordination_bridge,
        "detect_coordination",
        lambda **_: _state(COORDINATOR_AVAILABLE=False, COORDINATION_TRANSPORT="none"),
    )

    result = coordination_bridge.try_check_inbox(session_id="s-1")

    assert result["status"] == "skipped"
    assert result["reason"] == "coordinator_unavailable"


def test_try_check_inbox_skips_when_request_fails(monkeypatch) -> None:
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_MESSAGE=True)
    )
    monkeypatch.setattr(
        coordination_bridge,
        "_http_request",
        lambda **_: {"status_code": None, "data": None, "error": "timed out"},
    )

    result = coordination_bridge.try_check_inbox(session_id="s-1")

    assert result["status"] == "skipped"
    assert result["reason"] == "coordinator_unreachable"


def test_try_ack_message_posts_ack(monkeypatch) -> None:
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_MESSAGE=True)
    )
    seen: dict[str, Any] = {}

    def fake_http_request(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return {"status_code": 200, "data": {"state": "acknowledged"}, "error": None}

    monkeypatch.setattr(coordination_bridge, "_http_request", fake_http_request)

    result = coordination_bridge.try_ack_message(message_id=_MSG_ID, session_id="s-1")

    assert result["status"] == "ok"
    assert seen["method"] == "POST"
    assert seen["path"] == f"/messages/{_MSG_ID}/ack"
    assert seen["payload"] == {"session_id": "s-1"}


def test_try_ack_message_skips_when_capability_missing(monkeypatch) -> None:
    monkeypatch.setattr(
        coordination_bridge, "detect_coordination", lambda **_: _state(CAN_MESSAGE=False)
    )

    result = coordination_bridge.try_ack_message(message_id=_MSG_ID, session_id="s-1")

    assert result["status"] == "skipped"
