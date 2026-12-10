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


def _last(journal: ej.EffectsJournal) -> dict:
    return json.loads(journal.path.read_text().splitlines()[-1])


def test_operator_releases_a_quarantine_as_happened(journal: ej.EffectsJournal) -> None:
    key = _quarantine(journal)

    journal.release_quarantine(
        key, verdict="happened", decided_by="jan", result={"deployment_id": "d-42"}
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
    journal.release_quarantine(key, verdict="happened", decided_by="jan")
    assert _last(journal)["result"] == {}


def test_operator_releases_a_quarantine_as_not_performed(journal: ej.EffectsJournal) -> None:
    key = _quarantine(journal)

    journal.release_quarantine(key, verdict="not_performed", decided_by="jan")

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
        journal.release_quarantine(key, verdict="happened", decided_by=decided_by)
    assert journal.path.read_bytes() == before


def test_release_with_an_unknown_verdict_is_refused(journal: ej.EffectsJournal) -> None:
    key = _quarantine(journal)
    before = journal.path.read_bytes()
    with pytest.raises(ej.EntryInvalid):
        journal.release_quarantine(key, verdict="maybe", decided_by="jan")  # type: ignore[arg-type]
    assert journal.path.read_bytes() == before


def test_result_is_only_for_a_happened_verdict(journal: ej.EffectsJournal) -> None:
    key = _quarantine(journal)
    with pytest.raises(ej.EntryInvalid):
        journal.release_quarantine(
            key, verdict="not_performed", decided_by="jan", result={"x": 1}
        )


def test_release_of_an_effect_that_is_not_quarantined_is_refused(
    journal: ej.EffectsJournal,
) -> None:
    key = journal.begin(SCOPE, "deploy", "staging", {}).key
    before = journal.path.read_bytes()
    with pytest.raises(ej.IllegalTransition):
        journal.release_quarantine(key, verdict="happened", decided_by="jan")
    with pytest.raises(ej.IllegalTransition):
        journal.release_quarantine("ek1_" + "0" * 64, verdict="happened", decided_by="jan")
    assert journal.path.read_bytes() == before


def test_released_effect_cannot_be_released_twice(journal: ej.EffectsJournal) -> None:
    key = _quarantine(journal)
    journal.release_quarantine(key, verdict="happened", decided_by="jan")
    with pytest.raises(ej.IllegalTransition):
        journal.release_quarantine(key, verdict="happened", decided_by="jan")


def test_merge_anomaly_quarantine_can_be_released(journal: ej.EffectsJournal) -> None:
    key = journal.begin(SCOPE, "pr_create", "t", {}).key
    os.close(journal._held[0])
    journal._held = None
    line = journal.path.read_text().splitlines()[0]
    other_branch = json.loads(line)
    other_branch["at"] = "2026-01-01T00:00:00Z"
    journal.path.write_text(line + "\n" + json.dumps(other_branch, separators=(",", ":")) + "\n")
    assert journal.lookup(key).reason_code == "merge_anomaly"

    journal.release_quarantine(key, verdict="happened", decided_by="jan", result={"number": 5})

    assert journal.lookup(key).state == "completed"
    assert journal.blocking_escalations() == []
