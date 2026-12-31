"""Safety rules that keep a stale line, a full file or a second caller from causing a replay.

Design D1, D4, D8, D9, D10. Spec: effects-journal / Effect Lifecycle; Quarantine
Escalation and Parking; Bounded Entries Without Transcripts; Corruption and Merge Handling.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

SHARED = Path(__file__).resolve().parents[2] / "shared"
sys.path.insert(0, str(SHARED))

import effects_journal as ej  # noqa: E402

SCOPE = ej.EffectScope("demo-change", "SUBMIT_PR", 7)
LATER = "2026-12-10T12:00:01Z"


def _journal(tmp_path: Path, **kwargs: Any) -> ej.EffectsJournal:
    return ej.EffectsJournal(tmp_path / "effects.jsonl", lock_dir=tmp_path / "locks", **kwargs)


def _lines(journal: ej.EffectsJournal) -> list[dict[str, Any]]:
    return [json.loads(line) for line in journal.path.read_text().splitlines()]


def _die(journal: ej.EffectsJournal) -> None:
    """Drop the effect lock as the kernel does when the executing process dies."""
    assert journal._held is not None
    os.close(journal._held[0])
    journal._held = None


def _digest(journal: ej.EffectsJournal, key: str) -> str:
    """What an operator reads from ``status`` before deciding."""
    record = journal.lookup(key)
    assert record is not None
    return record.history_digest


def _must_not_run() -> dict[str, Any]:
    raise AssertionError("the effect must not be executed")


def _fill(journal: ej.EffectsJournal, count: int) -> None:
    """Append ``count`` lines of effects that need no further line."""
    with journal.path.open("ab") as handle:
        for index in range(count):
            identity = ej._identity_fields(
                SCOPE, "pr_update", f"filler-{index // 2}", ej.operation_digest({})
            )
            event, fields = (
                ("requested", {"policy": "replayable"})
                if index % 2 == 0
                else ("cancelled", {"reason_code": "aborted"})
            )
            handle.write(ej._encode_entry(ej._build_entry(event, identity, LATER, **fields)))


# ------------------------------------------------------------ closing lines name their attempt


def test_every_closing_line_names_the_attempt_it_closes(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = journal.begin(SCOPE, "deploy", "staging", {}).key
    journal.fail(key, code="rejected", outcome="not_performed")
    journal.begin(SCOPE, "deploy", "staging", {})
    _die(journal)
    journal.resolve_interrupted()
    journal.release_quarantine(
        key, verdict="happened", decided_by="jan",
        history_digest=_digest(journal, key),
    )
    assert [(line["event"], line["attempt"]) for line in _lines(journal)] == [
        ("started", 1), ("failed", 1), ("started", 2), ("quarantined", 2), ("completed", 2),
    ]


@pytest.mark.parametrize("event", ["failed", "completed"])
def test_a_merged_outcome_of_an_older_attempt_quarantines(tmp_path: Path, event: str) -> None:
    ours = _journal(tmp_path)
    key = ours.begin(SCOPE, "deploy", "staging", {}).key
    shared = ours.path.read_bytes()
    ours.fail(key, code="rejected", outcome="not_performed")
    ours.begin(SCOPE, "deploy", "staging", {})  # attempt 2 may have deployed
    _die(ours)

    (tmp_path / "theirs").mkdir()
    theirs = _journal(tmp_path / "theirs", clock=lambda: LATER)
    theirs.path.write_bytes(shared)
    fields: dict[str, Any] = (
        {"outcome": "not_performed", "error": {"code": "rejected"}}
        if event == "failed"
        else {"result": {}, "resolution": "executed"}
    )
    theirs._append_event(key, event, ("started",), **fields)
    stale = theirs.path.read_bytes()[len(shared):]
    ours.path.write_bytes(ours.path.read_bytes() + stale)  # what merge=union produces

    record = ours.lookup(key)
    assert record is not None
    assert (record.state, record.reason_code) == ("quarantined", "merge_anomaly")
    with pytest.raises(ej.EffectQuarantined):
        ej.run_effect(ours, SCOPE, "deploy", "staging", {}, execute=_must_not_run)


# ------------------------------------------------------------ one lock per file


def test_every_path_to_one_journal_uses_the_same_lock(tmp_path: Path) -> None:
    (tmp_path / "real").mkdir()
    (tmp_path / "alias").symlink_to(tmp_path / "real", target_is_directory=True)
    locks = tmp_path / "locks"
    first = ej.EffectsJournal(tmp_path / "real" / "effects.jsonl", lock_dir=locks)
    second = ej.EffectsJournal(tmp_path / "alias" / "effects.jsonl", lock_dir=locks)
    assert first.begin(SCOPE, "deploy", "staging", {}).action == "execute"
    assert second.begin(SCOPE, "deploy", "staging", {}).action == "in_flight"


def test_a_relative_path_uses_the_same_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    first = _journal(tmp_path)
    second = ej.EffectsJournal("effects.jsonl", lock_dir=tmp_path / "locks")
    assert first.begin(SCOPE, "deploy", "staging", {}).action == "execute"
    assert second.begin(SCOPE, "deploy", "staging", {}).action == "in_flight"


# ------------------------------------------------------------ room for the closing lines


def test_begin_refuses_when_its_closing_lines_would_not_fit(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    _fill(journal, ej.MAX_JOURNAL_LINES - 3)
    before = journal.path.read_bytes()
    with pytest.raises(ej.JournalFull):
        ej.run_effect(journal, SCOPE, "deploy", "staging", {}, execute=_must_not_run)
    assert journal.path.read_bytes() == before


def test_the_last_effect_can_always_be_closed(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    _fill(journal, ej.MAX_JOURNAL_LINES - 4)
    key = journal.begin(SCOPE, "deploy", "staging", {}).key
    journal.fail(key, code="timeout_error", outcome="unknown")
    [resolution] = journal.resolve_interrupted()
    assert resolution.action == "quarantined"
    journal.release_quarantine(
        key, verdict="not_performed", decided_by="jan",
        history_digest=_digest(journal, key),
    )
    assert len(_lines(journal)) == ej.MAX_JOURNAL_LINES
    with pytest.raises(ej.JournalFull):
        journal.begin(SCOPE, "deploy", "staging", {})


def test_room_reserved_for_an_open_effect_is_not_given_away(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    _fill(journal, ej.MAX_JOURNAL_LINES - 6)
    key = journal.begin(SCOPE, "deploy", "staging", {}).key
    _die(journal)  # 5 lines left, 3 of them reserved
    before = journal.path.read_bytes()
    with pytest.raises(ej.JournalFull):
        journal.begin(SCOPE, "deploy", "production", {})
    assert journal.path.read_bytes() == before
    journal.request(SCOPE, "deploy", "production", {})  # itself and its cancel fit
    with pytest.raises(ej.JournalFull):
        journal.request(SCOPE, "deploy", "canary", {})
    [resolution] = journal.resolve_interrupted(keys=[key])
    assert resolution.action == "quarantined"


# ------------------------------------------------------------ fold-only quarantines


def _merge_anomaly(tmp_path: Path) -> tuple[ej.EffectsJournal, str]:
    """Two branches started attempt 1 of the same effect."""
    journal = _journal(tmp_path)
    key = journal.begin(SCOPE, "deploy", "staging", {}).key
    _die(journal)
    line = _lines(journal)[0]
    with journal.path.open("a") as handle:
        handle.write(json.dumps({**line, "at": LATER}, separators=(",", ":")) + "\n")
    return journal, key


def test_a_merge_anomaly_is_recorded_and_parked_once(tmp_path: Path) -> None:
    journal, key = _merge_anomaly(tmp_path)
    parked: list[tuple[str, str]] = []

    def park(escalation: ej.Escalation) -> None:
        parked.append((_lines(journal)[-1]["event"], escalation.reason_code))

    for _ in range(2):
        with pytest.raises(ej.EffectQuarantined) as caught:
            ej.run_effect(
                journal, SCOPE, "deploy", "staging", {}, execute=_must_not_run, park=park
            )
        assert caught.value.escalation.reason_code == "merge_anomaly"

    assert parked == [("quarantined", "merge_anomaly")]  # durable before the hook, once
    assert [line["event"] for line in _lines(journal)] == [
        "started", "started", "quarantined", "parked",
    ]
    record = journal.lookup(key)
    assert record is not None and record.state == "quarantined"


def test_resolve_interrupted_records_a_merge_anomaly(tmp_path: Path) -> None:
    journal, key = _merge_anomaly(tmp_path)
    parked: list[str] = []
    [resolution] = journal.resolve_interrupted(park=lambda e: parked.append(e.key))
    assert (resolution.action, resolution.record.reason_code) == ("quarantined", "merge_anomaly")
    assert parked == [key]
    assert journal.resolve_interrupted(park=lambda e: parked.append(e.key)) == []
    assert parked == [key]


def test_a_recorded_merge_anomaly_can_be_released(tmp_path: Path) -> None:
    journal, key = _merge_anomaly(tmp_path)
    journal.resolve_interrupted()
    journal.release_quarantine(
        key, verdict="not_performed", decided_by="jan",
        history_digest=_digest(journal, key),
    )
    decision = journal.begin(SCOPE, "deploy", "staging", {})
    assert (decision.action, decision.attempt) == ("execute", 2)


def test_an_anomaly_before_any_start_can_be_recorded_and_released(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = journal.request(SCOPE, "deploy", "staging", {})
    journal.cancel(key, reason_code="aborted")
    line = _lines(journal)[-1]
    with journal.path.open("a") as handle:
        handle.write(json.dumps({**line, "at": LATER}, separators=(",", ":")) + "\n")
    [resolution] = journal.resolve_interrupted()
    assert resolution.action == "quarantined"
    assert _lines(journal)[-1]["attempt"] == 0
    journal.release_quarantine(
        key, verdict="not_performed", decided_by="jan",
        history_digest=_digest(journal, key),
    )
    assert journal.begin(SCOPE, "deploy", "staging", {}).attempt == 1


# ------------------------------------------------------------ only the executing caller closes


def test_another_caller_cannot_close_a_running_effect(tmp_path: Path) -> None:
    running, other = _journal(tmp_path), _journal(tmp_path)
    key = running.begin(SCOPE, "deploy", "staging", {}).key
    before = running.path.read_bytes()
    with pytest.raises(ej.IllegalTransition):
        other.fail(key, code="rejected", outcome="not_performed")
    with pytest.raises(ej.IllegalTransition):
        other.complete(key, {})
    assert running.path.read_bytes() == before
    running.complete(key, {})
    record = running.lookup(key)
    assert record is not None and record.state == "completed"


def test_an_interrupted_effect_is_closed_only_by_resolution(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = journal.begin(SCOPE, "deploy", "staging", {}).key
    _die(journal)
    with pytest.raises(ej.IllegalTransition):
        journal.fail(key, code="rejected", outcome="not_performed")
    assert [r.action for r in journal.resolve_interrupted()] == ["quarantined"]


def _elsewhere(tmp_path: Path, name: str) -> ej.EffectsJournal:
    """The same journal in another worktree, which has its own file and locks."""
    (tmp_path / name).mkdir()
    return ej.EffectsJournal(
        tmp_path / name / "effects.jsonl", lock_dir=tmp_path / name / "locks", clock=lambda: LATER
    )


def _newer_attempt(tmp_path: Path, running: ej.EffectsJournal, key: str) -> bytes:
    """Another worktree gives up on the running attempt and starts attempt 2."""
    other = _elsewhere(tmp_path, "other")
    other.path.write_bytes(running.path.read_bytes())
    other.resolve_interrupted()
    other.release_quarantine(
        key, verdict="not_performed", decided_by="jan",
        history_digest=_digest(other, key),
    )
    assert other.begin(SCOPE, "deploy", "staging", {}).attempt == 2
    return other.path.read_bytes()


def _same_attempt_number(tmp_path: Path, running: ej.EffectsJournal, key: str) -> bytes:
    """A checkout brings in a branch that started its own attempt 1."""
    other = _elsewhere(tmp_path, "other")
    assert other.begin(SCOPE, "deploy", "staging", {}).attempt == 1
    return other.path.read_bytes()


def _no_attempt(tmp_path: Path, running: ej.EffectsJournal, key: str) -> bytes:
    """A checkout brings in a branch that never started the effect."""
    return b""


@pytest.mark.parametrize("arrives", [_newer_attempt, _same_attempt_number, _no_attempt])
@pytest.mark.parametrize("outcome", ["completed", "failed"])
def test_an_outcome_never_closes_an_attempt_it_is_not_about(
    tmp_path: Path, arrives: Any, outcome: str
) -> None:
    running = _journal(tmp_path)
    key = running.begin(SCOPE, "deploy", "staging", {}).key
    arrived = arrives(tmp_path, running, key)
    running.path.write_bytes(arrived)

    with pytest.raises(ej.IllegalTransition):
        if outcome == "completed":
            running.complete(key, {})
        else:
            running.fail(key, code="rejected", outcome="not_performed")

    assert running.path.read_bytes() == arrived
    # The attempt can never be closed by this instance, so it must not keep the lock.
    if arrived:
        assert running.begin(SCOPE, "deploy", "staging", {}).action == "resolve_first"
        assert [r.action for r in running.resolve_interrupted()] == ["quarantined"]
    else:
        assert running.begin(SCOPE, "deploy", "prod", {}).action == "execute"


def test_a_line_about_another_effect_does_not_stop_the_outcome(tmp_path: Path) -> None:
    running = _journal(tmp_path)
    key = running.begin(SCOPE, "deploy", "staging", {}).key
    other = _elsewhere(tmp_path, "other")
    other.begin(SCOPE, "deploy", "prod", {})
    running.path.write_bytes(other.path.read_bytes() + running.path.read_bytes())
    running.complete(key, {})
    record = running.lookup(key)
    assert record is not None and record.state == "completed"


def test_run_effect_does_not_replay_after_a_newer_attempt_arrives(tmp_path: Path) -> None:
    running = _journal(tmp_path)

    def execute() -> dict[str, Any]:
        key = _lines(running)[-1]["key"]
        running.path.write_bytes(_newer_attempt(tmp_path, running, key))
        raise ej.EffectNotPerformed("rejected")

    with pytest.raises(ej.EffectNotPerformed):
        ej.run_effect(running, SCOPE, "deploy", "staging", {}, execute=execute)
    with pytest.raises(ej.EffectQuarantined):
        ej.run_effect(running, SCOPE, "deploy", "staging", {}, execute=_must_not_run)


def test_a_rerun_is_not_decided_on_a_history_that_was_replaced(tmp_path: Path) -> None:
    """A checkout between the decision and the restart brings the same attempt, never replayable."""
    journal = _journal(tmp_path)
    journal.begin(SCOPE, "pr_update", "main", {})
    _die(journal)
    stricter = ej.EffectsJournal(
        tmp_path / "stricter.jsonl",
        lock_dir=tmp_path / "stricter-locks",
        clock=lambda: LATER,
        registry=ej.EffectKindRegistry({"pr_update": ej.ReplayPolicy.NEVER_REPLAY}),
    )
    stricter.begin(SCOPE, "pr_update", "main", {})
    resolve = journal.resolve_interrupted

    def checkout_after_resolving(**kwargs: Any) -> list[ej.Resolution]:
        resolutions = resolve(**kwargs)
        if resolutions[0].action == "rerun":
            journal.path.write_bytes(stricter.path.read_bytes())
        return resolutions

    journal.resolve_interrupted = checkout_after_resolving  # type: ignore[method-assign]
    with pytest.raises(ej.EffectQuarantined) as caught:
        ej.run_effect(journal, SCOPE, "pr_update", "main", {}, execute=_must_not_run)
    assert caught.value.escalation.reason_code == "never_replay_interrupted"


def _never_replay_twin(tmp_path: Path) -> bytes:
    """The same effect's attempt 1, started on a branch that must never repeat it."""
    twin = ej.EffectsJournal(
        tmp_path / "twin.jsonl",
        lock_dir=tmp_path / "twin-locks",
        clock=lambda: LATER,
        registry=ej.EffectKindRegistry({"pr_create": ej.ReplayPolicy.NEVER_REPLAY}),
    )
    twin.begin(SCOPE, "pr_create", "main", {})
    return twin.path.read_bytes()


@pytest.mark.parametrize(
    "answer", [ej.ProbeResult.present({"number": 5}), ej.ProbeResult.absent(), ej.ProbeResult.unknown()]
)
def test_a_probe_answer_does_not_apply_to_an_attempt_that_replaced_the_probed_one(
    tmp_path: Path, answer: ej.ProbeResult
) -> None:
    journal = _journal(tmp_path)
    journal.begin(SCOPE, "pr_create", "main", {})
    _die(journal)
    replacement = _never_replay_twin(tmp_path)
    parked: list[ej.Escalation] = []

    def probe(_record: ej.EffectRecord) -> ej.ProbeResult:
        journal.path.write_bytes(replacement)
        return answer

    with pytest.raises(ej.EffectQuarantined):
        ej.run_effect(
            journal, SCOPE, "pr_create", "main", {},
            execute=_must_not_run, probe=probe, park=parked.append,
        )
    assert [escalation.reason_code for escalation in parked] == ["never_replay_interrupted"]


def test_a_rerun_is_never_answered_for_a_replaced_attempt(tmp_path: Path) -> None:
    """A direct caller has no later check like the restart in ``run_effect``."""
    journal = _journal(tmp_path)
    journal.begin(SCOPE, "pr_create", "main", {})
    _die(journal)
    replacement = _never_replay_twin(tmp_path)

    def probe(_record: ej.EffectRecord) -> ej.ProbeResult:
        journal.path.write_bytes(replacement)
        return ej.ProbeResult.absent()

    [resolution] = journal.resolve_interrupted(probes={"pr_create": probe})
    assert (resolution.action, resolution.record.reason_code) == (
        "quarantined", "never_replay_interrupted",
    )


def test_an_effect_that_was_closed_during_the_probe_is_not_reported_as_live(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = journal.begin(SCOPE, "pr_create", "main", {}).key
    started = journal.path.read_bytes()
    journal.fail(key, code="refused", outcome="not_performed")
    closed = journal.path.read_bytes()
    journal.path.write_bytes(started)

    def probe(_record: ej.EffectRecord) -> ej.ProbeResult:
        journal.path.write_bytes(closed)
        return ej.ProbeResult.unknown()

    result = ej.run_effect(
        journal, SCOPE, "pr_create", "main", {}, execute=lambda: {"number": 7}, probe=probe
    )
    assert result == {"number": 7}
    assert journal.lookup(key).attempts == 2


def test_an_effect_that_disappears_during_the_probe_has_no_resolution(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    journal.begin(SCOPE, "pr_create", "main", {})
    _die(journal)

    def probe(_record: ej.EffectRecord) -> ej.ProbeResult:
        journal.path.write_bytes(b"")
        return ej.ProbeResult.present({"number": 5})

    assert journal.resolve_interrupted(probes={"pr_create": probe}) == []
    assert journal.path.read_bytes() == b""


@pytest.mark.parametrize(
    ("answer", "action"),
    [(ej.ProbeResult.present({"number": 5}), "completed"), (ej.ProbeResult.unknown(), "quarantined")],
)
def test_a_checkout_right_after_the_append_does_not_change_the_resolution(
    tmp_path: Path, answer: ej.ProbeResult, action: str
) -> None:
    appended: list[bytes] = []

    def checkout(_entry: Any) -> None:
        if armed:
            appended.append(journal.path.read_bytes())
            journal.path.write_bytes(b"")

    armed: list[bool] = []
    journal = _journal(tmp_path, on_append=checkout)
    journal.begin(SCOPE, "pr_create", "main", {})
    _die(journal)
    armed.append(True)
    parked: list[ej.Escalation] = []

    [resolution] = journal.resolve_interrupted(
        probes={"pr_create": lambda _record: answer}, park=parked.append
    )

    assert resolution.action == resolution.record.state == action
    assert len(parked) == (1 if action == "quarantined" else 0)
    journal.path.write_bytes(appended[0])
    assert journal.lookup(resolution.record.key) == resolution.record


def test_an_outcome_that_disagrees_with_a_merged_one_is_quarantined(tmp_path: Path) -> None:
    """Another worktree resolved the same attempt as unknown while it was still running here."""
    journal = _journal(tmp_path)
    key = journal.begin(SCOPE, "deploy", "staging", {}).key
    record = journal.lookup(key)
    merged = ej._build_entry(
        "failed",
        ej._identity_fields(SCOPE, "deploy", "staging", record.operation_digest),
        LATER,
        attempt=1,
        outcome="unknown",
        error={"code": "timeout"},
    )
    with journal.path.open("ab") as handle:
        handle.write(ej._encode_entry(merged))

    journal.fail(key, code="refused", outcome="not_performed")

    record = journal.lookup(key)
    assert (record.state, record.reason_code) == ("quarantined", "merge_anomaly")


def test_a_slow_park_hook_does_not_hold_the_effect_lock(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    journal.begin(SCOPE, "deploy", "staging", {})
    _die(journal)
    seen: list[str] = []

    def park(_escalation: ej.Escalation) -> None:
        seen.append(_journal(tmp_path).begin(SCOPE, "pr_update", "main", {}).action)

    journal.resolve_interrupted(park=park)
    assert seen == ["execute"]


# ------------------------------------------------------------ an interrupted effect always resolves


@pytest.mark.parametrize("kind", ["pr_update", "pr_create"])
def test_an_effect_that_cannot_be_rerun_for_lack_of_room_is_quarantined(
    tmp_path: Path, kind: str
) -> None:
    journal = _journal(tmp_path)
    _fill(journal, ej.MAX_JOURNAL_LINES - 4)
    key = journal.begin(SCOPE, kind, "main", {}).key
    _die(journal)
    parked: list[str] = []
    with pytest.raises(ej.EffectQuarantined) as caught:
        ej.run_effect(
            journal,
            SCOPE,
            kind,
            "main",
            {},
            execute=_must_not_run,
            probe=lambda _record: ej.ProbeResult.absent(),
            park=lambda escalation: parked.append(escalation.reason_code),
        )
    assert caught.value.escalation.reason_code == "journal_full"
    assert parked == ["journal_full"]
    journal.release_quarantine(
        key, verdict="happened", decided_by="jan",
        history_digest=_digest(journal, key),
    )
    assert journal.begin(SCOPE, kind, "main", {}).action == "skip"


def test_an_effect_is_rerun_when_the_next_attempt_just_fits(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    _fill(journal, ej.MAX_JOURNAL_LINES - 6)
    key = journal.begin(SCOPE, "pr_update", "main", {}).key
    _die(journal)
    assert journal._restart(key, expected_history=_digest(journal, key))
    _die(journal)  # exactly 4 lines left: one more attempt and its closing lines
    ej.run_effect(journal, SCOPE, "pr_update", "main", {}, execute=lambda: {"ok": True})
    assert [line.get("attempt") for line in _lines(journal)[-4:]] == [1, 2, 3, 3]


def test_room_taken_between_the_decision_and_the_restart_quarantines(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    _fill(journal, ej.MAX_JOURNAL_LINES - 6)
    journal.begin(SCOPE, "pr_update", "main", {})
    _die(journal)
    restart = journal._restart

    def request_first(key: str, **kwargs: Any) -> bool:
        _journal(tmp_path).request(SCOPE, "pr_update", "other", {})
        return restart(key, **kwargs)

    journal._restart = request_first  # type: ignore[method-assign]
    with pytest.raises(ej.EffectQuarantined) as caught:
        ej.run_effect(journal, SCOPE, "pr_update", "main", {}, execute=_must_not_run)
    assert caught.value.escalation.reason_code == "journal_full"


# ------------------------------------------------------------ merged outcomes that disagree


@pytest.mark.parametrize("order", [("unknown", "not_performed"), ("not_performed", "unknown")])
def test_merged_outcomes_that_disagree_never_allow_a_replay(
    tmp_path: Path, order: tuple[str, str]
) -> None:
    journal = _journal(tmp_path)
    key = journal.begin(SCOPE, "deploy", "staging", {}).key
    _die(journal)
    identity = {name: _lines(journal)[0][name] for name in ej._KEY_FIELDS}
    with journal.path.open("ab") as handle:
        for outcome in order:
            entry = ej._build_entry(
                "failed", identity, LATER, attempt=1, outcome=outcome, error={"code": "rejected"}
            )
            handle.write(ej._encode_entry(entry))
    with pytest.raises(ej.EffectQuarantined) as caught:
        ej.run_effect(journal, SCOPE, "deploy", "staging", {}, execute=_must_not_run)
    assert caught.value.escalation.reason_code == "merge_anomaly"
    assert _lines(journal)[-1]["key"] == key


# ------------------------------------------------------------ paths, payloads and repeated lines


def test_changing_directory_does_not_move_the_journal_or_its_locks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    monkeypatch.chdir(tmp_path / "a")
    journal = ej.EffectsJournal("effects.jsonl", lock_dir="locks")
    monkeypatch.chdir(tmp_path / "b")
    journal.begin(SCOPE, "deploy", "staging", {})
    assert (tmp_path / "a" / "effects.jsonl").is_file()
    assert (tmp_path / "a" / "locks").is_dir()
    assert list((tmp_path / "b").iterdir()) == []


def test_any_mapping_is_an_accepted_payload() -> None:
    plain = {"head": "x", "labels": [{"name": "bug"}], "meta": {"draft": True}}
    wrapped = MappingProxyType(
        {
            "head": "x",
            "labels": [MappingProxyType({"name": "bug"})],
            "meta": MappingProxyType({"draft": True}),
        }
    )
    assert ej.operation_digest(wrapped) == ej.operation_digest(plain)


def test_a_repeated_request_at_the_same_instant_is_kept(tmp_path: Path) -> None:
    journal = _journal(tmp_path, clock=lambda: LATER)
    for _ in range(3):
        key = journal.request(SCOPE, "deploy", "staging", {})
        record = journal.lookup(key)
        assert record is not None and record.state == "requested"
        journal.cancel(key, reason_code="aborted")
        record = journal.lookup(key)
        assert record is not None and record.state == "cancelled"
    lines = journal.path.read_bytes().splitlines()
    assert len(set(lines)) == len(lines) == 6


# ------------------------------------------------------------ the last free line belongs to the operator


@pytest.mark.parametrize("free", [0, 1])
def test_recording_an_anomaly_leaves_the_line_for_its_release(tmp_path: Path, free: int) -> None:
    journal, key = _merge_anomaly(tmp_path)
    _fill(journal, ej.MAX_JOURNAL_LINES - free - len(_lines(journal)))
    before = journal.path.read_bytes()
    parked: list[str] = []
    with pytest.raises(ej.EffectQuarantined) as caught:
        ej.run_effect(
            journal, SCOPE, "deploy", "staging", {}, execute=_must_not_run,
            park=lambda escalation: parked.append(escalation.reason_code),
        )
    [warning] = caught.value.warnings
    assert warning.startswith("quarantine_not_recorded: ")
    assert parked == ["merge_anomaly"], "a human is told even though no line fits"
    assert journal.path.read_bytes() == before
    if free:
        journal.release_quarantine(
            key, verdict="happened", decided_by="jan", history_digest=_digest(journal, key)
        )
        assert journal.begin(SCOPE, "deploy", "staging", {}).action == "skip"


def test_an_anomaly_is_recorded_when_its_release_still_fits(tmp_path: Path) -> None:
    journal, _ = _merge_anomaly(tmp_path)
    _fill(journal, ej.MAX_JOURNAL_LINES - 2 - len(_lines(journal)))
    [resolution] = journal.resolve_interrupted()
    assert resolution.warnings == ()
    assert _lines(journal)[-1]["event"] == "quarantined"


@pytest.mark.parametrize("free", [2, 3])
def test_recording_an_anomaly_leaves_the_lines_of_other_effects(tmp_path: Path, free: int) -> None:
    journal, key = _merge_anomaly(tmp_path)
    other = journal.begin(SCOPE, "deploy", "production", {}).key
    _die(journal)
    # The extra ``parked`` line keeps the filler even: an odd one leaves an open request.
    journal.resolve_interrupted(keys=[other], park=(lambda _: None) if free == 3 else None)
    _fill(journal, ej.MAX_JOURNAL_LINES - free - len(_lines(journal)))
    [resolution] = journal.resolve_interrupted(keys=[key])
    assert bool(resolution.warnings) == (free == 2), "recorded only if both releases still fit"
    for quarantined in (key, other):
        journal.release_quarantine(
            quarantined, verdict="happened", decided_by="jan",
            history_digest=_digest(journal, quarantined),
        )


# ------------------------------------------------------------ the caller sees why the effect failed


@pytest.mark.parametrize("error", [TimeoutError("slow"), ej.EffectNotPerformed("rejected")])
def test_the_original_exception_survives_an_outcome_that_cannot_be_recorded(
    tmp_path: Path, error: Exception
) -> None:
    running = _journal(tmp_path)

    def execute() -> dict[str, Any]:
        running.path.write_bytes(b"not json\n")
        raise error

    with pytest.raises(type(error)) as caught:
        ej.run_effect(running, SCOPE, "deploy", "staging", {}, execute=execute)
    assert caught.value is error
    [note] = error.__notes__
    assert note.startswith("effect_outcome_not_recorded: JournalCorrupt: ")
    assert not running._effect_is_running(), "the lock is given up"


# ------------------------------------------------------------ two outcomes for one attempt are reported


def _outcome(tmp_path: Path, name: str, execute: Any) -> tuple[bytes, bytes]:
    """The ``started`` line and the outcome line of one run on one branch."""
    journal = _elsewhere(tmp_path, name)
    try:
        ej.run_effect(journal, SCOPE, "pr_create", "main", {}, execute=execute)
    except TimeoutError:
        pass
    started, outcome = journal.path.read_bytes().splitlines(keepends=True)
    return started, outcome


def _time_out() -> dict[str, Any]:
    raise TimeoutError


@pytest.mark.parametrize("unknown_first", [True, False])
def test_disagreeing_outcomes_warn_in_either_order(tmp_path: Path, unknown_first: bool) -> None:
    started, unknown = _outcome(tmp_path, "theirs", _time_out)
    _, executed = _outcome(tmp_path, "ours", lambda: {"ok": True})
    outcomes = [unknown, executed] if unknown_first else [executed, unknown]
    journal = _journal(tmp_path)
    journal.path.write_bytes(b"".join([started, *outcomes]))
    [record] = journal._fold().records.values()
    assert record.state == "completed"
    [warning] = journal.warnings()
    assert warning.startswith("merge_anomaly: line 3: ")


def test_a_probe_that_settles_an_unknown_outcome_does_not_warn(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    with pytest.raises(TimeoutError):
        ej.run_effect(journal, SCOPE, "pr_create", "main", {}, execute=_time_out)
    probe = lambda _record: ej.ProbeResult.present({"ok": True})  # noqa: E731
    [resolution] = journal.resolve_interrupted(probes={"pr_create": probe})
    assert resolution.action == "completed"
    assert journal.warnings() == []
