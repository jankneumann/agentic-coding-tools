"""Fault injection: SIGKILL while an effect runs or is being parked (design D4, D6, D7, D9).

A child process runs an effect through ``run_effect`` and kills itself either
before or after performing the side effect. The parent then calls
``run_effect`` for the same effect with a recording executor and probe. The
matrix is 3 policies x 2 kill points.

Spec: effects-journal / Interrupted Effect Resolution (fault-injection scenarios).
NFR: 0 duplicate executions for verify_then_skip / never_replay; exactly one
re-execution for replayable.
"""

from __future__ import annotations

import json
import signal
import subprocess
import sys
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parents[2] / "shared"
sys.path.insert(0, str(SHARED))

import effects_journal as ej  # noqa: E402

CHILD = Path(__file__).resolve().parent / "fixtures" / "effects_journal" / "child_effect.py"
SCOPE = ej.EffectScope("demo-change", "SUBMIT_PR", 7)
TARGET = "openspec/demo-change"
PAYLOAD = {"head": "openspec/demo-change", "base": "main"}
PR_URL = "https://github.com/example/repo/pull/12"

KIND = {"replayable": "pr_update", "verify_then_skip": "pr_create", "never_replay": "deploy"}

# policy, kill point -> (parent execute calls, side effects in total, final event, resolution)
MATRIX = {
    ("replayable", "after_started"): (1, 1, "completed", "executed"),
    ("replayable", "after_side_effect"): (1, 2, "completed", "executed"),
    ("verify_then_skip", "after_started"): (1, 1, "completed", "executed"),
    ("verify_then_skip", "after_side_effect"): (0, 1, "completed", "verified"),
    ("never_replay", "after_started"): (0, 0, "quarantined", None),
    ("never_replay", "after_side_effect"): (0, 1, "quarantined", None),
}


def _side_effects(counter: Path) -> int:
    return len(counter.read_text().splitlines()) if counter.exists() else 0


def _lines(journal_path: Path) -> list[dict]:
    return [json.loads(line) for line in journal_path.read_text().splitlines()]


@pytest.mark.parametrize(("policy", "kill_point"), sorted(MATRIX), ids="-".join)
def test_sigkill_between_started_and_completed(
    tmp_path: Path, policy: str, kill_point: str
) -> None:
    journal_path = tmp_path / "effects.jsonl"
    lock_dir = tmp_path / "locks"
    counter = tmp_path / "side-effects.log"
    kind = KIND[policy]

    child = subprocess.run(
        [sys.executable, str(CHILD), str(SHARED), str(journal_path), str(lock_dir), kind,
         kill_point, str(counter)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert child.returncode == -signal.SIGKILL, child.stderr
    assert [line["event"] for line in _lines(journal_path)] == ["started"]
    child_side_effects = _side_effects(counter)
    assert child_side_effects == (1 if kill_point == "after_side_effect" else 0)

    executions: list[int] = []
    probes: list[ej.EffectRecord] = []

    def execute() -> dict:
        executions.append(1)
        with counter.open("a", encoding="utf-8") as handle:
            handle.write("parent\n")
        return {"url": PR_URL}

    def probe(record: ej.EffectRecord) -> ej.ProbeResult:
        probes.append(record)
        if _side_effects(counter):
            return ej.ProbeResult.present({"url": PR_URL})
        return ej.ProbeResult.absent()

    journal = ej.EffectsJournal(journal_path, lock_dir=lock_dir)
    expected_calls, expected_total, final_event, resolution = MATRIX[(policy, kill_point)]

    if final_event == "quarantined":
        with pytest.raises(ej.EffectQuarantined) as excinfo:
            ej.run_effect(
                journal, SCOPE, kind, TARGET, PAYLOAD, execute=execute, probe=probe
            )
        escalation = excinfo.value.escalation
        assert escalation.reason_code == "never_replay_interrupted"
        assert escalation.effect_kind == kind and escalation.target == TARGET
        assert probes == [], "never_replay must not call a probe"
    else:
        result = ej.run_effect(
            journal, SCOPE, kind, TARGET, PAYLOAD, execute=execute, probe=probe
        )
        assert result == {"url": PR_URL}

    assert len(executions) == expected_calls
    assert _side_effects(counter) == expected_total
    if policy != "replayable":
        assert _side_effects(counter) <= 1, "duplicate execution of a non-replayable effect"
    last = _lines(journal_path)[-1]
    assert last["event"] == final_event
    if resolution is not None:
        assert last["resolution"] == resolution
        assert last["result"] == {"url": PR_URL}

    # A further call never executes again.
    again: list[int] = []
    if final_event == "quarantined":
        with pytest.raises(ej.EffectQuarantined):
            ej.run_effect(journal, SCOPE, kind, TARGET, PAYLOAD, execute=lambda: again.append(1))
    else:
        ej.run_effect(journal, SCOPE, kind, TARGET, PAYLOAD, execute=lambda: again.append(1))
    assert again == []


def test_replayable_effect_is_re_run_exactly_once_after_a_kill(tmp_path: Path) -> None:
    journal_path = tmp_path / "effects.jsonl"
    counter = tmp_path / "side-effects.log"
    subprocess.run(
        [sys.executable, str(CHILD), str(SHARED), str(journal_path), str(tmp_path / "locks"),
         "pr_update", "after_started", str(counter)],
        capture_output=True,
        timeout=60,
    )
    journal = ej.EffectsJournal(journal_path, lock_dir=tmp_path / "locks")
    calls: list[int] = []
    ej.run_effect(journal, SCOPE, "pr_update", TARGET, PAYLOAD, execute=lambda: calls.append(1) or {})
    assert calls == [1]
    events = [line["event"] for line in _lines(journal_path)]
    assert events == ["started", "started", "completed"]
    assert [line.get("attempt") for line in _lines(journal_path)][:2] == [1, 2]


@pytest.mark.parametrize(("kill_point", "child_parks"), [("before_park", 0), ("after_park", 1)])
def test_sigkill_between_quarantined_and_parked(
    tmp_path: Path, kill_point: str, child_parks: int
) -> None:
    """The next caller parks the run: a quarantine nobody was told about is not lost."""
    journal_path = tmp_path / "effects.jsonl"
    parks = tmp_path / "parks.log"
    for point in ("after_started", kill_point):
        child = subprocess.run(
            [sys.executable, str(CHILD), str(SHARED), str(journal_path),
             str(tmp_path / "locks"), "deploy", point, str(parks)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert child.returncode == -signal.SIGKILL, child.stderr
    assert [line["event"] for line in _lines(journal_path)] == ["started", "quarantined"]
    assert _side_effects(parks) == child_parks

    journal = ej.EffectsJournal(journal_path, lock_dir=tmp_path / "locks")
    parked: list[str] = []
    for _ in range(2):
        with pytest.raises(ej.EffectQuarantined):
            ej.run_effect(
                journal, SCOPE, "deploy", TARGET, PAYLOAD,
                execute=lambda: pytest.fail("the effect must not be executed"),
                park=lambda escalation: parked.append(escalation.reason_code),
            )

    assert parked == ["never_replay_interrupted"], "parked once, then acknowledged"
    events = [line["event"] for line in _lines(journal_path)]
    assert events == ["started", "quarantined", "parked"]
