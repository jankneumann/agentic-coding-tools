"""Tests for the roadmap orchestrator."""

from __future__ import annotations

import json
from pathlib import Path
import pytest

import yaml
from models import (
    Effort,
    ItemStatus,
    Policy,
    PolicyAction,
    Roadmap,
    RoadmapItem,
    RoadmapStatus,
)
from checkpoint import CheckpointManager
from orchestrator import _handle_vendor_limit, execute_roadmap


def _write_roadmap(workspace: Path, items: list[RoadmapItem] | None = None, **kwargs) -> Roadmap:
    """Helper to write a roadmap.yaml in the workspace."""
    if items is None:
        items = [
            RoadmapItem("ri-01", "First item", ItemStatus.APPROVED, 1, Effort.S),
            RoadmapItem("ri-02", "Second item", ItemStatus.APPROVED, 2, Effort.M, depends_on=["ri-01"]),
            RoadmapItem("ri-03", "Third item", ItemStatus.APPROVED, 3, Effort.M, depends_on=["ri-02"]),
        ]
    roadmap = Roadmap(
        schema_version=1,
        roadmap_id=kwargs.get("roadmap_id", "test-roadmap"),
        source_proposal="test-proposal.md",
        items=items,
        status=kwargs.get("status", RoadmapStatus.APPROVED),
        policy=kwargs.get("policy", Policy()),
    )
    roadmap_path = workspace / "roadmap.yaml"
    roadmap_path.write_text(yaml.dump(roadmap.to_dict(), default_flow_style=False, sort_keys=False))
    return roadmap


def _route_decision(agent_id: str = "codex-cloud", decision_id: str = "decision-1") -> dict:
    return {
        "decision_id": decision_id,
        "assignment": {
            "agent_id": agent_id,
            "vendor_type": "openai",
            "location": "cloud",
            "isolation": "sandbox",
            "dispatch_mode": "sdk",
            "model": "gpt-test",
            "endpoint_kind": "vendor-sdk",
        },
    }


def _routed_result(context: dict, *, status: str = "completed") -> dict:
    routing = context["routing"]
    outcome = "success" if status == "completed" else "vendor_limit:openai:capacity"
    return {
        "outcome": outcome,
        "routing_proof": {
            "routing_decision_id": routing["decision_id"],
            "dispatch_work_id": routing["dispatch_work_id"],
            "observed_agent_id": routing["assignment"]["agent_id"],
            "ledger_status": status,
        },
    }


class TestExecutionOrder:
    """Verify items execute in dependency and priority order."""

    def test_executes_items_in_dependency_order(self, tmp_path):
        _write_roadmap(tmp_path)
        executed: list[str] = []

        def track_dispatch(item_id, phase, context):
            if phase == "implementing":
                executed.append(item_id)
            return "success"

        result = execute_roadmap(tmp_path, dispatch_fn=track_dispatch)

        assert executed == ["ri-01", "ri-02", "ri-03"]
        assert result["completed_count"] == 3
        assert result["status"] == "completed"

    def test_respects_priority_for_independent_items(self, tmp_path):
        items = [
            RoadmapItem("ri-a", "High priority", ItemStatus.APPROVED, 1, Effort.S),
            RoadmapItem("ri-b", "Low priority", ItemStatus.APPROVED, 5, Effort.S),
            RoadmapItem("ri-c", "Mid priority", ItemStatus.APPROVED, 3, Effort.S),
        ]
        _write_roadmap(tmp_path, items=items)
        executed: list[str] = []

        def track_dispatch(item_id, phase, context):
            if phase == "implementing":
                executed.append(item_id)
            return "success"

        result = execute_roadmap(tmp_path, dispatch_fn=track_dispatch)

        assert executed == ["ri-a", "ri-c", "ri-b"]
        assert result["completed_count"] == 3

class TestCheckpointLifecycle:
    """Verify checkpoint creation and phase advancement."""

    def test_creates_checkpoint_on_start(self, tmp_path):
        _write_roadmap(tmp_path)
        execute_roadmap(tmp_path)

        checkpoint_path = tmp_path / "checkpoint.json"
        assert checkpoint_path.exists()
        data = json.loads(checkpoint_path.read_text())
        assert data["roadmap_id"] == "test-roadmap"

    def test_advances_checkpoint_phases_correctly(self, tmp_path):
        _write_roadmap(tmp_path)
        phases_seen: dict[str, list[str]] = {}

        def track_phases(item_id, phase, context):
            phases_seen.setdefault(item_id, []).append(phase)
            return "success"

        execute_roadmap(tmp_path, dispatch_fn=track_phases)

        # Each item should go through planning, implementing, reviewing, validating
        for item_id in ("ri-01", "ri-02", "ri-03"):
            assert phases_seen[item_id] == [
                "planning", "implementing", "reviewing", "validating",
            ]

    def test_checkpoint_records_completed_items(self, tmp_path):
        _write_roadmap(tmp_path)
        execute_roadmap(tmp_path)

        data = json.loads((tmp_path / "checkpoint.json").read_text())
        assert "ri-01" in data["completed_items"]
        assert "ri-02" in data["completed_items"]
        assert "ri-03" in data["completed_items"]

class TestFailureHandling:
    """Verify failure and propagation behavior."""

    def test_handles_item_failure(self, tmp_path):
        _write_roadmap(tmp_path)

        def fail_first(item_id, phase, context):
            if item_id == "ri-01" and phase == "implementing":
                return "failed:Tests failed"
            return "success"

        result = execute_roadmap(tmp_path, dispatch_fn=fail_first)

        assert result["failed_count"] == 1
        assert result["blocked_count"] >= 1  # ri-02 and ri-03 should be blocked

    def test_failure_propagates_to_dependents(self, tmp_path):
        _write_roadmap(tmp_path)

        def fail_first(item_id, phase, context):
            if item_id == "ri-01" and phase == "implementing":
                return "failed:Build error"
            return "success"

        _result = execute_roadmap(tmp_path, dispatch_fn=fail_first)

        # Read updated roadmap to check propagation
        roadmap_data = yaml.safe_load((tmp_path / "roadmap.yaml").read_text())
        statuses = {item["item_id"]: item["status"] for item in roadmap_data["items"]}
        assert statuses["ri-01"] == "failed"
        assert statuses["ri-02"] == "blocked"

    def test_continues_with_independent_items_after_failure(self, tmp_path):
        items = [
            RoadmapItem("ri-01", "Will fail", ItemStatus.APPROVED, 1, Effort.S),
            RoadmapItem("ri-02", "Independent", ItemStatus.APPROVED, 2, Effort.S),
            RoadmapItem("ri-03", "Depends on ri-01", ItemStatus.APPROVED, 3, Effort.S, depends_on=["ri-01"]),
        ]
        _write_roadmap(tmp_path, items=items)
        executed: list[str] = []

        def selective_fail(item_id, phase, context):
            if item_id == "ri-01" and phase == "implementing":
                return "failed:Error"
            if phase == "implementing":
                executed.append(item_id)
            return "success"

        result = execute_roadmap(tmp_path, dispatch_fn=selective_fail)

        assert "ri-02" in executed
        assert "ri-03" not in executed  # blocked by ri-01
        assert result["completed_count"] == 1
        assert result["failed_count"] == 1

class TestResumeFromCheckpoint:
    """Verify checkpoint resume semantics."""

    def test_resumes_from_existing_checkpoint(self, tmp_path):
        _write_roadmap(tmp_path)

        # First run: complete only ri-01, then "crash"
        call_count = {"n": 0}

        def crash_after_first(item_id, phase, context):
            if item_id == "ri-01":
                return "success"
            call_count["n"] += 1
            if call_count["n"] > 1:
                # Let it process a bit then we'll check resume
                return "success"
            return "success"

        # Complete first run
        first_result = execute_roadmap(tmp_path, dispatch_fn=crash_after_first)
        assert first_result["completed_count"] == 3

        # Re-run: should resume and find everything completed
        resumed: list[str] = []

        def track_resume(item_id, phase, context):
            resumed.append(item_id)
            return "success"

        second_result = execute_roadmap(tmp_path, dispatch_fn=track_resume)

        # All items already completed — nothing new to dispatch
        assert len(resumed) == 0
        assert second_result["completed_count"] == 3

    def test_skips_completed_items_on_resume(self, tmp_path):
        items = [
            RoadmapItem("ri-01", "First", ItemStatus.APPROVED, 1, Effort.S),
            RoadmapItem("ri-02", "Second", ItemStatus.APPROVED, 2, Effort.S),
        ]
        _write_roadmap(tmp_path, items=items)

        # Write a checkpoint with ri-01 already completed
        checkpoint_data = {
            "schema_version": 1,
            "roadmap_id": "test-roadmap",
            "current_item_id": "ri-01",
            "phase": "completed",
            "created_at": "2026-01-01T00:00:00+00:00",
            "completed_items": ["ri-01"],
        }
        (tmp_path / "checkpoint.json").write_text(json.dumps(checkpoint_data))

        # Also update roadmap to reflect ri-01 is completed
        roadmap_data = yaml.safe_load((tmp_path / "roadmap.yaml").read_text())
        roadmap_data["items"][0]["status"] = "completed"
        (tmp_path / "roadmap.yaml").write_text(yaml.dump(roadmap_data, default_flow_style=False))

        executed: list[str] = []

        def track(item_id, phase, context):
            if phase == "implementing":
                executed.append(item_id)
            return "success"

        result = execute_roadmap(tmp_path, dispatch_fn=track)

        assert "ri-01" not in executed
        assert "ri-02" in executed
        assert result["completed_count"] == 2

class TestSummary:
    """Verify the returned summary dict."""

    def test_returns_correct_summary(self, tmp_path):
        _write_roadmap(tmp_path)

        result = execute_roadmap(tmp_path)

        assert "completed_count" in result
        assert "failed_count" in result
        assert "blocked_count" in result
        assert "skipped_count" in result
        assert "status" in result
        assert "policy_decisions" in result
        assert isinstance(result["policy_decisions"], list)

    def test_all_completed_status(self, tmp_path):
        _write_roadmap(tmp_path)
        result = execute_roadmap(tmp_path)
        assert result["status"] == "completed"

    def test_blocked_all_status(self, tmp_path):
        items = [
            RoadmapItem("ri-01", "Will fail", ItemStatus.APPROVED, 1, Effort.S),
            RoadmapItem("ri-02", "Depends", ItemStatus.APPROVED, 2, Effort.S, depends_on=["ri-01"]),
        ]
        _write_roadmap(tmp_path, items=items)

        def always_fail(item_id, phase, context):
            if phase == "implementing":
                return "failed:Error"
            return "success"

        result = execute_roadmap(tmp_path, dispatch_fn=always_fail)

        assert result["status"] == "blocked_all"

class TestVendorLimitHandling:
    """Verify vendor limit events flow through the policy engine."""

    def test_vendor_limit_triggers_policy_decision(self, tmp_path):
        items = [RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)]
        _write_roadmap(
            tmp_path,
            items=items,
            policy=Policy(default_action=PolicyAction.SWITCH),
        )
        decisions: list = []

        call_count = {"n": 0}

        def limit_then_succeed(item_id, phase, context):
            call_count["n"] += 1
            if call_count["n"] == 2:  # implementing phase, first call
                return "vendor_limit:claude:rate limit hit"
            return "success"

        result = execute_roadmap(
            tmp_path,
            dispatch_fn=limit_then_succeed,
            on_policy_decision=lambda d: decisions.append(d),
            registry_provider=lambda **_: {
                "status": "ok",
                "response": {"vendors": [
                    _registry_lane("codex-cloud", "codex"),
                ]},
            },
        )

        assert len(decisions) == 1
        assert decisions[0].action == "switch"
        assert len(result["policy_decisions"]) == 1


def _registry_lane(agent_id: str, policy_vendor: str) -> dict:
    return {
        "agent_id": agent_id,
        "policy_vendor": policy_vendor,
        "location": "cloud",
        "capabilities": ["queue"],
        "archetypes": ["implementer"],
        "dispatch_modes": ["alternative"],
        "dispatchable": True,
        "availability": {"available": True, "status": "available", "rate_limits": []},
        "cost": {"known": False, "models": []},
    }


def test_wait_policy_persists_pause_and_does_not_retry_or_select_lane(
    tmp_path,
) -> None:
    reset_at = "2999-09-17T12:00:00+00:00"
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem(
            "ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S, capability="queue"
        )],
        policy=Policy(default_action=PolicyAction.WAIT),
    )
    dispatch_calls: list[tuple[str, dict]] = []
    registry_calls: list[dict] = []

    def dispatch(_item_id, phase, context):
        dispatch_calls.append((phase, dict(context)))
        if phase == "implementing":
            if sum(call_phase == "implementing" for call_phase, _ in dispatch_calls) > 1:
                raise AssertionError("WAIT policy retried the paused phase")
            return {
                "outcome": "vendor_limit:claude:capacity",
                "agent_id": "claude-local",
                "capacity_reset_at": reset_at,
                "capacity_report_status": "persisted",
            }
        return "success"

    def registry_provider(**filters):
        registry_calls.append(filters)
        return {
            "status": "ok",
            "response": {"vendors": [_registry_lane("codex-cloud", "codex")]},
        }

    result = execute_roadmap(
        tmp_path,
        dispatch_fn=dispatch,
        registry_provider=registry_provider,
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert result["status"] == "paused"
    assert checkpoint["phase"] == "implementing"
    assert checkpoint["pause_state"]["paused"] is True
    assert checkpoint["pause_state"]["blocked_vendor"] == "claude"
    assert checkpoint["pause_state"]["expected_resume_at"] == reset_at
    assert "capacity" in checkpoint["pause_state"]["reason"]
    assert [phase for phase, _ in dispatch_calls].count("implementing") == 1
    assert registry_calls == []
    decision = result["policy_decisions"][0]["decision"]
    assert decision["action"] == "wait"
    assert decision["to_agent_id"] is None

    resumed_dispatches: list[str] = []
    still_paused = execute_roadmap(
        tmp_path,
        dispatch_fn=lambda _item, phase, _context: (
            resumed_dispatches.append(phase) or "success"
        ),
        registry_provider=registry_provider,
    )
    assert still_paused["status"] == "paused"
    assert resumed_dispatches == []

    checkpoint["pause_state"]["expected_resume_at"] = "2000-01-01T00:00:00+00:00"
    (tmp_path / "checkpoint.json").write_text(json.dumps(checkpoint))
    resumed = execute_roadmap(
        tmp_path,
        dispatch_fn=lambda _item, phase, _context: (
            resumed_dispatches.append(phase) or "success"
        ),
        registry_provider=registry_provider,
    )
    assert resumed["status"] == "completed"
    assert resumed_dispatches[0] == "implementing"
    resumed_checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert resumed_checkpoint.get("pause_state") in (None, {})


def test_wait_pause_sanitizes_adapter_reason_only_at_persistence_boundary(
    tmp_path,
) -> None:
    vendor = "claude-api_key=lane-secret"
    secret_reason = (
        "capacity token=tok-secret "
        "raw_response=private upstream payload"
    )
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem(
            "ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S, capability="queue"
        )],
        policy=Policy(default_action=PolicyAction.WAIT),
    )

    def dispatch(_item_id, phase, _context):
        if phase == "implementing":
            return {
                "outcome": f"vendor_limit:{vendor}:{secret_reason}",
                "agent_id": "claude-local",
                "capacity_reset_at": "2999-09-17T12:00:00+00:00",
            }
        return "success"

    result = execute_roadmap(tmp_path, dispatch_fn=dispatch)
    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    persisted = checkpoint["pause_state"]

    assert secret_reason in result["policy_decisions"][0]["decision"]["reason"]
    assert persisted["reason"].startswith("Waiting for")
    assert "[REDACTED:token]" in persisted["reason"]
    assert "[REDACTED:raw_response]" in persisted["reason"]
    assert "tok-secret" not in persisted["reason"]
    assert "private upstream payload" not in persisted["reason"]
    assert "[REDACTED:api_key]" in persisted["blocked_vendor"]
    assert "lane-secret" not in persisted["blocked_vendor"]


def test_vendor_limit_uses_registry_lanes_not_hardcoded_roster(tmp_path) -> None:
    roadmap = _write_roadmap(
        tmp_path,
        items=[RoadmapItem(
            "ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S, capability="queue"
        )],
        policy=Policy(default_action=PolicyAction.SWITCH),
    )
    calls: list[dict] = []

    def registry_provider(**filters):
        calls.append(filters)
        return {
            "status": "ok",
            "response": {
                "vendors": [
                    _registry_lane("codex-cloud", "codex"),
                    _registry_lane("custom-cloud", "custom"),
                ]
            },
        }

    decision = _handle_vendor_limit(
        roadmap,
        "ri-01",
        "claude",
        "capacity",
        {},
        registry_provider=registry_provider,
        phase="implementing",
    )

    assert decision.action == "switch"
    assert decision.to_agent_id in {"codex-cloud", "custom-cloud"}
    assert calls == [{
        "capability": "queue",
        "archetype": "implementer",
        "dispatch_mode": "alternative",
        "location": None,
        "available_only": False,
    }]


def test_registry_outage_fails_closed_without_explicit_fallback(tmp_path) -> None:
    roadmap = _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
        policy=Policy(default_action=PolicyAction.SWITCH),
    )

    decision = _handle_vendor_limit(
        roadmap, "ri-01", "claude", "capacity", {},
        registry_provider=lambda **_: {"status": "error", "reason": "server_error"},
        phase="implementing",
    )

    assert decision.action == "fail_closed"
    assert "registry" in decision.reason.lower()


def test_explicit_agents_yaml_fallback_has_unknown_state_and_cost(tmp_path) -> None:
    roadmap = _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
        policy=Policy(default_action=PolicyAction.SWITCH),
    )
    fallback_lane = _registry_lane("codex-cloud", "codex")
    fallback_lane["availability"] = {
        "available": False, "status": "unknown", "rate_limits": []
    }
    fallback_lane["cost"] = {"known": False, "models": []}

    decision = _handle_vendor_limit(
        roadmap, "ri-01", "claude", "capacity", {},
        registry_provider=lambda **_: {"status": "error", "reason": "timeout"},
        agents_yaml_fallback=lambda **_: [fallback_lane],
        phase="implementing",
    )

    assert decision.action == "switch"
    assert decision.to_agent_id == "codex-cloud"
    assert decision.expected_cost_delta_usd is None
    assert decision.cost_guard == "unavailable"


def test_legacy_provider_limit_excludes_all_provider_lanes_for_decision(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem(
            "ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S, capability="queue"
        )],
        policy=Policy(default_action=PolicyAction.SWITCH),
    )
    calls = {"count": 0}

    def dispatch(_item_id, _phase, _context):
        calls["count"] += 1
        if calls["count"] == 2:
            return "vendor_limit:claude:capacity"
        return "success"

    result = execute_roadmap(
        tmp_path,
        dispatch_fn=dispatch,
        registry_provider=lambda **_: {
            "status": "ok",
            "response": {"vendors": [
                _registry_lane("claude-local", "claude"),
                _registry_lane("claude-remote", "claude"),
                _registry_lane("codex-cloud", "codex"),
            ]},
        },
    )

    decision = result["policy_decisions"][0]["decision"]
    assert decision["to_agent_id"] == "codex-cloud"
    assert decision["legacy_provider_scope"] is True
    assert decision["durable_persistence"] == "skipped_ambiguous"


def test_structured_limit_excludes_only_exact_lane(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem(
            "ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S, capability="queue"
        )],
        policy=Policy(
            default_action=PolicyAction.SWITCH, preferred_vendor="claude"
        ),
    )
    calls = {"count": 0}

    def dispatch(_item_id, _phase, _context):
        calls["count"] += 1
        if calls["count"] == 2:
            return {
                "outcome": "vendor_limit:claude:capacity",
                "dispatch_agent_id": "claude-local",
            }
        return "success"

    result = execute_roadmap(
        tmp_path,
        dispatch_fn=dispatch,
        registry_provider=lambda **_: {
            "status": "ok",
            "response": {"vendors": [
                _registry_lane("claude-local", "claude"),
                _registry_lane("claude-remote", "claude"),
                _registry_lane("codex-cloud", "codex"),
            ]},
        },
    )

    decision = result["policy_decisions"][0]["decision"]
    assert decision["to_agent_id"] == "claude-remote"
    assert decision["legacy_provider_scope"] is False
    assert decision["durable_persistence"] == "delegated_unconfirmed"


def test_structured_limit_retries_same_phase_on_selected_lane(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem(
            "ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S, capability="queue"
        )],
        policy=Policy(
            default_action=PolicyAction.SWITCH, preferred_vendor="claude"
        ),
    )
    calls: list[tuple[str, dict]] = []

    def dispatch(_item_id, phase, context):
        calls.append((phase, dict(context)))
        implementing_calls = [call for call in calls if call[0] == "implementing"]
        if phase == "implementing" and len(implementing_calls) == 1:
            return {
                "outcome": "vendor_limit:claude:capacity",
                # Provider/phase carriers use the additive agent_id field.
                "agent_id": "claude-local",
                "capacity_report_status": "persisted",
            }
        return "success"

    result = execute_roadmap(
        tmp_path,
        dispatch_fn=dispatch,
        registry_provider=lambda **_: {
            "status": "ok",
            "response": {"vendors": [
                _registry_lane("claude-local", "claude"),
                _registry_lane("claude-remote", "claude"),
            ]},
        },
    )

    implementing = [context for phase, context in calls if phase == "implementing"]
    assert len(implementing) == 2
    assert implementing[1]["dispatch_agent_id"] == "claude-remote"
    assert implementing[1]["agent_id"] == "claude-remote"
    assert result["completed_count"] == 1
    decision = result["policy_decisions"][0]["decision"]
    assert decision["legacy_provider_scope"] is False
    assert decision["durable_persistence"] == "persisted"


def test_unconfirmed_dispatch_reporting_is_not_claimed_as_persisted(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
        policy=Policy(default_action=PolicyAction.SWITCH),
    )
    calls = {"implementing": 0}

    def dispatch(_item_id, phase, _context):
        if phase == "implementing":
            calls["implementing"] += 1
            if calls["implementing"] == 1:
                return {
                    "outcome": "vendor_limit:claude:capacity",
                    "agent_id": "claude-local",
                }
        return "success"

    result = execute_roadmap(
        tmp_path,
        dispatch_fn=dispatch,
        registry_provider=lambda **_: {
            "status": "ok",
            "response": {"vendors": [_registry_lane("codex-cloud", "codex")]},
        },
    )

    decision = result["policy_decisions"][0]["decision"]
    assert decision["durable_persistence"] == "delegated_unconfirmed"


def test_injected_routing_resolver_adds_validated_context_and_canonical_isolation_to_every_dispatch(
    tmp_path,
) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )
    dispatched_contexts: list[tuple[str, dict]] = []
    persisted_attempts: list[dict] = []

    def resolve_route(_item, phase, _context):
        assignment = {
            "agent_id": "codex-cloud",
            "vendor_type": "openai",
            "policy_vendor": "codex",
            "catalog_vendor": "openai",
            "location": "cloud",
            "isolation": "sandbox",
            "dispatch_mode": "sdk",
            "model": "gpt-test",
            "endpoint_kind": "vendor-sdk",
        }
        return {
            "decision_id": f"00000000-0000-4000-8000-00000000000{len(phase)}",
            "selected": {
                "vendor": "openai",
                "model": "gpt-test",
                "endpoint_kind": "vendor-sdk",
                "score": 1.0,
                "assignment": assignment,
            },
            "alternatives": [],
            "assignment": assignment,
            "provenance": {
                "source": "coordinator",
                "policy_version": "linear-utility-v1",
                "policy_checksum": "a" * 64,
                "matched_rule_ids": [],
                "rationale": [],
                "persisted": True,
                "durable_audit": True,
                "catalog_key": ["openai", "gpt-test", "vendor-sdk", None],
            },
        }

    def dispatch(_item_id, phase, context):
        checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
        persisted = checkpoint["routing_attempts"][-1]
        assert persisted["status"] == "prepared"
        assert persisted["dispatch_work_id"] == context["routing"]["dispatch_work_id"]
        assert persisted["decision_id"] == context["routing"]["decision_id"]
        persisted_attempts.append(persisted)
        dispatched_contexts.append((phase, dict(context)))
        return {
            "outcome": "success",
            "routing_proof": {
                "routing_decision_id": context["routing"]["decision_id"],
                "dispatch_work_id": context["routing"]["dispatch_work_id"],
                "observed_agent_id": context["routing"]["assignment"]["agent_id"],
                "ledger_status": "completed",
            },
        }

    execute_roadmap(
        tmp_path,
        dispatch_fn=dispatch,
        routing_resolver=resolve_route,
    )

    assert [phase for phase, _ in dispatched_contexts] == [
        "planning", "implementing", "reviewing", "validating",
    ]
    for _phase, context in dispatched_contexts:
        assert context["routing"]["assignment"]["agent_id"] == "codex-cloud"
        assert context["routing"]["schema_version"] == 1
        assert context["routing"]["item_id"] == "ri-01"
        assert context["routing"]["phase"] == _phase
        assert context["routing"]["attempt"] == 1
        assert context["routing"]["dispatch_work_id"]
        assert context["routing"]["assignment"]["isolation"] == "sandbox"
        assert context["isolation"] == "sandbox"

    assert len(persisted_attempts) == 4


def test_none_routing_resolver_result_fails_closed_before_host_dispatch(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )
    dispatched: list[tuple[str, str]] = []

    result = execute_roadmap(
        tmp_path,
        dispatch_fn=lambda item_id, phase, _context: (
            dispatched.append((item_id, phase)) or "success"
        ),
        routing_resolver=lambda _item, _phase, _context: None,
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert dispatched == []
    assert result["completed_count"] == 0
    assert result["failed_count"] == 0
    assert result["status"] == "paused"
    assert checkpoint["execution_safety"]["escalation"]["kind"] == "routing_resolution_failed"


def test_routed_success_with_mismatched_ledger_proof_fails_closed(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )

    def resolve_route(_item, _phase, _context):
        return {
            "decision_id": "decision-active",
            "assignment": {
                "agent_id": "codex-cloud",
                "vendor_type": "openai",
                "location": "cloud",
                "isolation": "sandbox",
                "dispatch_mode": "sdk",
                "model": "gpt-test",
                "endpoint_kind": "vendor-sdk",
            },
        }

    result = execute_roadmap(
        tmp_path,
        routing_resolver=resolve_route,
        dispatch_fn=lambda _item, _phase, context: {
            "outcome": "success",
            "routing_proof": {
                "routing_decision_id": "decision-stale",
                "dispatch_work_id": context["routing"]["dispatch_work_id"],
                "observed_agent_id": "codex-cloud",
                "ledger_status": "completed",
            },
        },
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert result["completed_count"] == 0
    assert result["failed_count"] == 1
    assert checkpoint["routing_attempts"][-1]["status"] == "failed"


def test_routed_vendor_limit_resolves_fresh_excluded_lane_on_same_phase(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
        policy=Policy(default_action=PolicyAction.SWITCH),
    )
    resolver_calls: list[tuple[str, dict]] = []
    dispatch_calls: list[tuple[str, dict]] = []

    def resolve_route(_item, phase, context):
        resolver_calls.append((phase, dict(context)))
        excluded = context.get("routing_exclusions", {}).get("agent_ids", [])
        agent_id = "codex-alt" if "codex-primary" in excluded else "codex-primary"
        return {
            "decision_id": f"decision-{len(resolver_calls)}",
            "assignment": {
                "agent_id": agent_id,
                "vendor_type": "openai",
                "location": "cloud",
                "isolation": "sandbox",
                "dispatch_mode": "sdk",
                "model": "gpt-test",
                "endpoint_kind": "vendor-sdk",
            },
        }

    def dispatch(_item, phase, context):
        dispatch_calls.append((phase, dict(context)))
        routing = context["routing"]
        agent_id = routing["assignment"]["agent_id"]
        proof = {
            "routing_decision_id": routing["decision_id"],
            "dispatch_work_id": routing["dispatch_work_id"],
            "observed_agent_id": agent_id,
            "ledger_status": "completed",
        }
        if phase == "planning" and agent_id == "codex-primary":
            proof["ledger_status"] = "vendor_limit"
            return {"outcome": "vendor_limit:openai:capacity", "routing_proof": proof}
        return {"outcome": "success", "routing_proof": proof}

    result = execute_roadmap(
        tmp_path,
        routing_resolver=resolve_route,
        dispatch_fn=dispatch,
    )

    planning = [context for phase, context in dispatch_calls if phase == "planning"]
    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert [context["routing"]["assignment"]["agent_id"] for context in planning] == [
        "codex-primary", "codex-alt",
    ]
    assert resolver_calls[1][1]["routing_exclusions"]["agent_ids"] == ["codex-primary"]
    assert [attempt["status"] for attempt in checkpoint["routing_attempts"][:2]] == [
        "vendor_limit", "completed",
    ]
    assert checkpoint["routing_attempts"][0]["policy_action"] == "switch"
    assert result["policy_decisions"][0]["decision"]["action"] == "switch"
    assert result["completed_count"] == 1


def test_routing_resume_parks_before_duplicate_when_ledger_is_unavailable(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )

    with pytest.raises(RuntimeError, match="simulated crash"):
        execute_roadmap(
            tmp_path,
            routing_resolver=lambda *_: _route_decision(),
            dispatch_fn=lambda *_: (_ for _ in ()).throw(RuntimeError("simulated crash")),
        )

    dispatched: list[str] = []
    result = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: _route_decision(decision_id="decision-new"),
        routing_reconciler=lambda _attempt: None,
        dispatch_fn=lambda _item, phase, _context: dispatched.append(phase) or "success",
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert dispatched == []
    assert len(checkpoint["routing_attempts"]) == 1
    assert checkpoint["execution_safety"]["escalation"]["kind"] == "ledger_reconciliation_required"
    assert result["status"] == "paused"


def test_global_iteration_cap_checkpoints_before_next_dispatch(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )
    dispatched: list[str] = []

    def dispatch(_item, phase, context):
        dispatched.append(phase)
        return _routed_result(context)

    result = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: _route_decision(),
        dispatch_fn=dispatch,
        max_iterations=1,
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert dispatched == ["planning"]
    assert checkpoint["execution_safety"]["iteration_count"] == 1
    assert checkpoint["execution_safety"]["escalation"]["kind"] == "iteration_cap"
    assert result["status"] == "paused"


def test_no_progress_cap_checkpoints_before_repeating_same_phase(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[
            RoadmapItem(
                "ri-01",
                "Item",
                ItemStatus.APPROVED,
                1,
                Effort.S,
                capability="queue",
            )
        ],
        policy=Policy(default_action=PolicyAction.SWITCH, preferred_vendor="codex"),
    )
    dispatched: list[str] = []

    result = execute_roadmap(
        tmp_path,
        dispatch_fn=lambda _item, phase, _context: (
            dispatched.append(phase)
            or ("success" if phase == "planning" else {
                "outcome": "vendor_limit:codex:capacity",
                "agent_id": "codex-primary",
            })
        ),
        registry_provider=lambda **_: {
            "status": "ok",
            "response": {
                "vendors": [
                    _registry_lane("codex-primary", "codex"),
                    _registry_lane("codex-alt", "codex"),
                ]
            },
        },
        max_no_progress=1,
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert dispatched == ["planning", "implementing"]
    # Two dispatches ran; the refused third is not counted.
    assert checkpoint["execution_safety"]["iteration_count"] == 2
    assert checkpoint["execution_safety"]["consecutive_no_progress"] == 0
    assert checkpoint["execution_safety"]["escalation"]["kind"] == "no_progress_cap"
    assert result["status"] == "paused"


@pytest.mark.parametrize(
    "field,value",
    [
        ("agent_id", ""),
        ("vendor_type", None),
        ("location", 7),
        ("dispatch_mode", ""),
        ("model", None),
        ("endpoint_kind", []),
    ],
)
def test_invalid_routing_assignment_field_fails_before_dispatch(
    tmp_path, field, value
) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )
    decision = _route_decision()
    decision["assignment"][field] = value
    dispatched: list[str] = []

    result = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: decision,
        dispatch_fn=lambda _item, phase, _context: dispatched.append(phase) or "success",
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert dispatched == []
    assert result["failed_count"] == 0
    assert result["status"] == "paused"
    assert checkpoint["execution_safety"]["escalation"]["kind"] == "routing_resolution_failed"


def test_routing_resume_parks_when_ledger_reconciler_raises(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )
    with pytest.raises(RuntimeError, match="simulated crash"):
        execute_roadmap(
            tmp_path,
            routing_resolver=lambda *_: _route_decision(),
            dispatch_fn=lambda *_: (_ for _ in ()).throw(RuntimeError("simulated crash")),
        )

    result = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: _route_decision(decision_id="decision-new"),
        routing_reconciler=lambda _attempt: (_ for _ in ()).throw(
            RuntimeError("ledger unavailable")
        ),
        dispatch_fn=lambda *_: pytest.fail("must not duplicate dispatch"),
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert checkpoint["execution_safety"]["escalation"]["kind"] == "ledger_reconciliation_required"
    assert result["status"] == "paused"


def test_host_cannot_mutate_routing_context_to_forge_completion(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )

    def mutate_and_forge(_item, _phase, context):
        context["routing"]["decision_id"] = "decision-forged"
        context["routing"]["assignment"]["agent_id"] = "forged-agent"
        return _routed_result(context)

    result = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: _route_decision(),
        dispatch_fn=mutate_and_forge,
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert result["completed_count"] == 0
    assert checkpoint["routing_attempts"][0]["decision_id"] == "decision-1"
    assert checkpoint["routing_attempts"][0]["status"] == "failed"


def test_routed_failed_outcome_closes_prepared_attempt(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )

    def fail(_item, _phase, context):
        result = _routed_result(context)
        result["outcome"] = "failed:implementation failed"
        result["routing_proof"]["ledger_status"] = "failed"
        return result

    result = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: _route_decision(),
        dispatch_fn=fail,
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    attempt = checkpoint["routing_attempts"][0]
    assert result["failed_count"] == 1
    assert attempt["status"] == "failed"
    assert attempt["failure_reason"] == "implementation failed"


def test_explicit_escalation_resume_reconciles_before_continuing(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )
    with pytest.raises(RuntimeError, match="simulated crash"):
        execute_roadmap(
            tmp_path,
            routing_resolver=lambda *_: _route_decision(),
            repo_root=Path(__file__).resolve().parents[3],
            dispatch_fn=lambda *_: (_ for _ in ()).throw(RuntimeError("simulated crash")),
        )

    parked = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: _route_decision(),
        repo_root=Path(__file__).resolve().parents[3],
        routing_reconciler=lambda _attempt: None,
        dispatch_fn=lambda *_: pytest.fail("must not duplicate dispatch"),
    )
    assert parked["status"] == "paused"

    dispatched: list[str] = []
    resumed = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: _route_decision(),
        repo_root=Path(__file__).resolve().parents[3],
        routing_reconciler=lambda attempt: _routed_result({"routing": attempt}),
        dispatch_fn=lambda _item, phase, context: (
            dispatched.append(phase) or _routed_result(context)
        ),
        resume_escalation=True,
    )

    assert "planning" not in dispatched
    assert dispatched == ["implementing", "reviewing", "validating"]
    assert resumed["status"] == "completed"


def test_routed_switch_budget_and_exclusions_survive_restart(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
        policy=Policy(
            default_action=PolicyAction.SWITCH,
            max_switch_attempts_per_item=1,
        ),
    )

    def resolve(_item, _phase, context):
        excluded = context.get("routing_exclusions", {}).get("agent_ids", [])
        agent = "codex-alt" if "codex-primary" in excluded else "codex-primary"
        return _route_decision(agent_id=agent, decision_id=f"decision-{agent}")

    calls = {"count": 0}

    def dispatch(_item, _phase, context):
        calls["count"] += 1
        if calls["count"] == 1:
            return _routed_result(context, status="vendor_limit")
        raise RuntimeError("simulated alternate crash")

    with pytest.raises(RuntimeError, match="simulated alternate crash"):
        execute_roadmap(
            tmp_path,
            routing_resolver=resolve,
            dispatch_fn=dispatch,
        )

    resumed = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: pytest.fail("switch cap must park before reroute"),
        routing_reconciler=lambda attempt: _routed_result(
            {"routing": attempt}, status="vendor_limit"
        ),
        dispatch_fn=lambda *_: pytest.fail("must not submit another attempt"),
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert [attempt["status"] for attempt in checkpoint["routing_attempts"]] == [
        "vendor_limit",
        "vendor_limit",
    ]
    assert checkpoint["execution_safety"]["escalation"]["kind"] == "routing_switch_cap"
    assert resumed["status"] == "paused"

    acknowledged = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: pytest.fail("unchanged switch cap must re-park"),
        dispatch_fn=lambda *_: pytest.fail("must not submit after cap acknowledgement"),
        resume_escalation=True,
    )
    assert acknowledged["status"] == "paused"


def test_routed_unknown_outcome_closes_prepared_attempt(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )

    result = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: _route_decision(),
        dispatch_fn=lambda *_: {"outcome": "mystery"},
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    attempt = checkpoint["routing_attempts"][0]
    assert result["failed_count"] == 1
    assert attempt["status"] == "failed"
    assert attempt["failure_reason"] == "unknown_outcome:mystery"


def test_routed_alternate_rejects_reused_decision_id(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
        policy=Policy(default_action=PolicyAction.SWITCH),
    )
    dispatched: list[str] = []

    def resolve(_item, _phase, context):
        excluded = context.get("routing_exclusions", {}).get("agent_ids", [])
        agent_id = "codex-alt" if excluded else "codex-primary"
        return _route_decision(agent_id=agent_id, decision_id="decision-reused")

    def dispatch(_item, _phase, context):
        agent_id = context["routing"]["assignment"]["agent_id"]
        dispatched.append(agent_id)
        if agent_id != "codex-primary":
            pytest.fail("reused decision must fail closed before alternate dispatch")
        return _routed_result(context, status="vendor_limit")

    result = execute_roadmap(
        tmp_path,
        routing_resolver=resolve,
        dispatch_fn=dispatch,
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert dispatched == ["codex-primary"]
    assert result["status"] == "paused"
    assert checkpoint["execution_safety"]["escalation"]["kind"] == "routing_resolution_failed"


def test_routed_switch_budget_is_per_item_across_phases(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
        policy=Policy(
            default_action=PolicyAction.SWITCH,
            max_switch_attempts_per_item=1,
        ),
    )
    dispatched: list[tuple[str, str]] = []
    decision_count = {"value": 0}

    def resolve(_item, phase, context):
        decision_count["value"] += 1
        excluded = context.get("routing_exclusions", {}).get("agent_ids", [])
        agent_id = "codex-alt" if excluded else "codex-primary"
        return _route_decision(
            agent_id=agent_id,
            decision_id=f"decision-{phase}-{decision_count['value']}",
        )

    def dispatch(_item, phase, context):
        agent_id = context["routing"]["assignment"]["agent_id"]
        dispatched.append((phase, agent_id))
        if agent_id == "codex-primary":
            return _routed_result(context, status="vendor_limit")
        return _routed_result(context)

    result = execute_roadmap(
        tmp_path,
        routing_resolver=resolve,
        dispatch_fn=dispatch,
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert dispatched == [
        ("planning", "codex-primary"),
        ("planning", "codex-alt"),
        ("implementing", "codex-primary"),
    ]
    assert result["status"] == "paused"
    assert checkpoint["execution_safety"]["escalation"]["kind"] == "routing_switch_cap"


def test_routed_vendor_limit_honors_wait_policy_and_records_decision(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
        policy=Policy(default_action=PolicyAction.WAIT),
    )
    dispatched: list[str] = []

    def dispatch(_item, phase, context):
        dispatched.append(phase)
        result = _routed_result(context, status="vendor_limit")
        result["capacity_retry_after_seconds"] = 3600
        return result

    result = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: _route_decision(),
        dispatch_fn=dispatch,
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert dispatched == ["planning"]
    assert result["status"] == "paused"
    assert result["policy_decisions"][0]["decision"]["action"] == "wait"
    assert checkpoint["routing_attempts"][0]["policy_action"] == "wait"
    assert checkpoint["pause_state"]["blocked_vendor"] == "openai"
    assert checkpoint["pause_state"]["expected_resume_at"]


def test_reconciled_routed_vendor_limit_persists_wait_pause_atomically(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
        policy=Policy(default_action=PolicyAction.WAIT),
    )
    with pytest.raises(RuntimeError, match="simulated crash"):
        execute_roadmap(
            tmp_path,
            routing_resolver=lambda *_: _route_decision(),
            dispatch_fn=lambda *_: (_ for _ in ()).throw(RuntimeError("simulated crash")),
        )

    def reconcile(attempt):
        result = _routed_result({"routing": attempt}, status="vendor_limit")
        result["capacity_retry_after_seconds"] = 3600
        return result

    resumed = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: pytest.fail("WAIT reconciliation must not reroute"),
        routing_reconciler=reconcile,
        dispatch_fn=lambda *_: pytest.fail("WAIT reconciliation must not dispatch"),
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert resumed["status"] == "paused"
    assert checkpoint["routing_attempts"][0]["status"] == "vendor_limit"
    assert checkpoint["routing_attempts"][0]["policy_action"] == "wait"
    assert checkpoint["pause_state"]["blocked_vendor"] == "openai"
    assert checkpoint["pause_state"]["expected_resume_at"]


def test_incomplete_vendor_limit_policy_record_parks_before_reroute(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
        policy=Policy(default_action=PolicyAction.WAIT),
    )
    with pytest.raises(RuntimeError, match="simulated crash"):
        execute_roadmap(
            tmp_path,
            routing_resolver=lambda *_: _route_decision(),
            dispatch_fn=lambda *_: (_ for _ in ()).throw(RuntimeError("simulated crash")),
        )

    checkpoint_path = tmp_path / "checkpoint.json"
    checkpoint = json.loads(checkpoint_path.read_text())
    checkpoint["routing_attempts"][0]["status"] = "vendor_limit"
    checkpoint["routing_attempts"][0]["resolved_at"] = checkpoint["routing_attempts"][0][
        "prepared_at"
    ]
    checkpoint_path.write_text(json.dumps(checkpoint))

    resumed = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: pytest.fail("incomplete policy must not reroute"),
        dispatch_fn=lambda *_: pytest.fail("incomplete policy must not dispatch"),
    )

    checkpoint = json.loads(checkpoint_path.read_text())
    assert resumed["status"] == "paused"
    assert checkpoint["execution_safety"]["escalation"]["kind"] == (
        "ledger_reconciliation_required"
    )


def test_prepared_routed_checkpoint_requires_resolver_on_resume(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )
    with pytest.raises(RuntimeError, match="simulated crash"):
        execute_roadmap(
            tmp_path,
            routing_resolver=lambda *_: _route_decision(),
            dispatch_fn=lambda *_: (_ for _ in ()).throw(RuntimeError("simulated crash")),
        )

    resumed = execute_roadmap(
        tmp_path,
        dispatch_fn=lambda *_: pytest.fail("routed resume must not use legacy dispatch"),
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert resumed["status"] == "paused"
    assert checkpoint["execution_safety"]["escalation"]["kind"] == (
        "routing_resolution_failed"
    )


def test_routing_mode_remains_required_across_item_boundaries(tmp_path) -> None:
    first = RoadmapItem("ri-01", "First", ItemStatus.APPROVED, 1, Effort.S)
    _write_roadmap(tmp_path, items=[first])
    completed = execute_roadmap(
        tmp_path,
        routing_resolver=lambda _item, phase, _context: _route_decision(
            decision_id=f"first-{phase}"
        ),
        dispatch_fn=lambda _item, _phase, context: _routed_result(context),
    )
    assert completed["status"] == "completed"

    _write_roadmap(
        tmp_path,
        items=[
            RoadmapItem("ri-01", "First", ItemStatus.COMPLETED, 1, Effort.S),
            RoadmapItem(
                "ri-02",
                "Second",
                ItemStatus.APPROVED,
                2,
                Effort.S,
                depends_on=["ri-01"],
            ),
        ],
    )
    resumed = execute_roadmap(
        tmp_path,
        dispatch_fn=lambda *_: pytest.fail("router mode must remain sticky"),
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert resumed["status"] == "paused"
    assert checkpoint["current_item_id"] == "ri-02"
    assert checkpoint["execution_safety"]["escalation"]["kind"] == (
        "routing_resolution_failed"
    )


def test_routed_wait_without_reset_requires_explicit_resume(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
        policy=Policy(default_action=PolicyAction.WAIT),
    )

    paused = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: _route_decision(),
        dispatch_fn=lambda _item, _phase, context: _routed_result(
            context, status="vendor_limit"
        ),
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert paused["status"] == "paused"
    assert checkpoint["execution_safety"]["escalation"]["kind"] == (
        "routing_wait_resume_required"
    )
    assert "expected_resume_at" not in checkpoint["pause_state"]

    resumed = execute_roadmap(
        tmp_path,
        routing_resolver=lambda _item, phase, _context: _route_decision(
            decision_id=f"decision-resumed-{phase}"
        ),
        dispatch_fn=lambda _item, _phase, context: _routed_result(context),
        resume_escalation=True,
    )

    assert resumed["status"] == "completed"


def test_routed_switch_fails_closed_when_cost_ceiling_cannot_be_evaluated(tmp_path) -> None:
    """Cost guards stay fail-closed after an acknowledged resume."""
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
        policy=Policy(
            default_action=PolicyAction.SWITCH,
            cost_ceiling_usd=1.0,
        ),
    )

    result = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: _route_decision(),
        dispatch_fn=lambda _item, _phase, context: _routed_result(
            context, status="vendor_limit"
        ),
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert result["status"] == "paused"
    assert result["policy_decisions"][0]["decision"]["action"] == "fail_closed"
    assert result["policy_decisions"][0]["decision"]["cost_guard"] == "unavailable"
    assert checkpoint["routing_attempts"][0]["policy_action"] == "fail_closed"
    assert checkpoint["pause_state"]["blocked_vendor"] == "openai"
    assert checkpoint["execution_safety"]["escalation"]["kind"] == "routing_switch_cap"

    acknowledged = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: pytest.fail("unchanged cost ceiling must re-park"),
        dispatch_fn=lambda *_: pytest.fail("must not dispatch past cost fail-closed"),
        resume_escalation=True,
    )
    assert acknowledged["status"] == "paused"
    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert "cost ceiling" in checkpoint["pause_state"]["reason"].lower()


@pytest.mark.parametrize(
    ("crash_method", "crash_phase", "remaining"),
    [
        ("advance_phase", "implementing", ["implementing", "reviewing", "validating"]),
        ("complete_item", None, []),
    ],
)
def test_completed_routed_phase_is_not_redispatched_after_crash(
    tmp_path, monkeypatch, crash_method, crash_phase, remaining
) -> None:
    """The ledger can say completed while the checkpoint still names the phase."""
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )
    original = getattr(CheckpointManager, crash_method)

    def crash(self, checkpoint, target):
        if crash_phase is None or target.value == crash_phase:
            raise RuntimeError("simulated crash")
        return original(self, checkpoint, target)

    decisions = {"count": 0}

    def resolve(*_args):
        decisions["count"] += 1
        return _route_decision(decision_id=f"decision-{decisions['count']}")

    with monkeypatch.context() as patched:
        patched.setattr(CheckpointManager, crash_method, crash)
        with pytest.raises(RuntimeError, match="simulated crash"):
            execute_roadmap(
                tmp_path,
                routing_resolver=resolve,
                dispatch_fn=lambda _item, _phase, context: _routed_result(context),
            )

    dispatched: list[str] = []
    resumed = execute_roadmap(
        tmp_path,
        routing_resolver=resolve,
        dispatch_fn=lambda _item, phase, context: (
            dispatched.append(phase) or _routed_result(context)
        ),
    )

    assert dispatched == remaining
    assert resumed["status"] == "completed"


def test_recovered_fail_closed_decision_does_not_park_later_phases(tmp_path) -> None:
    """A raised cap resolves the decision, even once the new budget is used up."""
    items = [RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)]

    def policy(cap: int) -> Policy:
        return Policy(
            default_action=PolicyAction.SWITCH, max_switch_attempts_per_item=cap
        )

    decisions = {"count": 0}

    def resolve(_item, _phase, context):
        decisions["count"] += 1
        excluded = context.get("routing_exclusions", {}).get("agent_ids", [])
        return _route_decision(
            agent_id=f"lane-{len(excluded)}",
            decision_id=f"decision-{decisions['count']}",
        )

    _write_roadmap(tmp_path, items=items, policy=policy(1))
    parked = execute_roadmap(
        tmp_path,
        routing_resolver=resolve,
        dispatch_fn=lambda _item, _phase, context: _routed_result(
            context, status="vendor_limit"
        ),
    )
    assert parked["status"] == "paused"

    _write_roadmap(tmp_path, items=items, policy=policy(3))
    limited = {"implementing"}

    def dispatch(_item, phase, context):
        if phase in limited:
            limited.remove(phase)
            return _routed_result(context, status="vendor_limit")
        return _routed_result(context)

    resumed = execute_roadmap(
        tmp_path,
        routing_resolver=resolve,
        dispatch_fn=dispatch,
        resume_escalation=True,
    )

    assert limited == set()
    assert resumed["status"] == "completed"


def test_mismatched_ledger_proof_is_reconciled_again_after_resume(tmp_path) -> None:
    """A mismatch leaves the submitted work's outcome unknown, so it stays open."""
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )
    with pytest.raises(RuntimeError, match="simulated crash"):
        execute_roadmap(
            tmp_path,
            routing_resolver=lambda *_: _route_decision(),
            dispatch_fn=lambda *_: (_ for _ in ()).throw(RuntimeError("simulated crash")),
        )

    def mismatched(attempt):
        result = _routed_result({"routing": attempt})
        result["routing_proof"]["observed_agent_id"] = "another-lane"
        return result

    for acknowledged in (False, True):
        parked = execute_roadmap(
            tmp_path,
            routing_resolver=lambda *_: pytest.fail("must not route unreconciled work"),
            routing_reconciler=mismatched,
            dispatch_fn=lambda *_: pytest.fail("must not duplicate dispatch"),
            resume_escalation=acknowledged,
        )
        assert parked["status"] == "paused"
        checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
        assert (
            checkpoint["execution_safety"]["escalation"]["kind"]
            == "ledger_reconciliation_mismatch"
        )

    dispatched: list[str] = []
    resumed = execute_roadmap(
        tmp_path,
        routing_resolver=lambda _item, phase, _context: _route_decision(
            decision_id=f"decision-{phase}"
        ),
        routing_reconciler=lambda attempt: _routed_result({"routing": attempt}),
        dispatch_fn=lambda _item, phase, context: (
            dispatched.append(phase) or _routed_result(context)
        ),
        resume_escalation=True,
    )
    assert dispatched == ["implementing", "reviewing", "validating"]
    assert resumed["status"] == "completed"


def test_acknowledged_no_progress_cap_needs_only_one_more_dispatch(tmp_path) -> None:
    """A refused dispatch is not counted: the same cap re-parks, cap + 1 proceeds."""
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )

    def run(cap: int, **kwargs):
        return execute_roadmap(
            tmp_path,
            routing_resolver=lambda *_: None,
            dispatch_fn=lambda *_: pytest.fail("no routing decision to dispatch"),
            max_no_progress=cap,
            **kwargs,
        )

    def escalation() -> str:
        checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
        return checkpoint["execution_safety"]["escalation"]["kind"]

    run(1)
    assert escalation() == "routing_resolution_failed"
    run(1, resume_escalation=True)
    assert escalation() == "no_progress_cap"
    run(1, resume_escalation=True)
    assert escalation() == "no_progress_cap"

    dispatched: list[str] = []
    resumed = execute_roadmap(
        tmp_path,
        routing_resolver=lambda _item, phase, _context: _route_decision(
            decision_id=f"decision-{phase}"
        ),
        dispatch_fn=lambda _item, phase, context: (
            dispatched.append(phase) or _routed_result(context)
        ),
        max_no_progress=2,
        resume_escalation=True,
    )
    assert dispatched == ["planning", "implementing", "reviewing", "validating"]
    assert resumed["status"] == "completed"


@pytest.mark.parametrize("outcome", ["failed", "mismatched", "unknown"])
def test_failed_attempt_is_reconciled_when_the_item_failure_was_not_saved(
    tmp_path, monkeypatch, outcome
) -> None:
    """A failed attempt and its item failure land together or not at all."""
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
    )

    def dispatch(_item, _phase, context):
        if outcome == "unknown":
            return {**_routed_result(context), "outcome": "mystery"}
        result = {**_routed_result(context, status="failed"), "outcome": "failed:boom"}
        if outcome == "mismatched":
            result["routing_proof"]["observed_agent_id"] = "another-lane"
        return result

    def crash(*_args, **_kwargs):
        raise RuntimeError("simulated crash")

    with monkeypatch.context() as patched:
        patched.setattr(CheckpointManager, "fail_item", crash)
        with pytest.raises(RuntimeError, match="simulated crash"):
            execute_roadmap(
                tmp_path,
                routing_resolver=lambda *_: _route_decision(),
                dispatch_fn=dispatch,
            )

    resumed = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: pytest.fail("must not reroute failed work"),
        routing_reconciler=lambda attempt: {
            **_routed_result({"routing": attempt}, status="failed"),
            "outcome": "failed:boom",
        },
        dispatch_fn=lambda *_: pytest.fail("must not repeat failed work"),
    )

    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text())
    assert resumed["failed_count"] == 1
    assert [a["status"] for a in checkpoint["routing_attempts"]] == ["failed"]


def test_wait_policy_keeps_the_limited_lane_after_the_pause(tmp_path) -> None:
    """Waiting is a promise not to switch; only a policy change releases the lane."""
    items = [RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)]
    _write_roadmap(tmp_path, items=items, policy=Policy(default_action=PolicyAction.WAIT))
    execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: _route_decision(agent_id="lane-a"),
        dispatch_fn=lambda _item, _phase, context: _routed_result(
            context, status="vendor_limit"
        ),
    )
    awaited: list[str | None] = []

    def resolve_to(agent_id: str):
        def resolve(_item, phase, context):
            awaited.append(context.get("routing_awaited_agent_id"))
            return _route_decision(
                agent_id=agent_id, decision_id=f"decision-{agent_id}-{phase}"
            )

        return resolve

    parked = execute_roadmap(
        tmp_path,
        routing_resolver=resolve_to("lane-b"),
        dispatch_fn=lambda *_: pytest.fail("must not switch lanes under WAIT"),
        resume_escalation=True,
    )
    assert parked["status"] == "paused"
    assert awaited == ["lane-a"]

    awaited.clear()
    resumed = execute_roadmap(
        tmp_path,
        routing_resolver=resolve_to("lane-a"),
        dispatch_fn=lambda _item, _phase, context: _routed_result(context),
        resume_escalation=True,
    )
    assert resumed["status"] == "completed"
    # Only the limited phase is held to the lane; later phases route freely.
    assert awaited == ["lane-a", None, None, None]


def test_switch_policy_releases_an_awaited_lane(tmp_path) -> None:
    items = [RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)]
    _write_roadmap(tmp_path, items=items, policy=Policy(default_action=PolicyAction.WAIT))
    execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: _route_decision(agent_id="lane-a"),
        dispatch_fn=lambda _item, _phase, context: _routed_result(
            context, status="vendor_limit"
        ),
    )
    _write_roadmap(
        tmp_path, items=items, policy=Policy(default_action=PolicyAction.SWITCH)
    )
    resumed = execute_roadmap(
        tmp_path,
        routing_resolver=lambda _item, phase, _context: _route_decision(
            agent_id="lane-b", decision_id=f"decision-b-{phase}"
        ),
        dispatch_fn=lambda _item, _phase, context: _routed_result(context),
        resume_escalation=True,
    )
    assert resumed["status"] == "completed"


@pytest.mark.parametrize(
    ("recovered_action", "excluded", "awaited"),
    [
        (PolicyAction.SWITCH, ["lane-a", "lane-b"], None),
        (PolicyAction.WAIT, ["lane-a"], "lane-b"),
    ],
)
def test_refused_switch_waits_for_an_operator_and_remembers_the_lane(
    tmp_path, recovered_action, excluded, awaited
) -> None:
    items = [RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)]
    lanes = iter(["lane-a", "lane-b"])

    def limited(_item, _phase, context):
        result = _routed_result(context, status="vendor_limit")
        result["capacity_retry_after_seconds"] = 0
        return result

    def resolve_next(*_args):
        lane = next(lanes)
        return _route_decision(agent_id=lane, decision_id=f"decision-{lane}")

    def use_policy(action: PolicyAction, cap: int) -> None:
        policy = Policy(default_action=action, max_switch_attempts_per_item=cap)
        _write_roadmap(tmp_path, items=items, policy=policy)

    use_policy(PolicyAction.SWITCH, 1)
    execute_roadmap(tmp_path, routing_resolver=resolve_next, dispatch_fn=limited)
    use_policy(recovered_action, 2)

    unacknowledged = execute_roadmap(
        tmp_path,
        routing_resolver=lambda *_: pytest.fail("an elapsed reset is not approval"),
        dispatch_fn=lambda *_: pytest.fail("an elapsed reset is not approval"),
    )
    assert unacknowledged["status"] == "paused"

    contexts: list[dict] = []

    def resolve(_item, phase, context):
        contexts.append(context)
        return _route_decision(
            agent_id=awaited or "lane-c", decision_id=f"decision-resumed-{phase}"
        )

    resumed = execute_roadmap(
        tmp_path,
        routing_resolver=resolve,
        dispatch_fn=lambda _item, _phase, context: _routed_result(context),
        resume_escalation=True,
    )
    assert resumed["status"] == "completed"
    assert contexts[0]["routing_exclusions"]["agent_ids"] == excluded
    assert contexts[0].get("routing_awaited_agent_id") == awaited


@pytest.mark.parametrize("source", ["wait", "failed", "unknown", "resolver", "reconciler"])
def test_routed_text_never_leaks_credentials(tmp_path, caplog, source) -> None:
    caplog.set_level("DEBUG")
    secret = "supersecretvalue"
    _write_roadmap(
        tmp_path,
        items=[RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)],
        policy=Policy(default_action=PolicyAction.WAIT),
    )

    def resolve(*_args):
        if source == "resolver":
            raise ValueError(f"lookup failed token={secret}")
        decision = _route_decision()
        decision["assignment"]["endpoint"] = {"note": f"token={secret}"}
        return {**decision, "provenance": {"note": f"token={secret}"}}

    def reconcile(_attempt):
        raise ValueError(f"ledger failed token={secret}")

    def dispatch(_item, _phase, context):
        # The worker gets the decision unchanged; only stored copies are redacted.
        assert context["routing"]["provenance"] == {"note": f"token={secret}"}
        assert context["routing"]["assignment"]["endpoint"] == {"note": f"token={secret}"}
        if source == "reconciler":
            raise KeyboardInterrupt
        if source == "wait":
            result = _routed_result(context, status="vendor_limit")
            return {**result, "outcome": f"vendor_limit:openai:token={secret}"}
        if source == "failed":
            result = _routed_result(context, status="failed")
            return {**result, "outcome": f"failed:api_key={secret}"}
        return {**_routed_result(context), "outcome": f"token={secret}"}

    def run() -> dict:
        return execute_roadmap(
            tmp_path,
            routing_resolver=resolve,
            routing_reconciler=reconcile,
            dispatch_fn=dispatch,
        )

    if source == "reconciler":
        with pytest.raises(KeyboardInterrupt):
            run()  # leaves a prepared attempt behind
    summary = run()

    stored = (tmp_path / "checkpoint.json").read_text()
    assert secret not in stored
    assert "[REDACTED:" in stored
    assert secret not in json.dumps(summary)
    assert secret not in caplog.text
    assert "[REDACTED:" in caplog.text
    if source == "resolver":
        assert "ValueError: lookup failed" in stored


@pytest.mark.parametrize("crash_on_recovery", [False, True])
def test_switch_made_by_recovering_from_the_cap_uses_the_raised_budget(
    tmp_path, crash_on_recovery
) -> None:
    """Resuming on a new lane after a refused switch is itself a switch."""
    items = [RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)]
    lanes = iter(["lane-a", "lane-b", "lane-c", "lane-d", "lane-e"])
    dispatched: list[str] = []

    def resolve(*_args):
        lane = next(lanes)
        return _route_decision(agent_id=lane, decision_id=f"decision-{lane}")

    def limited(_item, _phase, context):
        lane = context["routing"]["assignment"]["agent_id"]
        dispatched.append(lane)
        if crash_on_recovery and lane == "lane-c":
            raise RuntimeError("simulated crash")
        return _routed_result(context, status="vendor_limit")

    def run(cap: int, **kwargs):
        _write_roadmap(
            tmp_path,
            items=items,
            policy=Policy(
                default_action=PolicyAction.SWITCH, max_switch_attempts_per_item=cap
            ),
        )
        return execute_roadmap(
            tmp_path, routing_resolver=resolve, dispatch_fn=limited, **kwargs
        )

    assert run(1)["status"] == "paused"
    assert dispatched == ["lane-a", "lane-b"]

    if crash_on_recovery:
        with pytest.raises(RuntimeError, match="simulated crash"):
            run(2, resume_escalation=True)
        result = run(
            2,
            routing_reconciler=lambda attempt: _routed_result(
                {"routing": attempt}, status="vendor_limit"
            ),
        )
    else:
        result = run(2, resume_escalation=True)

    assert result["status"] == "paused"
    assert dispatched == ["lane-a", "lane-b", "lane-c"]


@pytest.mark.parametrize(
    "limits",
    [{"max_switch_attempts_per_item": 0}, {"cost_ceiling_usd": 1.0}],
)
def test_leaving_an_awaited_lane_needs_switch_budget(tmp_path, limits) -> None:
    items = [RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)]
    lanes = iter(["lane-a", "lane-b"])
    dispatched: list[str] = []

    def resolve(*_args):
        lane = next(lanes)
        return _route_decision(agent_id=lane, decision_id=f"decision-{lane}")

    def limited(_item, _phase, context):
        dispatched.append(context["routing"]["assignment"]["agent_id"])
        return _routed_result(context, status="vendor_limit")

    _write_roadmap(tmp_path, items=items, policy=Policy(default_action=PolicyAction.WAIT))
    execute_roadmap(tmp_path, routing_resolver=resolve, dispatch_fn=limited)
    _write_roadmap(
        tmp_path,
        items=items,
        policy=Policy(default_action=PolicyAction.SWITCH, **limits),
    )
    result = execute_roadmap(
        tmp_path,
        routing_resolver=resolve,
        dispatch_fn=limited,
        resume_escalation=True,
    )

    assert result["status"] == "paused"
    assert dispatched == ["lane-a"]


@pytest.mark.parametrize(
    "limits",
    [{}, {"max_switch_attempts_per_item": 0}, {"cost_ceiling_usd": 1.0}],
)
def test_a_pending_switch_is_dropped_when_the_policy_becomes_wait(tmp_path, limits) -> None:
    """The unused switch is given back and the run returns to the limited lane."""
    items = [RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)]
    contexts: list[dict] = []
    dispatched: list[str] = []

    def resolve(_item, _phase, context):
        contexts.append(context)
        if len(contexts) == 2:
            raise RuntimeError("router is down")
        lane = context.get("routing_awaited_agent_id") or "lane-a"
        return _route_decision(agent_id=lane, decision_id=f"decision-{len(contexts)}")

    def dispatch(_item, _phase, context):
        dispatched.append(context["routing"]["assignment"]["agent_id"])
        first = len(dispatched) == 1
        return _routed_result(context, status="vendor_limit" if first else "completed")

    _write_roadmap(tmp_path, items=items, policy=Policy(default_action=PolicyAction.SWITCH))
    execute_roadmap(tmp_path, routing_resolver=resolve, dispatch_fn=dispatch)
    assert dispatched == ["lane-a"]

    _write_roadmap(
        tmp_path, items=items, policy=Policy(default_action=PolicyAction.WAIT, **limits)
    )
    result = execute_roadmap(
        tmp_path,
        routing_resolver=resolve,
        dispatch_fn=dispatch,
        resume_escalation=True,
    )

    assert result["status"] == "completed"
    assert set(dispatched) == {"lane-a"}
    assert contexts[2]["routing_awaited_agent_id"] == "lane-a"
    assert "routing_exclusions" not in contexts[2]
    attempts = json.loads((tmp_path / "checkpoint.json").read_text())["routing_attempts"]
    assert attempts[0]["policy_action"] == "wait"


@pytest.mark.parametrize("first_action", [PolicyAction.WAIT, PolicyAction.SWITCH])
@pytest.mark.parametrize(
    "limits",
    [{"max_switch_attempts_per_item": 0}, {"cost_ceiling_usd": 1.0}],
)
@pytest.mark.parametrize("then", ["allow", "wait"])
def test_a_switch_refused_on_resume_stays_refused(tmp_path, first_action, limits, then) -> None:
    """The refusal is durable: only the policy, not another resume, lifts it."""
    items = [RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)]
    dispatched: list[str] = []
    exclusions: list[list[str]] = []
    offered: str | None = "lane-a"
    recovered = False

    def resolve(_item, phase, context):
        exclusions.append(context.get("routing_exclusions", {}).get("agent_ids", []))
        if offered is None:
            raise RuntimeError("router is down")
        lane = context.get("routing_awaited_agent_id") or offered
        return _route_decision(agent_id=lane, decision_id=f"decision-{len(exclusions)}")

    def dispatch(_item, _phase, context):
        nonlocal offered
        lane = context["routing"]["assignment"]["agent_id"]
        dispatched.append(lane)
        if first_action == PolicyAction.SWITCH and len(dispatched) == 1:
            offered = None  # the switch is allowed, then the router goes down
        if lane == "lane-a" and not recovered:
            return _routed_result(context, status="vendor_limit")
        return _routed_result(context)

    def run(action, **policy):
        _write_roadmap(tmp_path, items=items, policy=Policy(default_action=action, **policy))
        return execute_roadmap(
            tmp_path,
            routing_resolver=resolve,
            dispatch_fn=dispatch,
            resume_escalation=True,
        )["status"]

    assert run(first_action) == "paused"
    offered = "lane-b"
    assert run(PolicyAction.SWITCH, **limits) == "paused"
    offered = "lane-a"
    assert run(PolicyAction.SWITCH, **limits) == "paused"
    assert dispatched == ["lane-a"]

    decisions = len(exclusions)
    recovered = True
    offered = "lane-b"
    if then == "allow":
        assert run(PolicyAction.SWITCH) == "completed"
        assert exclusions[decisions] == ["lane-a"]
        assert dispatched[1] == "lane-b"
    else:
        assert run(PolicyAction.WAIT, **limits) == "completed"
        assert dispatched[1] == "lane-a"


@pytest.mark.parametrize(
    ("limits", "status", "lanes"),
    [
        ({"cost_ceiling_usd": 1.0}, "paused", ["lane-a"]),
        ({"max_switch_attempts_per_item": 0}, "paused", ["lane-a"]),
        ({}, "completed", ["lane-a", "lane-b"]),
    ],
)
def test_a_pending_switch_obeys_the_current_policy(tmp_path, limits, status, lanes) -> None:
    """A switch allowed before a restart is checked again before it is dispatched."""
    items = [RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)]
    dispatched: list[str] = []
    router_down = True

    def resolve(_item, phase, context):
        if not context.get("routing_exclusions"):
            lane = "lane-a" if not dispatched else "lane-b"
        elif router_down:
            raise RuntimeError("router is down")
        else:
            lane = "lane-b"
        return _route_decision(agent_id=lane, decision_id=f"decision-{lane}-{phase}")

    def dispatch(_item, _phase, context):
        lane = context["routing"]["assignment"]["agent_id"]
        if lane not in dispatched:
            dispatched.append(lane)
        limited = lane == "lane-a"
        return _routed_result(context, **({"status": "vendor_limit"} if limited else {}))

    _write_roadmap(tmp_path, items=items, policy=Policy(default_action=PolicyAction.SWITCH))
    first = execute_roadmap(tmp_path, routing_resolver=resolve, dispatch_fn=dispatch)
    assert first["status"] == "paused"
    assert dispatched == ["lane-a"]

    router_down = False
    _write_roadmap(
        tmp_path,
        items=items,
        policy=Policy(default_action=PolicyAction.SWITCH, **limits),
    )
    result = execute_roadmap(
        tmp_path,
        routing_resolver=resolve,
        dispatch_fn=dispatch,
        resume_escalation=True,
    )

    assert result["status"] == status
    assert dispatched == lanes


@pytest.mark.parametrize(
    "limits",
    [{"max_switch_attempts_per_item": 1}, {"cost_ceiling_usd": 1.0}],
)
def test_waiting_for_the_held_lane_needs_no_switch_budget(tmp_path, limits) -> None:
    """An operator can leave a refused switch by choosing to wait instead."""
    items = [RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S)]
    dispatched: list[str] = []
    recovered = False

    def resolve(_item, phase, context):
        held = context.get("routing_awaited_agent_id")
        excluded = context.get("routing_exclusions", {}).get("agent_ids", [])
        lane = held or next(
            lane for lane in ("lane-a", "lane-b", "lane-c") if lane not in excluded
        )
        return _route_decision(
            agent_id=lane, decision_id=f"decision-{lane}-{phase}-{recovered}"
        )

    def dispatch(_item, _phase, context):
        dispatched.append(context["routing"]["assignment"]["agent_id"])
        return _routed_result(
            context, status="completed" if recovered else "vendor_limit"
        )

    def run(action: PolicyAction, **kwargs):
        _write_roadmap(
            tmp_path, items=items, policy=Policy(default_action=action, **limits)
        )
        return execute_roadmap(
            tmp_path, routing_resolver=resolve, dispatch_fn=dispatch, **kwargs
        )

    assert run(PolicyAction.SWITCH)["status"] == "paused"
    held_lane = dispatched[-1]
    dispatched.clear()
    recovered = True

    assert run(PolicyAction.WAIT, resume_escalation=True)["status"] == "completed"
    assert dispatched[0] == held_lane


def test_reconciled_failure_keeps_its_replan_signal(tmp_path) -> None:
    _write_roadmap(
        tmp_path,
        items=[
            RoadmapItem("ri-01", "Item", ItemStatus.APPROVED, 1, Effort.S),
            RoadmapItem(
                "ri-02", "Next", ItemStatus.APPROVED, 2, Effort.S, depends_on=["ri-01"]
            ),
        ],
    )

    def crash(*_args):
        raise RuntimeError("simulated crash")

    with pytest.raises(RuntimeError, match="simulated crash"):
        execute_roadmap(
            tmp_path, routing_resolver=lambda *_: _route_decision(), dispatch_fn=crash
        )

    class ReplanGate:
        def evaluate(self, _gate, _context):
            raise RuntimeError("replan gate reached")

    with pytest.raises(RuntimeError, match="replan gate reached"):
        execute_roadmap(
            tmp_path,
            routing_resolver=lambda *_: pytest.fail("must not reroute failed work"),
            routing_reconciler=lambda attempt: {
                **_routed_result({"routing": attempt}, status="failed"),
                "outcome": "failed:needs redesign",
                "replan": True,
            },
            dispatch_fn=lambda *_: pytest.fail("must not repeat failed work"),
            gate_evaluator=ReplanGate(),
        )
