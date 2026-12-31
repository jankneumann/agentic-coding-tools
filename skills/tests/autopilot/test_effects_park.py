"""Autopilot park hook: a quarantine parks the run through ``runner.py escalate`` (design D9).

Spec: effects-journal / "Autopilot park hook escalates the run",
"Park hook failure keeps the quarantine". Contract: contracts/api/effects_park.pyi.
"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
from typing import Any

import pytest

import effects_park
from shared import effects_journal as ej

CHANGE_ID = "demo-change"
PARK_SOURCE = Path(effects_park.__file__)


def _seed_state(repo_root: Path, change_id: str) -> Path:
    change_dir = repo_root / "openspec" / "changes" / change_id
    change_dir.mkdir(parents=True, exist_ok=True)
    state: dict[str, Any] = {
        "schema_version": 3,
        "change_id": change_id,
        "current_phase": "IMPLEMENT",
        "iteration": 0,
        "total_iterations": 4,
        "max_phase_iterations": 3,
        "findings_trend": [],
        "blocking_findings": [],
        "vendor_availability": {},
        "packages_status": {},
        "package_authors": {},
        "implementation_strategy": {},
        "memory_ids": [],
        "handoff_ids": [],
        "last_handoff_id": None,
        "started_at": "2026-05-05T00:00:00+00:00",
        "phase_started_at": "2026-05-05T00:00:00+00:00",
        "previous_phase": None,
        "escalation_reason": None,
        "val_review_enabled": False,
        "cli_review_enabled": True,
        "error": None,
        "phase_archetype": None,
    }
    state_path = change_dir / "loop-state.json"
    state_path.write_text(json.dumps(state, indent=2) + "\n")
    return state_path


def _interrupted_deploy(journal: ej.EffectsJournal, scope: ej.EffectScope) -> str:
    """A deploy whose process died after ``started`` (the effect lock is gone)."""
    key = journal.begin(scope, "deploy", "staging", {"ref": "abc"}).key
    os.close(journal._held[0])
    journal._held = None
    return key


def _last_event(path: Path) -> str:
    return json.loads(path.read_text().splitlines()[-1])["event"]


def test_park_hook_escalates_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state_path = _seed_state(tmp_path, CHANGE_ID)
    monkeypatch.chdir(tmp_path)
    scope = ej.EffectScope.from_loop_state(state_path)
    journal = ej.EffectsJournal.for_change(state_path.parent, lock_dir=tmp_path / "locks")
    key = _interrupted_deploy(journal, scope)

    hook = effects_park.park_on_quarantine(CHANGE_ID)
    seen_on_disk: list[str] = []

    def recording_hook(escalation: ej.Escalation) -> None:
        seen_on_disk.append(_last_event(journal.path))
        hook(escalation)

    def must_not_run() -> dict[str, Any]:
        raise AssertionError("a never_replay effect must not be re-run")

    with pytest.raises(ej.EffectQuarantined) as caught:
        ej.run_effect(journal, scope, "deploy", "staging", {"ref": "abc"},
                      execute=must_not_run, park=recording_hook)

    escalation = caught.value.escalation
    assert caught.value.warnings == ()
    assert seen_on_disk == ["quarantined"]
    assert journal.lookup(key).state == "quarantined"

    state = json.loads(state_path.read_text())
    assert state["current_phase"] == "ESCALATE"
    assert state["previous_phase"] == "IMPLEMENT"
    assert state["escalation_reason"] == escalation.text
    assert escalation.text.startswith("effect_quarantined: deploy on staging (key ek1_")
    assert state["phase_history"][-1]["outcome"] == "host_escalate"


def test_park_hook_failure_keeps_the_quarantine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No loop-state.json: runner.py escalate exits non-zero.
    change_dir = tmp_path / "openspec" / "changes" / CHANGE_ID
    change_dir.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    scope = ej.EffectScope(CHANGE_ID, "IMPLEMENT", 4)
    journal = ej.EffectsJournal.for_change(change_dir, lock_dir=tmp_path / "locks")
    key = _interrupted_deploy(journal, scope)
    lines_before = len(journal.path.read_text().splitlines())

    [resolution] = journal.resolve_interrupted(
        keys=[key], park=effects_park.park_on_quarantine(CHANGE_ID)
    )

    assert resolution.action == "quarantined"
    [warning] = resolution.warnings
    assert warning.startswith("park_hook_failed: ")
    assert "runner.py escalate" in warning
    assert journal.lookup(key).state == "quarantined"
    assert len(journal.path.read_text().splitlines()) == lines_before + 1
    assert not (change_dir / "loop-state.json").exists()


def test_hook_raises_on_a_non_zero_exit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    escalation = ej.Escalation(
        "effect_quarantined", "ek1_" + "a" * 64, "deploy", "staging",
        ej.ReplayPolicy.NEVER_REPLAY, "never_replay_interrupted",
        "effect_quarantined: deploy on staging (key ek1_aaaaaaaa): never_replay_interrupted",
    )
    with pytest.raises(RuntimeError, match="runner.py escalate"):
        effects_park.park_on_quarantine("no-such-change")(escalation)


def test_hook_never_writes_loop_state_directly() -> None:
    tree = ast.parse(PARK_SOURCE.read_text())
    called = set()
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            called.add(func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", ""))
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    assert "save_state" not in called
    assert not {"autopilot", "runner"} & imported
    assert not {"write_text", "write_bytes", "dump"} & called
    source = PARK_SOURCE.read_text()
    assert '"escalate"' in source and "runner.py" in source


def test_hook_matches_the_contract() -> None:
    import inspect

    params = list(inspect.signature(effects_park.park_on_quarantine).parameters)
    assert params == ["change_id"]
    assert callable(effects_park.park_on_quarantine(CHANGE_ID))


def test_a_finished_run_is_reported_as_not_parked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # runner.py escalate exits 0 for a DONE run without parking it.
    state_path = _seed_state(tmp_path, CHANGE_ID)
    state = json.loads(state_path.read_text())
    state["current_phase"] = "DONE"
    state_path.write_text(json.dumps(state))
    monkeypatch.chdir(tmp_path)
    journal = ej.EffectsJournal.for_change(state_path.parent, lock_dir=tmp_path / "locks")
    key = _interrupted_deploy(journal, ej.EffectScope(CHANGE_ID, "SUBMIT_PR", 4))

    [resolution] = journal.resolve_interrupted(
        keys=[key], park=effects_park.park_on_quarantine(CHANGE_ID)
    )

    assert resolution.action == "quarantined"
    [warning] = resolution.warnings
    assert warning.startswith("park_hook_failed: ") and "DONE" in warning
    assert json.loads(state_path.read_text())["current_phase"] == "DONE"


def test_the_hook_parks_the_run_of_the_worktree_it_was_made_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ours = _seed_state(tmp_path / "ours", CHANGE_ID)
    other = _seed_state(tmp_path / "other", CHANGE_ID)
    monkeypatch.chdir(tmp_path / "ours")
    journal = ej.EffectsJournal.for_change(ours.parent, lock_dir=tmp_path / "locks")
    _interrupted_deploy(journal, ej.EffectScope.from_loop_state(ours))
    hook = effects_park.park_on_quarantine(CHANGE_ID)

    monkeypatch.chdir(tmp_path / "other")
    journal.resolve_interrupted(park=hook)
    assert json.loads(ours.read_text())["current_phase"] == "ESCALATE"
    assert json.loads(other.read_text())["current_phase"] == "IMPLEMENT"
