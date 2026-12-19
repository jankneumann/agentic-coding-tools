"""Stage resolution for the message board (spec agent-coordinator.21-24).

Every test builds its own temporary checkout; nothing reads this repository.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

_MODULE_PATH = (
    Path(__file__).resolve().parents[2]
    / "session-bootstrap" / "scripts" / "hooks" / "board_status.py"
)


@pytest.fixture(scope="module")
def board_status() -> Any:
    spec = importlib.util.spec_from_file_location("board_status_under_test", _MODULE_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _checkout(tmp_path: Path, branch: str, remote: str | None = None) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", branch, str(repo)], check=True)
    if remote:
        subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", remote], check=True)
    return repo


def _tasks(repo: Path, change_id: str, done: int, total: int) -> None:
    change = repo / "openspec" / "changes" / change_id
    change.mkdir(parents=True)
    lines = [f"- [{'x' if i < done else ' '}] {i + 1}.1 task" for i in range(total)]
    (change / "tasks.md").write_text("\n".join(lines) + "\n")


def test_stage_comes_from_loop_state(board_status: Any, tmp_path: Path) -> None:
    repo = _checkout(tmp_path, "openspec/add-x")
    (repo / "loop-state.json").write_text(
        json.dumps({"current_phase": "IMPL_REVIEW", "change_id": "add-x"})
    )
    got = board_status.resolve_stage(repo, env={})
    assert got["phase"] == "IMPL_REVIEW"
    assert got["phase_source"] == "loop-state"
    assert got["change_id"] == "add-x"


def test_stage_derived_from_artifacts_with_counts(board_status: Any, tmp_path: Path) -> None:
    repo = _checkout(tmp_path, "openspec/add-x", remote="git@github.com:acme/widgets.git")
    _tasks(repo, "add-x", done=3, total=10)
    got = board_status.resolve_stage(repo, env={})
    assert (got["change_id"], got["phase"], got["phase_source"]) == (
        "add-x", "implementing", "artifacts")
    assert (got["tasks_done"], got["tasks_total"]) == (3, 10)
    assert got["project"] == "acme/widgets"


def test_planning_and_validating(board_status: Any, tmp_path: Path) -> None:
    repo = _checkout(tmp_path, "openspec/add-x")
    _tasks(repo, "add-x", done=0, total=4)
    assert board_status.resolve_stage(repo, env={})["phase"] == "planning"
    (repo / "openspec" / "changes" / "add-x" / "tasks.md").write_text("- [x] a\n- [x] b\n")
    assert board_status.resolve_stage(repo, env={})["phase"] == "validating"


def test_change_id_env_beats_branch(board_status: Any, tmp_path: Path) -> None:
    repo = _checkout(tmp_path, "feature/other")
    _tasks(repo, "from-env", done=1, total=2)
    got = board_status.resolve_stage(repo, env={"CHANGE_ID": "from-env"})
    assert got["change_id"] == "from-env"
    assert got["phase"] == "implementing"


def test_no_change_resolves_to_none(board_status: Any, tmp_path: Path) -> None:
    repo = _checkout(tmp_path, "main")
    got = board_status.resolve_stage(repo, env={})
    assert got["change_id"] == ""
    assert got["phase"] == ""
    assert got["phase_source"] == "none"
    assert got["project"] == "repo"  # directory name when there is no remote
    assert got["branch"] == "main"


def test_unreadable_loop_state_falls_through(board_status: Any, tmp_path: Path) -> None:
    repo = _checkout(tmp_path, "openspec/add-x")
    _tasks(repo, "add-x", done=1, total=2)
    (repo / "loop-state.json").write_text("{not json")
    got = board_status.resolve_stage(repo, env={})
    assert got["phase_source"] == "artifacts"
    assert got["phase"] == "implementing"


def test_delivery_mode(board_status: Any) -> None:
    assert board_status.delivery_mode({"AGENT_TYPE": "claude_code"}) == "hook"
    assert board_status.delivery_mode({"AGENT_TYPE": "codex"}) == "tool"
    assert board_status.delivery_mode({"AGENT_TYPE": "codex", "BOARD_DELIVERY_MODE": "hook"}) == "hook"


@pytest.mark.parametrize("remote", [
    "https://tok3n@example.com/repo.git",
    "https://user:tok3n@example.com/repo.git",
])
def test_project_never_carries_credentials_from_the_remote(
    board_status: Any, tmp_path: Path, remote: str
) -> None:
    repo = _checkout(tmp_path, "main", remote=remote)
    assert board_status.resolve_stage(str(repo), {})["project"] == "example.com/repo"
