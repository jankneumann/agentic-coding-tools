"""Tests for lifecycle hook installer output."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALL_HOOKS = REPO_ROOT / "agent-coordinator" / "scripts" / "install_hooks.py"
SCRIPTS_DIR = REPO_ROOT / "agent-coordinator" / "scripts"
MAKEFILE = REPO_ROOT / "agent-coordinator" / "Makefile"


def run_installer(tmp_path: Path, *args: str) -> Path:
    target = tmp_path / "settings.json"
    subprocess.run(
        [
            sys.executable,
            str(INSTALL_HOOKS),
            "--scripts-dir",
            str(SCRIPTS_DIR),
            "--target",
            str(target),
            "--coordination-api-url",
            "http://localhost:8081",
            *args,
        ],
        check=True,
    )
    return target


def test_codex_hooks_use_runtime_identity_and_supported_events(tmp_path: Path) -> None:
    target = run_installer(
        tmp_path,
        "--agent",
        "codex",
        "--agent-id",
        "codex-local",
        "--agent-type",
        "codex",
    )

    hooks = json.loads(target.read_text())["hooks"]

    assert set(hooks) == {"SessionStart", "Stop"}
    commands = [
        hook["command"]
        for hook_group in hooks.values()
        for hook in hook_group
    ]
    assert all("AGENT_ID=" not in command for command in commands)
    assert all("AGENT_TYPE=" not in command for command in commands)
    assert all("COORDINATION_API_URL=" not in command for command in commands)
    assert all("COORDINATION_API_KEY=" not in command for command in commands)
    assert not any("deregister_agent.py" in command for command in commands)


def test_claude_hooks_keep_claude_settings_shape_and_session_end(tmp_path: Path) -> None:
    target = run_installer(
        tmp_path,
        "--agent",
        "claude",
        "--agent-id",
        "claude-local",
        "--agent-type",
        "claude_code",
    )

    settings = json.loads(target.read_text())
    hooks = settings["hooks"]

    assert set(hooks) == {
        "SessionStart",
        "UserPromptSubmit",
        "PostToolUse",
        "Stop",
        "SubagentStop",
        "SessionEnd",
    }
    assert all(
        "matcher" in group and "hooks" in group
        for groups in hooks.values()
        for group in groups
    )

    session_end_commands = [
        hook["command"]
        for group in hooks["SessionEnd"]
        for hook in group["hooks"]
    ]
    assert any("deregister_agent.py" in command for command in session_end_commands)


def _board_hooks(hooks: dict, event: str) -> list[dict]:
    return [
        hook
        for group in hooks[event]
        for hook in group["hooks"]
        if "board_hook.py" in hook["command"]
    ]


def test_claude_hooks_print_board_messages_with_a_five_second_timeout(
    tmp_path: Path,
) -> None:
    target = run_installer(tmp_path, "--agent", "claude")
    hooks = json.loads(target.read_text())["hooks"]

    for event in ("SessionStart", "UserPromptSubmit", "PostToolUse", "Stop"):
        board = _board_hooks(hooks, event)
        assert len(board) == 1, event
        assert board[0]["timeout"] == 5, event
    for event in ("SubagentStop", "SessionEnd"):
        assert not _board_hooks(hooks, event), event


def test_board_hook_runs_after_registration_and_stop_report(tmp_path: Path) -> None:
    target = run_installer(tmp_path, "--agent", "claude")
    hooks = json.loads(target.read_text())["hooks"]

    def order(event: str) -> list[str]:
        return [h["command"] for g in hooks[event] for h in g["hooks"]]

    start = order("SessionStart")
    assert next(i for i, c in enumerate(start) if "register_agent.py" in c) < next(
        i for i, c in enumerate(start) if "board_hook.py" in c
    )
    stop = order("Stop")
    assert next(i for i, c in enumerate(stop) if "report_status.py" in c) < next(
        i for i, c in enumerate(stop) if "board_hook.py" in c
    )


def test_codex_hooks_print_no_board_messages(tmp_path: Path) -> None:
    """Codex hook output handling is unverified (design D9): tool delivery only."""
    target = run_installer(tmp_path, "--agent", "codex")
    hooks = json.loads(target.read_text())["hooks"]
    assert not any(
        "board_hook.py" in hook["command"] for group in hooks.values() for hook in group
    )


def test_makefile_wires_codex_to_hooks_json_without_hook_identity() -> None:
    makefile = MAKEFILE.read_text()

    assert 'CODEX_AGENT_ID    ?= codex-1' in makefile
    assert 'CODEX_AGENT_TYPE  ?= codex' in makefile
    assert '--target "$(HOME)/.codex/hooks.json"' in makefile
    assert '--agent-id "$(CODEX_AGENT_ID)"' not in makefile
    assert '--agent-type "$(CODEX_AGENT_TYPE)"' not in makefile
    assert '--target "$(HOME)/.codex/settings.json"' not in makefile
