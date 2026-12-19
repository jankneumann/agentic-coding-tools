"""Resolve a session's project, change id and stage from local files.

Shared by register_agent.py, report_status.py and board_hook.py. Stdlib-only and
local-only: nothing here touches the network (design D3, D8).

Resolution order for the stage:

  1. ``loop-state.json`` in the working directory: ``current_phase`` and
     ``change_id``. Source ``loop-state``.
  2. A change id from ``CHANGE_ID``, a branch named ``openspec/<id>``, or the
     worktree name. When ``openspec/changes/<id>/`` exists the stage is derived
     from its ``tasks.md``. Source ``artifacts``.
  3. Otherwise no change and no stage. Source ``none``.

A stage from step 2 is a reading of files, not a statement by the agent.
"""

from __future__ import annotations

import json
import os
import re
import select
import subprocess
import sys
from pathlib import Path
from typing import Any

_TASK_LINE = re.compile(r"^\s*[-*]\s+\[([ xX])\]")
_REMOTE_TAIL = re.compile(r"[/:]([^/:]+)/([^/:]+?)(?:\.git)?/?$")


def read_hook_payload() -> dict[str, Any]:
    """Parse the JSON Claude Code writes to a hook's stdin. ``{}`` on any problem.

    Never blocks on an interactive terminal or on a pipe nobody closes."""
    try:
        stream = sys.stdin
        if stream is None or stream.isatty():
            return {}
        try:
            ready, _, _ = select.select([stream], [], [], 0.5)
            if not ready:
                return {}
        except (AttributeError, ValueError, OSError, TypeError):
            pass  # not a real file descriptor (e.g. StringIO): just read it
        parsed = json.loads(stream.read() or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except Exception:  # noqa: BLE001 - a hook must never fail on its input
        return {}


def delivery_mode(env: dict[str, str] | None = None) -> str:
    """``hook`` for sessions whose hooks print messages, ``tool`` otherwise (D9).

    ``BOARD_DELIVERY_MODE`` wins. Codex sessions stay on ``tool`` because the
    Codex hook contract is unverified (design D9)."""
    env = os.environ if env is None else env
    explicit = (env.get("BOARD_DELIVERY_MODE") or "").strip().lower()
    if explicit in ("hook", "tool"):
        return explicit
    return "tool" if (env.get("AGENT_TYPE") or "").strip().lower() == "codex" else "hook"


def _git(cwd: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", *args], cwd=str(cwd), capture_output=True, text=True,
            timeout=2, check=True,
        )
    except (subprocess.SubprocessError, FileNotFoundError, OSError):
        return ""
    return result.stdout.strip()


def _project(cwd: Path, toplevel: str) -> str:
    remote = _git(cwd, "config", "--get", "remote.origin.url")
    match = _REMOTE_TAIL.search(remote) if remote else None
    if match:
        # A one-segment path makes the host the owner; drop any user:token@ part.
        return f"{match.group(1).rsplit('@', 1)[-1]}/{match.group(2)}"
    return Path(toplevel).name if toplevel else cwd.name


def _read_loop_state(cwd: Path) -> dict[str, Any]:
    try:
        parsed = json.loads((cwd / "loop-state.json").read_text())
    except (OSError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _candidate_ids(env: dict[str, str], branch: str, toplevel: str) -> list[str]:
    """Change ids to try, in the documented order. ``--suffix`` forms are tried
    in full and then without the suffix."""
    raw: list[str] = []
    if env.get("CHANGE_ID", "").strip():
        raw.append(env["CHANGE_ID"].strip())
    if branch.startswith("openspec/"):
        raw.append(branch[len("openspec/"):])
    if toplevel and ".git-worktrees" in Path(toplevel).parts:
        raw.append(Path(toplevel).name)
    out: list[str] = []
    for value in raw:
        for candidate in (value, value.split("--", 1)[0]):
            if candidate and candidate not in out:
                out.append(candidate)
    return out


def _count_tasks(tasks_file: Path) -> tuple[int, int]:
    done = total = 0
    try:
        for line in tasks_file.read_text(errors="replace").splitlines():
            match = _TASK_LINE.match(line)
            if match:
                total += 1
                done += match.group(1) != " "
    except OSError:
        return 0, 0
    return done, total


def _derive(change_dir: Path) -> dict[str, Any]:
    done, total = _count_tasks(change_dir / "tasks.md")
    has_report = any(change_dir.glob("validation-report*"))
    if total and done == total or has_report:
        phase = "validating"
    elif done:
        phase = "implementing"
    else:
        phase = "planning"
    return {
        "phase": phase,
        "tasks_done": done if total else None,
        "tasks_total": total if total else None,
    }


def resolve_stage(cwd: Path | str | None = None,
                  env: dict[str, str] | None = None) -> dict[str, Any]:
    """Return project, change_id, phase, phase_source, tasks_done, tasks_total, branch.

    ``change_id`` and ``phase`` are empty strings and ``phase_source`` is
    ``none`` when nothing can be resolved. Never raises."""
    env = dict(os.environ) if env is None else env
    base = Path(cwd) if cwd else Path.cwd()
    result: dict[str, Any] = {
        "project": base.name, "change_id": "", "phase": "", "phase_source": "none",
        "tasks_done": None, "tasks_total": None, "branch": "",
    }
    try:
        toplevel = _git(base, "rev-parse", "--show-toplevel")
        branch = _git(base, "symbolic-ref", "--short", "HEAD")
        result["project"] = _project(base, toplevel)
        result["branch"] = branch

        loop = _read_loop_state(base)
        loop_phase = loop.get("current_phase")
        candidates = _candidate_ids(env, branch, toplevel)
        if isinstance(loop_phase, str) and loop_phase.strip():
            loop_change = loop.get("change_id")
            result["change_id"] = (
                loop_change if isinstance(loop_change, str) and loop_change
                else (candidates[0] if candidates else "")
            )
            result["phase"] = loop_phase.strip()
            result["phase_source"] = "loop-state"
            return result

        roots = [base] + ([Path(toplevel)] if toplevel else [])
        for candidate in candidates:
            for root in roots:
                change_dir = root / "openspec" / "changes" / candidate
                if change_dir.is_dir():
                    result["change_id"] = candidate
                    result.update(_derive(change_dir))
                    result["phase_source"] = "artifacts"
                    return result
        if candidates:
            # A change id with no artifacts to read: name it, state no stage.
            result["change_id"] = candidates[0]
    except Exception:  # noqa: BLE001 - resolution must never break a hook
        pass
    return result
