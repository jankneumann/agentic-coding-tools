"""The run_effect wrapper (design D6).

Spec: effects-journal / Effect Wrapper; Quarantine Escalation and Parking.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parents[2] / "shared"
sys.path.insert(0, str(SHARED))

import effects_journal as ej  # noqa: E402

SCOPE = ej.EffectScope("demo-change", "SUBMIT_PR", 7)
PAYLOAD = {"head": "openspec/demo-change", "base": "main"}


@pytest.fixture
def journal(tmp_path: Path) -> ej.EffectsJournal:
    return ej.EffectsJournal(tmp_path / "effects.jsonl", lock_dir=tmp_path / "locks")


class Executor:
    def __init__(self, result: object = None, error: BaseException | None = None) -> None:
        self.result = {"url": "https://example/pull/1"} if result is None else result
        self.error = error
        self.calls = 0

    def __call__(self) -> object:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.result


def _lines(journal: ej.EffectsJournal) -> list[dict]:
    return [json.loads(line) for line in journal.path.read_text().splitlines()]


def _interrupt(journal: ej.EffectsJournal, kind: str, target: str = "t") -> str:
    key = journal.begin(SCOPE, kind, target, PAYLOAD).key
    os.close(journal._held[0])
    journal._held = None
    return key


def test_clean_run_records_started_then_completed(journal: ej.EffectsJournal) -> None:
    execute = Executor()

    result = ej.run_effect(journal, SCOPE, "pr_create", "t", PAYLOAD, execute=execute)

    assert result == {"url": "https://example/pull/1"}
    assert execute.calls == 1
    lines = _lines(journal)
    assert [line["event"] for line in lines] == ["started", "completed"]
    assert lines[1]["result"] == {"url": "https://example/pull/1"}
    assert lines[1]["resolution"] == "executed"
    assert journal._held is None


def test_second_call_skips(journal: ej.EffectsJournal) -> None:
    ej.run_effect(journal, SCOPE, "pr_create", "t", PAYLOAD, execute=Executor())
    before = journal.path.read_bytes()
    execute = Executor({"url": "different"})

    result = ej.run_effect(journal, SCOPE, "pr_create", "t", PAYLOAD, execute=execute)

    assert execute.calls == 0
    assert result == {"url": "https://example/pull/1"}
    assert journal.path.read_bytes() == before


def test_ambiguous_exception_leaves_the_effect_unresolved(journal: ej.EffectsJournal) -> None:
    execute = Executor(error=TimeoutError("gh pr create timed out"))

    with pytest.raises(TimeoutError):
        ej.run_effect(journal, SCOPE, "pr_create", "t", PAYLOAD, execute=execute)

    last = _lines(journal)[-1]
    assert last["event"] == "failed"
    assert last["outcome"] == "unknown"
    assert last["error"]["code"] == "timeout_error"
    assert "timed out" not in journal.path.read_text()
    assert journal.lookup(last["key"]).state == "indeterminate"
    assert journal._held is None


def test_exit_code_of_a_failed_command_is_recorded(journal: ej.EffectsJournal) -> None:
    import subprocess

    error = subprocess.CalledProcessError(128, ["git", "push"], stderr="token=abc")
    with pytest.raises(subprocess.CalledProcessError):
        ej.run_effect(journal, SCOPE, "git_push", "ref", PAYLOAD, execute=Executor(error=error))
    last = _lines(journal)[-1]
    assert last["error"] == {"code": "called_process_error", "exit_code": 128}
    assert "token" not in journal.path.read_text()


def test_definitive_non_performance_is_recorded(journal: ej.EffectsJournal) -> None:
    execute = Executor(error=ej.EffectNotPerformed("auth_rejected", 128))

    with pytest.raises(ej.EffectNotPerformed):
        ej.run_effect(journal, SCOPE, "pr_create", "t", PAYLOAD, execute=execute)

    last = _lines(journal)[-1]
    assert last["event"] == "failed"
    assert last["outcome"] == "not_performed"
    assert last["error"] == {"code": "auth_rejected", "exit_code": 128}

    retry = Executor()
    ej.run_effect(journal, SCOPE, "pr_create", "t", PAYLOAD, execute=retry)
    assert retry.calls == 1
    assert _lines(journal)[-2]["attempt"] == 2


def test_effect_not_performed_validates_its_code() -> None:
    error = ej.EffectNotPerformed("auth_rejected")
    assert error.code == "auth_rejected" and error.exit_code is None
    with pytest.raises(ej.EntryInvalid):
        ej.EffectNotPerformed("Not A Code")


def test_invalid_result_is_recorded_as_unknown(journal: ej.EffectsJournal) -> None:
    with pytest.raises(ej.EntryInvalid):
        ej.run_effect(
            journal, SCOPE, "pr_create", "t", PAYLOAD, execute=Executor({"log": "a\nb"})
        )
    last = _lines(journal)[-1]
    assert last["event"] == "failed" and last["outcome"] == "unknown"
    assert last["error"]["code"] == "result_invalid"


def test_run_effect_holds_the_effect_lock_while_executing(
    journal: ej.EffectsJournal, tmp_path: Path
) -> None:
    other = ej.EffectsJournal(journal.path, lock_dir=tmp_path / "locks")
    seen: list[str] = []

    def execute() -> dict:
        seen.append(other.begin(SCOPE, "pr_update", "pr:7", {}).action)
        return {}

    ej.run_effect(journal, SCOPE, "pr_create", "t", PAYLOAD, execute=execute)
    assert seen == ["in_flight"]


def test_in_flight_effect_raises(journal: ej.EffectsJournal, tmp_path: Path) -> None:
    journal.begin(SCOPE, "pr_create", "t", PAYLOAD)
    other = ej.EffectsJournal(journal.path, lock_dir=tmp_path / "locks")
    execute = Executor()
    with pytest.raises(ej.EffectInFlight):
        ej.run_effect(other, SCOPE, "pr_create", "t", PAYLOAD, execute=execute)
    assert execute.calls == 0


def test_interrupted_replayable_effect_is_re_run(journal: ej.EffectsJournal) -> None:
    key = _interrupt(journal, "pr_update")
    execute = Executor({"title": "x"})

    result = ej.run_effect(journal, SCOPE, "pr_update", "t", PAYLOAD, execute=execute)

    assert result == {"title": "x"} and execute.calls == 1
    assert [line["event"] for line in _lines(journal)] == ["started", "started", "completed"]
    assert journal.lookup(key).attempts == 2


def test_interrupted_verify_then_skip_effect_uses_the_probe(journal: ej.EffectsJournal) -> None:
    _interrupt(journal, "pr_create")
    execute = Executor()
    probe = lambda record: ej.ProbeResult.present({"url": "https://example/pull/9"})  # noqa: E731

    result = ej.run_effect(
        journal, SCOPE, "pr_create", "t", PAYLOAD, execute=execute, probe=probe
    )

    assert result == {"url": "https://example/pull/9"}
    assert execute.calls == 0


def test_no_loop_state_no_hook(journal: ej.EffectsJournal) -> None:
    scope = ej.EffectScope.standalone("demo-change", "cleanup-feature")
    key = journal.begin(scope, "teardown", "worktree:demo-change", {}).key
    os.close(journal._held[0])
    journal._held = None
    execute = Executor()

    with pytest.raises(ej.EffectQuarantined) as excinfo:
        ej.run_effect(journal, scope, "teardown", "worktree:demo-change", {}, execute=execute)

    assert execute.calls == 0
    assert excinfo.value.escalation.key == key
    assert excinfo.value.escalation.text in str(excinfo.value)
    assert [e.key for e in journal.blocking_escalations()] == [key]


def test_quarantined_effect_raises_on_every_later_call(journal: ej.EffectsJournal) -> None:
    _interrupt(journal, "deploy")
    with pytest.raises(ej.EffectQuarantined):
        ej.run_effect(journal, SCOPE, "deploy", "t", PAYLOAD, execute=Executor())
    parked: list[ej.Escalation] = []
    for _ in range(2):
        with pytest.raises(ej.EffectQuarantined) as excinfo:
            ej.run_effect(
                journal, SCOPE, "deploy", "t", PAYLOAD, execute=Executor(), park=parked.append
            )
        assert excinfo.value.escalation.reason_code == "never_replay_interrupted"
    assert len(parked) == 1, "the first caller had no hook; the first one with a hook parks"


def test_park_hook_receives_the_escalation_once(journal: ej.EffectsJournal) -> None:
    _interrupt(journal, "deploy")
    parked: list[ej.Escalation] = []
    with pytest.raises(ej.EffectQuarantined) as excinfo:
        ej.run_effect(
            journal, SCOPE, "deploy", "t", PAYLOAD, execute=Executor(), park=parked.append
        )
    assert parked == [excinfo.value.escalation]


def test_park_hook_failure_keeps_the_quarantine(journal: ej.EffectsJournal) -> None:
    key = _interrupt(journal, "deploy")

    def park(escalation: ej.Escalation) -> None:
        raise OSError("runner.py not found")

    with pytest.raises(ej.EffectQuarantined) as excinfo:
        ej.run_effect(journal, SCOPE, "deploy", "t", PAYLOAD, execute=Executor(), park=park)

    assert any(w.startswith("park_hook_failed") for w in excinfo.value.warnings)
    assert journal.lookup(key).state == "quarantined"
    assert _lines(journal)[-1]["event"] == "quarantined"


def test_an_attempt_replaced_before_it_executes_is_not_executed(tmp_path: Path) -> None:
    """A slow observer leaves time for a checkout to bring in the finished effect."""
    other = ej.EffectsJournal(tmp_path / "other.jsonl", lock_dir=tmp_path / "locks")
    ej.run_effect(other, SCOPE, "deploy", "staging", {}, execute=lambda: {"id": 1})

    path = tmp_path / "effects.jsonl"
    journal = ej.EffectsJournal(
        path, lock_dir=tmp_path / "locks",
        on_append=lambda _line: path.write_bytes(other.path.read_bytes()),
    )
    executed: list[bool] = []
    result = ej.run_effect(
        journal, SCOPE, "deploy", "staging", {}, execute=lambda: {"ran": executed.append(True)}
    )
    assert executed == []
    assert dict(result) == {"id": 1}
    assert journal._effect_lock_is_free()


def test_an_attempt_merged_as_unknown_before_it_executes_is_not_executed(tmp_path: Path) -> None:
    path = tmp_path / "effects.jsonl"

    def merge_unknown_outcome(line: dict) -> None:
        if line["event"] != "started":
            return
        fields = {k: v for k, v in line.items() if k not in ("event", "policy")}
        failed = {**fields, "event": "failed", "outcome": "unknown", "error": {"code": "timeout"}}
        with path.open("ab") as handle:
            handle.write(ej._encode_entry(failed))

    journal = ej.EffectsJournal(path, lock_dir=tmp_path / "l", on_append=merge_unknown_outcome)
    executed: list[bool] = []
    with pytest.raises(ej.EffectQuarantined) as caught:
        ej.run_effect(
            journal, SCOPE, "deploy", "staging", {}, execute=lambda: {"ran": executed.append(True)}
        )
    assert executed == []
    assert caught.value.escalation.reason_code == "never_replay_interrupted"
