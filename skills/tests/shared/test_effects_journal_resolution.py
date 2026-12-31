"""Interrupted-effect resolution, escalation and the park-hook ordering.

Design D5, D6, D9. Spec: effects-journal / Interrupted Effect Resolution;
Replay Policy Registry; Quarantine Escalation and Parking.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parents[2] / "shared"
sys.path.insert(0, str(SHARED))

import effects_journal as ej  # noqa: E402

P = ej.ReplayPolicy
SCOPE = ej.EffectScope("demo-change", "SUBMIT_PR", 7)


def _journal(tmp_path: Path, registry: ej.EffectKindRegistry = ej.DEFAULT_REGISTRY,
             **kwargs: object) -> ej.EffectsJournal:
    return ej.EffectsJournal(
        tmp_path / "effects.jsonl", registry=registry, lock_dir=tmp_path / "locks", **kwargs
    )


def _interrupt(journal: ej.EffectsJournal, kind: str, target: str = "t",
               payload: dict | None = None) -> str:
    """Begin an effect, then drop the effect lock as if the process had been killed."""
    decision = journal.begin(SCOPE, kind, target, payload or {})
    assert decision.action == "execute"
    assert journal._held is not None
    os.close(journal._held[0])
    journal._held = None
    return decision.key


def _events(journal: ej.EffectsJournal) -> list[str]:
    return [json.loads(line)["event"] for line in journal.path.read_text().splitlines()]


class RecordingProbe:
    def __init__(self, answer: ej.ProbeResult | Exception) -> None:
        self.answer = answer
        self.calls: list[ej.EffectRecord] = []

    def __call__(self, record: ej.EffectRecord) -> ej.ProbeResult:
        self.calls.append(record)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


# ------------------------------------------------------------ per policy


def test_replayable_effect_resolves_to_rerun_without_appending(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = _interrupt(journal, "pr_update")
    before = journal.path.read_bytes()

    [resolution] = journal.resolve_interrupted()

    assert resolution.action == "rerun"
    assert resolution.record.key == key and resolution.escalation is None
    assert journal.path.read_bytes() == before


def test_verify_then_skip_present_records_verified_completion(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = _interrupt(journal, "pr_create")
    probe = RecordingProbe(ej.ProbeResult.present({"url": "https://example/pull/3"}))

    [resolution] = journal.resolve_interrupted(probes={"pr_create": probe})

    assert resolution.action == "completed"
    assert probe.calls and probe.calls[0].key == key
    last = json.loads(journal.path.read_text().splitlines()[-1])
    assert last["event"] == "completed"
    assert last["resolution"] == "verified"
    assert last["result"] == {"url": "https://example/pull/3"}
    assert journal.lookup(key).state == "completed"


def test_verify_then_skip_re_runs_when_the_probe_finds_nothing(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    _interrupt(journal, "pr_create")
    [resolution] = journal.resolve_interrupted(
        probes={"pr_create": RecordingProbe(ej.ProbeResult.absent())}
    )
    assert resolution.action == "rerun"
    assert _events(journal) == ["started"]


@pytest.mark.parametrize(
    ("probes", "reason"),
    [
        ({"pr_create": RecordingProbe(ej.ProbeResult.unknown())}, "probe_unknown"),
        ({"pr_create": RecordingProbe(RuntimeError("gh timed out"))}, "probe_unknown"),
        ({"pr_create": lambda record: "present"}, "probe_unknown"),
        ({"pr_create": RecordingProbe(ej.ProbeResult.present({"bad": "a\nb"}))}, "probe_unknown"),
        ({"pr_create": RecordingProbe(ej.ProbeResult.present([]))}, "probe_unknown"),
        ({"pr_create": RecordingProbe(ej.ProbeResult.present(False))}, "probe_unknown"),
        ({}, "probe_missing"),
        (None, "probe_missing"),
    ],
    ids=["unknown", "raises", "wrong-type", "invalid-result", "list-result", "false-result", "missing", "no-probes"],
)
def test_inconclusive_probe_quarantines(tmp_path: Path, probes: dict | None, reason: str) -> None:
    journal = _journal(tmp_path)
    key = _interrupt(journal, "pr_create")

    [resolution] = journal.resolve_interrupted(probes=probes)

    assert resolution.action == "quarantined"
    assert resolution.escalation is not None
    assert resolution.escalation.reason_code == reason
    assert _events(journal) == ["started", "quarantined"]
    assert journal.lookup(key).state == "quarantined"


def test_never_replay_quarantines_without_calling_a_probe(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = _interrupt(journal, "deploy", "staging")
    probe = RecordingProbe(ej.ProbeResult.present({"id": "d-1"}))

    [resolution] = journal.resolve_interrupted(probes={"deploy": probe})

    assert resolution.action == "quarantined"
    assert resolution.escalation.reason_code == "never_replay_interrupted"
    assert resolution.escalation.policy is P.NEVER_REPLAY
    assert probe.calls == []
    line = json.loads(journal.path.read_text().splitlines()[-1])
    assert line["event"] == "quarantined"
    assert line["reason_code"] == "never_replay_interrupted"
    assert line["policy"] == "never_replay"
    assert journal.lookup(key).reason_code == "never_replay_interrupted"


def test_indeterminate_effect_is_resolved_like_an_interrupted_one(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = journal.begin(SCOPE, "deploy", "staging", {}).key
    journal.fail(key, code="timeout_error", outcome="unknown")
    [resolution] = journal.resolve_interrupted()
    assert resolution.action == "quarantined"


# ------------------------------------------------------------ policy changes


def test_stricter_policy_wins_on_resolve(tmp_path: Path) -> None:
    loose = ej.DEFAULT_REGISTRY.with_kinds({"pr_update": P.REPLAYABLE})
    strict = ej.DEFAULT_REGISTRY.with_kinds({"pr_update": P.NEVER_REPLAY})
    key = _interrupt(_journal(tmp_path, loose), "pr_update")

    [resolution] = _journal(tmp_path, strict).resolve_interrupted()

    assert resolution.action == "quarantined"
    assert resolution.escalation.policy is P.NEVER_REPLAY
    assert resolution.escalation.reason_code == "never_replay_interrupted"
    assert resolution.record.key == key


def test_loosening_a_policy_never_loosens_a_started_effect(tmp_path: Path) -> None:
    strict = ej.DEFAULT_REGISTRY.with_kinds({"pr_update": P.NEVER_REPLAY})
    _interrupt(_journal(tmp_path, strict), "pr_update")
    [resolution] = _journal(tmp_path).resolve_interrupted()
    assert resolution.action == "quarantined"


def test_kind_unknown_at_resolve_time_is_never_replayed(tmp_path: Path) -> None:
    extended = ej.DEFAULT_REGISTRY.with_kinds({"send_fax": P.REPLAYABLE})
    _interrupt(_journal(tmp_path, extended), "send_fax")

    [resolution] = _journal(tmp_path).resolve_interrupted()

    assert resolution.action == "quarantined"
    assert resolution.escalation.reason_code == "unknown_kind"
    assert resolution.escalation.policy is P.NEVER_REPLAY


# ------------------------------------------------------------ budget, scope, filters


def test_replay_budget_exhausted(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    for attempt in (1, 2, 3):
        decision = journal.begin(SCOPE, "pr_update", "pr:7", {"title": "x"})
        if decision.action == "resolve_first":
            [resolution] = journal.resolve_interrupted()
            assert resolution.action == "rerun"
            journal._restart(
                decision.key, expected_history=resolution.record.history_digest
            )
        assert journal._held is not None
        os.close(journal._held[0])
        journal._held = None
    assert journal.lookup(decision.key).attempts == 3

    [resolution] = journal.resolve_interrupted()

    assert resolution.action == "quarantined"
    assert resolution.escalation.reason_code == "replay_budget_exhausted"


def test_replay_budget_is_configurable(tmp_path: Path) -> None:
    journal = _journal(tmp_path, replay_budget=1)
    _interrupt(journal, "pr_update")
    [resolution] = journal.resolve_interrupted()
    assert resolution.escalation.reason_code == "replay_budget_exhausted"
    assert ej.DEFAULT_REPLAY_BUDGET == 3
    with pytest.raises(ej.EntryInvalid):
        _journal(tmp_path, replay_budget=0)


def test_old_scope_effects_are_still_resolved(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    old = journal.begin(SCOPE, "pr_update", "pr:7", {}).key
    os.close(journal._held[0])
    journal._held = None
    later = ej.EffectScope("demo-change", "ESCALATE", 8)

    resolutions = journal.resolve_interrupted()
    assert [r.record.key for r in resolutions] == [old]
    assert journal.resolve_interrupted(scope=later) == []
    assert [r.record.key for r in journal.resolve_interrupted(scope=SCOPE)] == [old]


def test_keys_filter_limits_resolution(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    a = _interrupt(journal, "pr_update", "a")
    _interrupt(journal, "pr_update", "b")
    assert [r.record.key for r in journal.resolve_interrupted(keys=[a])] == [a]


def test_absent_journal_resolves_nothing_and_stays_absent(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    assert journal.resolve_interrupted() == []
    assert not journal.path.exists()


def test_completed_and_failed_effects_are_not_examined(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    a = journal.begin(SCOPE, "deploy", "a", {}).key
    journal.complete(a, {})
    b = journal.begin(SCOPE, "deploy", "b", {}).key
    journal.fail(b, code="rejected", outcome="not_performed")
    assert journal.resolve_interrupted() == []


# ------------------------------------------------------------ escalation, blocking, park


def test_escalation_names_the_effect(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = _interrupt(journal, "deploy", "staging")

    [resolution] = journal.resolve_interrupted()

    escalation = resolution.escalation
    assert escalation.name == "effect_quarantined"
    assert escalation.effect_kind == "deploy" and escalation.target == "staging"
    assert escalation.key == key
    for part in ("effect_quarantined", "deploy", "staging", key[:12], "never_replay_interrupted"):
        assert part in escalation.text
    assert escalation.text == (
        f"effect_quarantined: deploy on staging (key {key[:12]}): never_replay_interrupted"
    )


def test_quarantined_effect_blocks_begin(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = _interrupt(journal, "deploy", "staging")
    journal.resolve_interrupted()
    before = journal.path.read_bytes()

    decision = journal.begin(SCOPE, "deploy", "staging", {})

    assert decision.action == "blocked"
    assert decision.escalation is not None and decision.escalation.key == key
    assert decision.escalation.reason_code == "never_replay_interrupted"
    assert journal.path.read_bytes() == before
    assert [e.key for e in journal.blocking_escalations()] == [key]


def test_quarantined_effect_is_not_resolved_again(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    _interrupt(journal, "deploy", "staging")
    journal.resolve_interrupted()
    assert journal.resolve_interrupted() == []


def test_merge_anomaly_is_listed_as_a_blocking_escalation(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = _interrupt(journal, "pr_create")
    line = journal.path.read_text().splitlines()[0]
    other_branch = json.loads(line)
    other_branch["at"] = "2026-01-01T00:00:00Z"  # same attempt 1, started on another branch
    journal.path.write_text(line + "\n" + json.dumps(other_branch, separators=(",", ":")) + "\n")

    [escalation] = journal.blocking_escalations()

    assert escalation.key == key and escalation.reason_code == "merge_anomaly"
    assert journal.begin(SCOPE, "pr_create", "t", {}).action == "blocked"


def test_quarantine_is_durable_before_the_park_hook_runs(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = _interrupt(journal, "deploy", "staging")
    seen: list[tuple[str, str]] = []

    def park(escalation: ej.Escalation) -> None:
        fresh = ej.EffectsJournal(journal.path, lock_dir=tmp_path / "locks")
        seen.append((fresh.lookup(key).state, escalation.text))

    [resolution] = journal.resolve_interrupted(park=park)

    assert seen == [("quarantined", resolution.escalation.text)]


def test_park_hook_is_called_once_per_newly_quarantined_effect(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    _interrupt(journal, "deploy", "a")
    _interrupt(journal, "deploy", "b")
    calls: list[str] = []
    journal.resolve_interrupted(park=lambda e: calls.append(e.target))
    journal.resolve_interrupted(park=lambda e: calls.append(e.target))
    assert calls == ["a", "b"]


def test_park_hook_failure_keeps_the_quarantine(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = _interrupt(journal, "deploy", "staging")

    def park(escalation: ej.Escalation) -> None:
        raise RuntimeError("runner.py escalate exited 1")

    [resolution] = journal.resolve_interrupted(park=park)

    assert resolution.action == "quarantined"
    assert any(w.startswith("park_hook_failed") for w in resolution.warnings)
    assert journal.lookup(key).state == "quarantined"
    assert _events(journal) == ["started", "quarantined"]


# ------------------------------------------------------------ live effect


_HOLDER = textwrap.dedent(
    """
    import sys
    sys.path.insert(0, sys.argv[1])
    import effects_journal as ej
    journal = ej.EffectsJournal(sys.argv[2], lock_dir=sys.argv[3])
    scope = ej.EffectScope("demo-change", "SUBMIT_PR", 7)
    print(journal.begin(scope, "deploy", "staging", {}).action, flush=True)
    sys.stdin.read()
    """
)


@pytest.fixture
def holder(tmp_path: Path) -> Iterator[subprocess.Popen[str]]:
    proc = subprocess.Popen(
        [sys.executable, "-c", _HOLDER, str(SHARED), str(tmp_path / "effects.jsonl"),
         str(tmp_path / "locks")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None
    assert proc.stdout.readline().strip() == "execute"
    yield proc
    if proc.poll() is None:
        proc.kill()
    proc.wait()


def test_live_effect_is_not_resolved(tmp_path: Path, holder: subprocess.Popen[str]) -> None:
    journal = _journal(tmp_path)
    before = journal.path.read_bytes()

    [resolution] = journal.resolve_interrupted()

    assert resolution.action == "in_flight"
    assert resolution.escalation is None
    assert journal.path.read_bytes() == before
