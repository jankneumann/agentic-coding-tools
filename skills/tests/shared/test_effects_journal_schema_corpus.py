"""Shared fixture corpus for the effects-journal entry schema (design D11).

``fixtures/effects_journal/valid`` holds one well-formed line per event type
(plus the operator-resolution variants); ``invalid`` holds structurally broken
lines. This file checks the corpus against the canonical JSON Schema only.
``test_effects_journal_entries.py`` runs the same corpus through the module's
standard-library validator, so the two validators are held to one corpus.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from openspec_paths import repo_root_from

ROOT = repo_root_from(__file__, 3)
SCHEMA = ROOT / "openspec" / "schemas" / "effects-journal-entry.schema.json"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "effects_journal"
EVENTS = ("requested", "started", "completed", "failed", "cancelled", "quarantined", "parked")


def _corpus(kind: str) -> list[Path]:
    return sorted((FIXTURES / kind).glob("*.json"))


def _validator() -> Draft202012Validator:
    return Draft202012Validator(json.loads(SCHEMA.read_text()))


def test_corpus_is_populated() -> None:
    valid = [json.loads(p.read_text()) for p in _corpus("valid")]
    assert {entry["event"] for entry in valid} == set(EVENTS)
    assert {"operator"} <= {entry.get("resolution") for entry in valid}
    assert len(_corpus("invalid")) >= 10


@pytest.mark.parametrize("fixture", _corpus("valid"), ids=lambda p: p.stem)
def test_schema_accepts_valid_fixture(fixture: Path) -> None:
    errors = list(_validator().iter_errors(json.loads(fixture.read_text())))
    assert not errors, [e.message for e in errors]


@pytest.mark.parametrize("fixture", _corpus("invalid"), ids=lambda p: p.stem)
def test_schema_rejects_invalid_fixture(fixture: Path) -> None:
    assert not _validator().is_valid(json.loads(fixture.read_text()))
