"""Operator release of a quarantined effect (design D9).

Spec: effects-journal / Quarantine Escalation and Parking.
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


@pytest.fixture
def journal(tmp_path: Path) -> ej.EffectsJournal:
    return ej.EffectsJournal(tmp_path / "effects.jsonl", lock_dir=tmp_path / "locks")


def _quarantine(journal: ej.EffectsJournal, target: str = "staging") -> str:
    key = journal.begin(SCOPE, "deploy", target, {}).key
    os.close(journal._held[0])
    journal._held = None
    [resolution] = journal.resolve_interrupted(keys=[key])
    assert resolution.action == "quarantined"
    return key


def _digest(journal: ej.EffectsJournal, key: str) -> str:
    """What an operator reads from ``status`` before deciding."""
    record = journal.lookup(key)
    assert record is not None
    return record.history_digest


def _last(journal: ej.EffectsJournal) -> dict:
    return json.loads(journal.path.read_text().splitlines()[-1])


def test_operator_releases_a_quarantine_as_happened(journal: ej.EffectsJournal) -> None:
    key = _quarantine(journal)

    journal.release_quarantine(
        key, verdict="happened", decided_by="jan", result={"deployment_id": "d-42"},
        history_digest=_digest(journal, key),
    )

    last = _last(journal)
    assert last["event"] == "completed"
    assert last["resolution"] == "operator"
    assert last["decided_by"] == "jan"
    assert last["result"] == {"deployment_id": "d-42"}
    decision = journal.begin(SCOPE, "deploy", "staging", {})
    assert decision.action == "skip" and decision.result == {"deployment_id": "d-42"}
    assert journal.blocking_escalations() == []


def test_happened_without_a_result_records_an_empty_result(journal: ej.EffectsJournal) -> None:
    key = _quarantine(journal)
    journal.release_quarantine(
        key, verdict="happened", decided_by="jan",
        history_digest=_digest(journal, key),
    )
    assert _last(journal)["result"] == {}


def test_operator_releases_a_quarantine_as_not_performed(journal: ej.EffectsJournal) -> None:
    key = _quarantine(journal)

    journal.release_quarantine(
        key, verdict="not_performed", decided_by="jan",
        history_digest=_digest(journal, key),
    )

    last = _last(journal)
    assert last["event"] == "failed"
    assert last["outcome"] == "not_performed"
    assert last["resolution"] == "operator"
    assert last["decided_by"] == "jan"
    assert set(last["error"]) == {"code"}
    decision = journal.begin(SCOPE, "deploy", "staging", {})
    assert decision.action == "execute" and decision.attempt == 2


@pytest.mark.parametrize("decided_by", ["", "   ", "jan\nroot", "x" * 129])
def test_release_without_a_valid_decider_is_refused(
    journal: ej.EffectsJournal, decided_by: str
) -> None:
    key = _quarantine(journal)
    before = journal.path.read_bytes()
    with pytest.raises(ej.EntryInvalid):
        journal.release_quarantine(
            key, verdict="happened", decided_by=decided_by,
            history_digest=_digest(journal, key),
        )
    assert journal.path.read_bytes() == before


def test_release_with_an_unknown_verdict_is_refused(journal: ej.EffectsJournal) -> None:
    key = _quarantine(journal)
    before = journal.path.read_bytes()
    with pytest.raises(ej.EntryInvalid):
        journal.release_quarantine(
            key, verdict="maybe", decided_by="jan",  # type: ignore[arg-type]
            history_digest=_digest(journal, key),
        )
    assert journal.path.read_bytes() == before


def test_result_is_only_for_a_happened_verdict(journal: ej.EffectsJournal) -> None:
    key = _quarantine(journal)
    with pytest.raises(ej.EntryInvalid):
        journal.release_quarantine(
            key, verdict="not_performed", decided_by="jan", result={"x": 1},
            history_digest=_digest(journal, key),
        )


def test_release_of_an_effect_that_is_not_quarantined_is_refused(
    journal: ej.EffectsJournal,
) -> None:
    key = journal.begin(SCOPE, "deploy", "staging", {}).key
    os.close(journal._held[0])  # interrupted, but not resolved yet
    journal._held = None
    before = journal.path.read_bytes()
    with pytest.raises(ej.IllegalTransition):
        journal.release_quarantine(
            key, verdict="happened", decided_by="jan",
            history_digest=_digest(journal, key),
        )
    with pytest.raises(ej.IllegalTransition):
        journal.release_quarantine(
            "ek1_" + "0" * 64, verdict="happened", decided_by="jan",
            history_digest="sha256:" + "0" * 64,
        )
    assert journal.path.read_bytes() == before


def test_released_effect_cannot_be_released_twice(journal: ej.EffectsJournal) -> None:
    key = _quarantine(journal)
    journal.release_quarantine(
        key, verdict="happened", decided_by="jan",
        history_digest=_digest(journal, key),
    )
    with pytest.raises(ej.IllegalTransition):
        journal.release_quarantine(
            key, verdict="happened", decided_by="jan",
            history_digest=_digest(journal, key),
        )


def test_merge_anomaly_quarantine_can_be_released(journal: ej.EffectsJournal) -> None:
    key = journal.begin(SCOPE, "pr_create", "t", {}).key
    os.close(journal._held[0])
    journal._held = None
    line = journal.path.read_text().splitlines()[0]
    other_branch = json.loads(line)
    other_branch["at"] = "2026-01-01T00:00:00Z"
    journal.path.write_text(line + "\n" + json.dumps(other_branch, separators=(",", ":")) + "\n")
    assert journal.lookup(key).reason_code == "merge_anomaly"

    journal.release_quarantine(
        key, verdict="happened", decided_by="jan", result={"number": 5},
        history_digest=_digest(journal, key),
    )

    assert journal.lookup(key).state == "completed"
    assert journal.blocking_escalations() == []


# ------------------------------------------------------------ releases and merges


def _merged_from(tmp_path: Path, *branches: ej.EffectsJournal) -> ej.EffectsJournal:
    """The branches' lines one after another, as ``merge=union`` leaves them."""
    merged = ej.EffectsJournal(tmp_path / "merged.jsonl", lock_dir=tmp_path / "locks")
    merged.path.write_bytes(b"".join(branch.path.read_bytes() for branch in branches))
    return merged


def _branch(tmp_path: Path, name: str, day: int) -> ej.EffectsJournal:
    return ej.EffectsJournal(
        tmp_path / f"{name}.jsonl",
        lock_dir=tmp_path / "locks" / name,
        clock=lambda: f"2026-12-{day:02d}T12:00:00Z",
    )


def _interrupted(journal: ej.EffectsJournal) -> str:
    key = journal.begin(SCOPE, "deploy", "staging", {}).key
    os.close(journal._held[0])
    journal._held = None
    return key


@pytest.mark.parametrize("verdict", ["happened", "not_performed"])
def test_a_verdict_does_not_cover_an_attempt_merged_in_before_it(
    tmp_path: Path, verdict: str
) -> None:
    ours, theirs = _branch(tmp_path, "ours", 1), _branch(tmp_path, "theirs", 2)
    _interrupted(theirs)
    key = _quarantine(ours)
    ours.release_quarantine(
        key, verdict=verdict, decided_by="jan",  # type: ignore[arg-type]
        history_digest=_digest(ours, key),
    )

    merged = _merged_from(tmp_path, theirs, ours)

    record = merged.lookup(key)
    assert (record.state, record.reason_code) == ("quarantined", "merge_anomaly")
    assert merged.begin(SCOPE, "deploy", "staging", {}).action == "blocked"


def test_a_verdict_on_a_merge_anomaly_does_not_cover_a_later_one(tmp_path: Path) -> None:
    """The recorded quarantine has the same reason code, but not the same history."""
    first, second, third = (
        _branch(tmp_path, name, day) for day, name in enumerate(("a", "b", "c"), start=1)
    )
    for branch in (first, second, third):
        key = _interrupted(branch)
    first.path.write_bytes(first.path.read_bytes() + second.path.read_bytes())
    [recorded] = first.resolve_interrupted()
    assert recorded.escalation.reason_code == "merge_anomaly"
    first.release_quarantine(
        key, verdict="not_performed", decided_by="jan",
        history_digest=_digest(first, key),
    )
    assert first.lookup(key).state == "failed"

    merged = _merged_from(tmp_path, third, first)

    assert merged.lookup(key).state == "quarantined"


def test_a_voided_verdict_parks_again_and_can_be_decided_again(tmp_path: Path) -> None:
    ours, theirs = _branch(tmp_path, "ours", 1), _branch(tmp_path, "theirs", 2)
    _interrupted(theirs)
    key = _quarantine(ours)
    ours.release_quarantine(
        key, verdict="not_performed", decided_by="jan",
        history_digest=_digest(ours, key),
    )
    merged = _merged_from(tmp_path, theirs, ours)

    parked: list[str] = []
    for _ in range(2):
        with pytest.raises(ej.EffectQuarantined):
            ej.run_effect(
                merged, SCOPE, "deploy", "staging", {},
                execute=lambda: pytest.fail("must not run"),
                park=lambda escalation: parked.append(escalation.reason_code),
            )
    assert parked == ["merge_anomaly"]

    merged.release_quarantine(
        key, verdict="not_performed", decided_by="jan",
        history_digest=_digest(merged, key),
    )
    assert merged.begin(SCOPE, "deploy", "staging", {}).action == "execute"


def test_a_verdict_voided_after_its_recorded_quarantine_parks_again(tmp_path: Path) -> None:
    """The other branch's line lands between the quarantine and its release."""
    ours, theirs = _branch(tmp_path, "ours", 1), _branch(tmp_path, "theirs", 2)
    _interrupted(theirs)
    key = _quarantine(ours)
    ours.release_quarantine(
        key, verdict="not_performed", decided_by="jan",
        history_digest=_digest(ours, key),
    )
    lines = ours.path.read_bytes().splitlines(keepends=True)
    lines.insert(2, theirs.path.read_bytes())
    ours.path.write_bytes(b"".join(lines))

    [resolution] = ours.resolve_interrupted(keys=[key])

    assert resolution.escalation.reason_code == "merge_anomaly"
    assert ours.lookup(key).state == "quarantined"


def test_a_verdict_survives_a_merge_that_did_not_touch_its_effect(tmp_path: Path) -> None:
    ours, theirs = _branch(tmp_path, "ours", 1), _branch(tmp_path, "theirs", 2)
    theirs.begin(SCOPE, "deploy", "production", {})
    key = _quarantine(ours)
    ours.release_quarantine(
        key, verdict="not_performed", decided_by="jan",
        history_digest=_digest(ours, key),
    )

    merged = _merged_from(tmp_path, theirs, ours)

    assert merged.lookup(key).state == "failed"
    assert merged.warnings() == []


@pytest.mark.parametrize("verdict", ["happened", "not_performed"])
def test_a_verdict_does_not_cover_a_line_that_arrived_after_the_operator_looked(
    tmp_path: Path, verdict: str
) -> None:
    ours, theirs = _branch(tmp_path, "ours", 1), _branch(tmp_path, "theirs", 2)
    _interrupted(theirs)
    key = _quarantine(ours)
    reviewed = _digest(ours, key)
    ours.path.write_bytes(ours.path.read_bytes() + theirs.path.read_bytes())
    before = ours.path.read_bytes()

    with pytest.raises(ej.IllegalTransition, match="history"):
        ours.release_quarantine(
            key, verdict=verdict, decided_by="jan", history_digest=reviewed,  # type: ignore[arg-type]
        )

    assert ours.path.read_bytes() == before
    assert ours.begin(SCOPE, "deploy", "staging", {}).action == "blocked"
    ours.release_quarantine(
        key, verdict="not_performed", decided_by="jan", history_digest=_digest(ours, key)
    )
    assert ours.lookup(key).state == "failed"


@pytest.mark.parametrize("digest", ["", "sha256:", "sha256:" + "g" * 64, None])
def test_release_without_a_valid_history_digest_is_refused(
    journal: ej.EffectsJournal, digest: object
) -> None:
    key = _quarantine(journal)
    before = journal.path.read_bytes()
    with pytest.raises(ej.EntryInvalid):
        journal.release_quarantine(
            key, verdict="happened", decided_by="jan", history_digest=digest,  # type: ignore[arg-type]
        )
    assert journal.path.read_bytes() == before


def test_an_attempt_number_seen_in_an_anomaly_is_not_used_again(tmp_path: Path) -> None:
    """A late outcome of the merged-in attempt would otherwise close the new one."""
    ours, theirs = _branch(tmp_path, "ours", 1), _branch(tmp_path, "theirs", 2)
    for branch in (ours, theirs):
        branch.request(SCOPE, "deploy", "staging", {})
    key = theirs.begin(SCOPE, "deploy", "staging", {}).key
    merged = _merged_from(tmp_path, ours, theirs)
    theirs.fail(key, code="refused", outcome="not_performed")
    late = theirs.path.read_bytes().splitlines(keepends=True)[-1]

    merged.release_quarantine(
        key, verdict="not_performed", decided_by="jan", history_digest=_digest(merged, key)
    )
    assert merged.begin(SCOPE, "deploy", "staging", {}).attempt == 2
    merged.path.write_bytes(merged.path.read_bytes() + late)
    record = merged.lookup(key)
    assert record is not None
    assert (record.state, record.reason_code) == ("quarantined", "merge_anomaly")


def _quarantined_while_running(tmp_path: Path) -> tuple[ej.EffectsJournal, str]:
    """A merge puts another start beside the attempt a live process executes."""
    ours, theirs = _branch(tmp_path, "ours", 1), _branch(tmp_path, "theirs", 2)
    key = ours.begin(SCOPE, "deploy", "staging", {}).key
    theirs.begin(SCOPE, "deploy", "staging", {})
    ours.path.write_bytes(ours.path.read_bytes() + theirs.path.read_bytes())
    return ours, key


def test_a_release_is_refused_while_an_effect_runs(tmp_path: Path) -> None:
    """The deployment can still succeed, and would then be repeated."""
    running, key = _quarantined_while_running(tmp_path)
    before = running.path.read_bytes()
    operator = _branch(tmp_path, "ours", 3)
    for journal in (operator, running):
        with pytest.raises(ej.EffectInFlight):
            journal.release_quarantine(
                key, verdict="not_performed", decided_by="jan",
                history_digest=_digest(journal, key),
            )
    assert running.path.read_bytes() == before

    os.close(running._held[0])
    running._held = None
    operator.release_quarantine(
        key, verdict="not_performed", decided_by="jan", history_digest=_digest(operator, key)
    )
    assert operator.lookup(key).state == "failed"
    assert operator._effect_lock_is_free()
