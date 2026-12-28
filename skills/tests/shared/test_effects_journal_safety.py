"""Safety rules that keep a stale line, a full file or a second caller from causing a replay.

Design D1, D4, D8, D9, D10. Spec: effects-journal / Effect Lifecycle; Quarantine
Escalation and Parking; Bounded Entries Without Transcripts; Corruption and Merge Handling.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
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
    journal.release_quarantine(key, verdict="happened", decided_by="jan")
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
    journal.release_quarantine(key, verdict="not_performed", decided_by="jan")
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
    assert [line["event"] for line in _lines(journal)] == ["started", "started", "quarantined"]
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
    journal.release_quarantine(key, verdict="not_performed", decided_by="jan")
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
    journal.release_quarantine(key, verdict="not_performed", decided_by="jan")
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
