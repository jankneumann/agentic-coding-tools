"""Lifecycle scripts send the board fields (spec agent-coordinator.6-10).

Both hook trees are tested: the skill's copy and agent-coordinator/scripts.
"""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[3]
TREES = {
    "skills": REPO / "skills" / "session-bootstrap" / "scripts" / "hooks",
    "coordinator": REPO / "agent-coordinator" / "scripts",
}
SESSION = "sess-abc-123"


def _load(tree: str, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(f"lc_{tree}_{name}", TREES[tree] / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A checkout on branch openspec/add-x with 1 of 2 tasks done."""
    subprocess.run(["git", "init", "-q", "-b", "openspec/add-x", str(tmp_path)], check=True)
    change = tmp_path / "openspec" / "changes" / "add-x"
    change.mkdir(parents=True)
    (change / "tasks.md").write_text("- [x] 1.1 a\n- [ ] 1.2 b\n")
    monkeypatch.chdir(tmp_path)
    for var in ("SESSION_ID", "CHANGE_ID", "AGENT_ID", "AGENT_TYPE", "BOARD_DELIVERY_MODE",
                "COORDINATOR_AGENT_HANDLE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("COORDINATION_API_URL", "https://coordinator.test")
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"session_id": SESSION})))
    return tmp_path


@pytest.mark.parametrize("tree", TREES)
def test_registration_sends_board_fields_and_prints_handle(
    tree: str, checkout: Path, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    hook = _load(tree, "register_agent")
    calls: list[tuple[str, dict]] = []

    def fake_post(_url: str, path: str, payload: dict) -> dict:
        calls.append((path, payload))
        if path == "/discovery/register":
            return {"success": True, "session_id": SESSION, "handle": "claude-2"}
        return {}

    monkeypatch.setenv("AGENT_TYPE", "claude_code")
    monkeypatch.setenv("COORDINATOR_AGENT_HANDLE", "claude-7")
    monkeypatch.setattr(hook, "_post", fake_post)
    hook.main()

    path, body = calls[0]
    assert path == "/discovery/register"
    assert body["session_id"] == SESSION
    assert (body["change_id"], body["phase"], body["phase_source"]) == (
        "add-x", "implementing", "artifacts")
    assert (body["tasks_done"], body["tasks_total"]) == (1, 2)
    assert body["project"]
    assert body["delivery_mode"] == "hook"
    assert body["requested_handle"] == "claude-7"
    assert "claude-2" in capsys.readouterr().out


@pytest.mark.parametrize("tree", TREES)
def test_codex_registers_tool_mode_and_is_told_to_check_inbox(
    tree: str, checkout: Path, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    hook = _load(tree, "register_agent")
    calls: list[dict] = []

    def fake_post(_url: str, path: str, payload: dict) -> dict:
        if path == "/discovery/register":
            calls.append(payload)
            return {"success": True, "session_id": SESSION, "handle": "codex-1"}
        return {}

    monkeypatch.setenv("AGENT_TYPE", "codex")
    monkeypatch.setattr(hook, "_post", fake_post)
    hook.main()
    assert calls[0]["delivery_mode"] == "tool"
    out = capsys.readouterr().out
    assert "codex-1" in out and "check_inbox" in out


@pytest.mark.parametrize("tree", TREES)
def test_registration_without_a_handle_in_the_answer_still_succeeds(
    tree: str, checkout: Path, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    hook = _load(tree, "register_agent")
    monkeypatch.setattr(
        hook, "_post", lambda _u, path, _p: {"success": True} if path == "/discovery/register" else {})
    hook.main()  # must not raise
    assert "Registered session" in capsys.readouterr().out


def _capture_report(hook: Any, monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    sent: list[dict] = []

    class Resp:
        status = 200

        def __enter__(self) -> Resp:
            return self

        def __exit__(self, *_a: Any) -> None:
            return None

        def read(self) -> bytes:
            return b"{}"

    def fake_urlopen(req: Any, timeout: float = 0) -> Resp:
        sent.append({"url": req.full_url, "body": json.loads(req.data)})
        return Resp()

    monkeypatch.setattr(hook, "urlopen", fake_urlopen)
    return sent


@pytest.mark.parametrize("tree", TREES)
def test_stop_report_carries_session_id_and_stage(
    tree: str, checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook = _load(tree, "report_status")
    sent = _capture_report(hook, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["report_status.py"])
    hook.main()
    assert len(sent) == 1 and sent[0]["url"].endswith("/status/report")
    body = sent[0]["body"]
    assert body["session_id"] == SESSION
    assert body["lifecycle_event"] == "stop"
    assert (body["change_id"], body["phase"], body["phase_source"]) == (
        "add-x", "implementing", "artifacts")


@pytest.mark.parametrize("tree", TREES)
def test_repeated_stop_still_refreshes_the_session(
    tree: str, checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook = _load(tree, "report_status")
    sent = _capture_report(hook, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["report_status.py"])
    hook.main()
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"session_id": SESSION})))
    hook.main()  # same phase again: the dedupe cache must not hide last_report_at
    assert len(sent) == 2


@pytest.mark.parametrize("tree", TREES)
def test_subagent_stop_refreshes_parent_and_registers_nothing(
    tree: str, checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook = _load(tree, "report_status")
    sent = _capture_report(hook, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["report_status.py", "--subagent"])
    hook.main()
    assert [s["url"].rsplit("/", 1)[-1] for s in sent] == ["report"]
    assert sent[0]["body"]["session_id"] == SESSION  # the parent's id from the payload
    assert sent[0]["body"]["lifecycle_event"] == "subagent_stop"
    assert not any("discovery" in s["url"] for s in sent)


@pytest.mark.parametrize("tree", TREES)
def test_report_without_session_id_keeps_the_old_shape(
    tree: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook = _load(tree, "report_status")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SESSION_ID", raising=False)
    monkeypatch.setenv("COORDINATION_API_URL", "https://coordinator.test")
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    sent = _capture_report(hook, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["report_status.py"])
    hook.main()
    body = sent[0]["body"]
    assert body["phase"] == "UNKNOWN"
    assert body.get("session_id") in (None, "")


@pytest.mark.parametrize("tree", TREES)
def test_session_end_reports_end_and_keeps_lock_release(
    tree: str, checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook = _load(tree, "deregister_agent")
    calls: list[tuple[str, dict]] = []

    def fake_post(_u: str, path: str, payload: dict) -> dict:
        calls.append((path, payload))
        if path == "/handoffs/write":
            return {"success": True, "handoff_id": "h1"}
        if path == "/locks/release-by-agent":
            return {"released_count": 1}
        return {"success": True}

    monkeypatch.setenv("AGENT_ID", "legacy")
    monkeypatch.setattr(hook, "_post", fake_post)
    hook.main()

    assert [p for p, _ in calls] == ["/handoffs/write", "/locks/release-by-agent", "/status/report"]
    assert calls[0][1]["session_id"] == SESSION
    assert calls[1][1] == {"agent_id": "legacy"}
    end = calls[2][1]
    assert end["session_id"] == SESSION
    assert end["lifecycle_event"] == "end"
    assert end["phase"] == "SESSION_END"


@pytest.mark.parametrize("tree", TREES)
def test_registration_falls_back_to_the_session_start_report(
    tree: str, checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A coordinator without the board route still gets the session-start heartbeat."""
    hook = _load(tree, "register_agent")
    calls: list[tuple[str, dict]] = []

    def fake_post(_url: str, path: str, payload: dict) -> dict | None:
        calls.append((path, payload))
        return None if path == "/discovery/register" else {}

    monkeypatch.setattr(hook, "_post", fake_post)
    hook.main()

    assert [path for path, _ in calls][:2] == ["/discovery/register", "/status/report"]
    fallback = calls[1][1]
    assert fallback["phase"] == "SESSION_START"
    assert fallback["metadata"]["session_id"] == SESSION


@pytest.mark.parametrize("tree", TREES)
def test_successful_registration_sends_no_session_start_report(
    tree: str, checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook = _load(tree, "register_agent")
    paths: list[str] = []

    def fake_post(_url: str, path: str, _payload: dict) -> dict:
        paths.append(path)
        return {"success": True} if path == "/discovery/register" else {}

    monkeypatch.setattr(hook, "_post", fake_post)
    hook.main()
    assert "/status/report" not in paths


@pytest.mark.parametrize("branch", ["openspec/add-x", "main"])
@pytest.mark.parametrize("tree", TREES)
def test_unchanged_stage_is_reported_as_a_heartbeat(
    tree: str, branch: str, checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a change of stage is a phase transition, with or without a stage."""
    subprocess.run(
        ["git", "-C", str(checkout), "symbolic-ref", "HEAD", f"refs/heads/{branch}"], check=True)
    hook = _load(tree, "report_status")
    sent = _capture_report(hook, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["report_status.py"])
    hook.main()
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"session_id": SESSION})))
    hook.main()
    assert [report["body"]["event_type"] for report in sent] == [
        "status.phase_transition", "status.heartbeat"]


@pytest.mark.parametrize("tree", TREES)
def test_escalation_is_announced_once_per_stage(
    tree: str, checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every Stop reports, so a held ESCALATE phase must not re-escalate each turn."""
    (checkout / "loop-state.json").write_text(
        json.dumps({"current_phase": "ESCALATE", "change_id": "add-x"}))
    hook = _load(tree, "report_status")
    sent = _capture_report(hook, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["report_status.py"])
    hook.main()
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"session_id": SESSION})))
    hook.main()
    assert [report["body"]["event_type"] for report in sent] == [
        "status.escalated", "status.heartbeat"]
    assert [report["body"]["needs_human"] for report in sent] == [True, True]
