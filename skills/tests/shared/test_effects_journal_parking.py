"""Every quarantine reaches the park hook, even when a hook or its process fails (design D9).

A successful hook is acknowledged by a durable ``parked`` line. Until that line
exists, each later handling of the effect calls the hook again.
Spec: effects-journal / Quarantine Escalation and Parking; Corruption and Merge Handling.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

SHARED = Path(__file__).resolve().parents[2] / "shared"
sys.path.insert(0, str(SHARED))

import effects_journal as ej  # noqa: E402

SCOPE = ej.EffectScope("demo-change", "SUBMIT_PR", 7)
NOW = "2026-12-10T12:00:00Z"


class Hook:
    """Fails the first ``failures`` times it is called."""

    def __init__(self, failures: int = 0) -> None:
        self.failures = failures
        self.reasons: list[str] = []

    def __call__(self, escalation: ej.Escalation) -> None:
        self.reasons.append(escalation.reason_code)
        if len(self.reasons) <= self.failures:
            raise RuntimeError("runner is not available")


def _journal(tmp_path: Path, **kwargs: Any) -> ej.EffectsJournal:
    return ej.EffectsJournal(tmp_path / "effects.jsonl", lock_dir=tmp_path / "locks", **kwargs)


def _events(journal: ej.EffectsJournal) -> list[str]:
    return [json.loads(line)["event"] for line in journal.path.read_text().splitlines()]


def _record(journal: ej.EffectsJournal, key: str) -> ej.EffectRecord:
    record = journal.lookup(key)
    assert record is not None
    return record


def _interrupted(journal: ej.EffectsJournal, target: str = "staging") -> str:
    """A never_replay effect whose executing process died."""
    key = journal.begin(SCOPE, "deploy", target, {}).key
    assert journal._held is not None
    os.close(journal._held[0])
    journal._held = None
    return key


def _quarantined(journal: ej.EffectsJournal, target: str = "staging") -> str:
    """Quarantined by a caller that had no hook."""
    key = _interrupted(journal, target)
    journal.resolve_interrupted(keys=[key])
    return key


def _release(journal: ej.EffectsJournal, key: str, digest: str | None = None) -> None:
    journal.release_quarantine(
        key, verdict="not_performed", decided_by="jan",
        history_digest=digest or _record(journal, key).history_digest,
    )


def _append(journal: ej.EffectsJournal, *lines: bytes) -> None:
    with journal.path.open("ab") as handle:
        handle.writelines(line + b"\n" for line in lines)


def _raw(journal: ej.EffectsJournal) -> list[bytes]:
    return journal.path.read_bytes().splitlines()


# ------------------------------------------------------------ retried until acknowledged


def test_a_failed_hook_is_retried_until_it_succeeds(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = _interrupted(journal)
    hook = Hook(failures=2)

    warnings = []
    for _ in range(4):
        with pytest.raises(ej.EffectQuarantined) as caught:
            ej.run_effect(
                journal, SCOPE, "deploy", "staging", {},
                execute=lambda: pytest.fail("must not run"), park=hook,
            )
        warnings.append(caught.value.warnings)

    failed = ("park_hook_failed: RuntimeError: runner is not available",)
    assert warnings == [failed, failed, (), ()]
    assert hook.reasons == ["never_replay_interrupted"] * 3
    assert _events(journal) == ["started", "quarantined", "parked"]
    assert _record(journal, key).state == "quarantined"


def test_resolve_interrupted_reports_a_retried_park(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = _quarantined(journal)
    assert journal.resolve_interrupted() == [], "nothing to do without a hook"

    [failed] = journal.resolve_interrupted(park=Hook(failures=1))
    [parked] = journal.resolve_interrupted(park=Hook())

    assert (failed.action, failed.record.key) == ("quarantined", key)
    assert failed.warnings == ("park_hook_failed: RuntimeError: runner is not available",)
    assert (parked.action, parked.record.key, parked.warnings) == ("quarantined", key, ())
    assert parked.escalation is not None
    assert parked.escalation.reason_code == "never_replay_interrupted"
    assert journal.resolve_interrupted(park=Hook()) == []


def test_the_filters_also_choose_which_quarantines_are_parked(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    first, second = _quarantined(journal, "staging"), _quarantined(journal, "production")
    [resolution] = journal.resolve_interrupted(keys=[second], park=Hook())
    assert resolution.record.key == second
    other = ej.EffectScope("demo-change", "SUBMIT_PR", 8)
    assert journal.resolve_interrupted(scope=other, park=Hook()) == []
    [resolution] = journal.resolve_interrupted(park=Hook())
    assert resolution.record.key == first


def test_a_quarantine_of_a_later_attempt_is_parked_again(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    hook = Hook()
    key = _interrupted(journal)
    journal.resolve_interrupted(park=hook)
    _release(journal, key)
    _interrupted(journal)
    journal.resolve_interrupted(park=hook)
    assert len(hook.reasons) == 2
    assert _events(journal) == [
        "started", "quarantined", "parked", "failed", "started", "quarantined", "parked",
    ]
    assert journal.warnings() == []


def test_an_effect_released_while_its_hook_runs_is_not_acknowledged(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    key = _quarantined(journal)
    journal.resolve_interrupted(park=lambda _escalation: _release(_journal(tmp_path), key))
    assert _events(journal) == ["started", "quarantined", "failed"]


def test_an_effect_released_before_its_turn_is_not_parked(tmp_path: Path) -> None:
    """A slow hook for one effect gives an operator time to release the next one."""
    journal = _journal(tmp_path)
    first, second = _quarantined(journal, "staging"), _quarantined(journal, "production")
    parked: list[str] = []

    def park(escalation: ej.Escalation) -> None:
        parked.append(escalation.key)
        _release(_journal(tmp_path), second)

    resolutions = journal.resolve_interrupted(park=park)
    assert parked == [first]
    assert [resolution.record.key for resolution in resolutions] == [first]


# ------------------------------------------------------------ the acknowledgement line


def test_parked_names_the_quarantine_it_acknowledges(tmp_path: Path) -> None:
    seen: list[str] = []
    journal = _journal(tmp_path, on_append=lambda entry: seen.append(entry["event"]))
    key = _quarantined(journal)
    before = _record(journal, key)

    journal.resolve_interrupted(park=Hook())

    line = json.loads(_raw(journal)[-1])
    assert (line["event"], line["history_digest"]) == ("parked", before.history_digest)
    assert not {"attempt", "policy", "reason_code"} & set(line)
    assert seen == ["started", "quarantined", "parked"]
    assert _record(journal, key) == before, "parking changes nothing an operator decides on"
    _release(journal, key, before.history_digest)
    assert _record(journal, key).state == "failed"


def test_an_acknowledgement_of_another_history_does_not_count(tmp_path: Path) -> None:
    """A merge puts the other branch's line between the quarantine and its ``parked``."""
    journal = _journal(tmp_path)
    key = _interrupted(journal)
    journal.resolve_interrupted(park=Hook())
    started, quarantined, parked = _raw(journal)
    theirs = json.dumps({**json.loads(started), "at": "2026-12-10T13:00:00Z"}).encode()
    journal.path.write_bytes(b"")
    _append(journal, started, quarantined, theirs, parked)

    hook = Hook()
    journal.resolve_interrupted(keys=[key], park=hook)
    journal.resolve_interrupted(keys=[key], park=hook)
    assert len(hook.reasons) == 1


@pytest.mark.parametrize("verdict", ["happened", "not_performed"])
def test_a_late_acknowledgement_after_a_release_is_ignored(tmp_path: Path, verdict: Any) -> None:
    journal = _journal(tmp_path)
    key = _interrupted(journal)
    journal.resolve_interrupted(park=Hook())
    late = _raw(journal)[-1]
    journal.path.write_bytes(b"\n".join(_raw(journal)[:-1]) + b"\n")
    journal.release_quarantine(
        key, verdict=verdict, decided_by="jan",
        history_digest=_record(journal, key).history_digest,
    )
    released = _record(journal, key)
    _append(journal, late)
    assert _record(journal, key) == released
    assert journal.warnings() == []


def test_an_acknowledgement_without_its_effect_quarantines(tmp_path: Path) -> None:
    """The lines before it are lost, so nothing says whether the effect ran."""
    journal = _journal(tmp_path)
    key = _interrupted(journal)
    journal.resolve_interrupted(park=Hook())
    parked = _raw(journal)[-1]
    journal.path.write_bytes(parked + b"\n")
    record = _record(journal, key)
    assert (record.state, record.reason_code) == ("quarantined", "merge_anomaly")
    assert journal.begin(SCOPE, "deploy", "staging", {}).action == "blocked"


def test_an_acknowledgement_never_takes_the_room_of_a_closing_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _journal(tmp_path)
    key = _quarantined(journal)
    monkeypatch.setattr(ej, "MAX_JOURNAL_LINES", 3)  # room for the release only

    hook = Hook()
    for _ in range(2):
        [resolution] = journal.resolve_interrupted(park=hook)
        [warning] = resolution.warnings
        assert warning.startswith("park_not_recorded: ")
    assert len(hook.reasons) == 2, "not acknowledged, so called again"

    _release(journal, key)
    assert _events(journal) == ["started", "quarantined", "failed"]


def test_a_line_merged_in_after_the_acknowledgement_parks_again(tmp_path: Path) -> None:
    """The human was told about another history than the one that is there now."""
    ours, theirs = _journal(tmp_path / "ours"), _journal(tmp_path / "theirs")
    for journal in (ours, theirs):
        journal.path.parent.mkdir()
    key = _quarantined(ours)
    hook = Hook()
    ours.resolve_interrupted(park=hook)
    _interrupted(theirs)
    ours.path.write_bytes(ours.path.read_bytes() + theirs.path.read_bytes())

    ours.resolve_interrupted(park=hook)
    ours.resolve_interrupted(park=hook)
    assert hook.reasons == ["never_replay_interrupted", "merge_anomaly"]
    assert _record(ours, key).state == "quarantined"


def test_an_effect_released_right_before_the_hook_is_not_parked(tmp_path: Path) -> None:
    """Escalating the run then would undo what the operator just decided."""
    journal = _journal(tmp_path)
    key = _quarantined(journal)
    park = journal._park

    def release_first(resolution: ej.Resolution, hook: ej.ParkHook) -> ej.Resolution:
        _release(journal, key)
        return park(resolution, hook)

    journal._park = release_first  # type: ignore[method-assign]
    hook = Hook()
    journal.resolve_interrupted(park=hook)
    assert hook.reasons == []


@pytest.mark.parametrize("verdict", ["happened", "not_performed"])
def test_a_release_after_begin_saw_the_quarantine_counts(tmp_path: Path, verdict: Any) -> None:
    journal = _journal(tmp_path)
    key = _quarantined(journal)
    resolve = journal.resolve_interrupted

    def release_first(**kwargs: Any) -> list[ej.Resolution]:
        if _record(journal, key).state == "quarantined":
            journal.release_quarantine(
                key, verdict=verdict, decided_by="jan",
                result={"id": "operator"} if verdict == "happened" else None,
                history_digest=_record(journal, key).history_digest,
            )
        return resolve(**kwargs)

    journal.resolve_interrupted = release_first  # type: ignore[method-assign]
    hook = Hook()
    result = ej.run_effect(
        journal, SCOPE, "deploy", "staging", {}, execute=lambda: {"id": "again"}, park=hook
    )
    assert result == {"id": "operator" if verdict == "happened" else "again"}
    assert hook.reasons == []


def test_the_hook_waits_until_a_visible_quarantine_is_durable(tmp_path: Path) -> None:
    """The writer holds the append lock until its line is synced."""
    journal = _journal(tmp_path)
    _quarantined(journal)
    hook = Hook()
    resolving = threading.Thread(target=journal.resolve_interrupted, kwargs={"park": hook})
    with _journal(tmp_path)._append_lock():
        resolving.start()
        resolving.join(timeout=0.3)
        assert hook.reasons == []
    resolving.join(timeout=10)
    assert hook.reasons == ["never_replay_interrupted"]


def test_an_anomaly_that_another_call_records_first_is_still_parked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ours, theirs = _journal(tmp_path / "ours"), _journal(tmp_path / "theirs")
    for journal in (ours, theirs):
        _interrupted(journal)
    ours.path.write_bytes(ours.path.read_bytes() + theirs.path.read_bytes())
    record_anomaly = ours._record_anomaly

    def after_another_call(key: str) -> ej.Resolution | None:
        assert _journal(tmp_path / "ours").resolve_interrupted()
        return record_anomaly(key)

    monkeypatch.setattr(ours, "_record_anomaly", after_another_call)
    hook = Hook()
    ours.resolve_interrupted(park=hook)
    assert hook.reasons == ["merge_anomaly"]
