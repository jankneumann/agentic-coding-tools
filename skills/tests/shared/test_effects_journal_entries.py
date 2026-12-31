"""Entry construction and the standard-library validator (design D10, D11).

Spec: effects-journal / Bounded Entries Without Transcripts; Journal Entry Schema.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from openspec_paths import repo_root_from

SHARED = Path(__file__).resolve().parents[2] / "shared"
sys.path.insert(0, str(SHARED))

import effects_journal as ej  # noqa: E402

ROOT = repo_root_from(__file__, 3)
SCHEMA = json.loads((ROOT / "openspec/schemas/effects-journal-entry.schema.json").read_text())
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "effects_journal"
AT = "2026-12-10T12:00:00Z"
SCOPE = ej.EffectScope("demo-change", "SUBMIT_PR", 7)


def _identity(target: str = "openspec/demo-change", kind: str = "pr_create") -> dict:
    digest = ej.operation_digest({"head": "openspec/demo-change"})
    return ej._identity_fields(SCOPE, kind, target, digest)


def _schema_valid(entry: dict) -> bool:
    return Draft202012Validator(SCHEMA).is_valid(entry)


# ------------------------------------------------------------ fixture corpus


@pytest.mark.parametrize(
    "fixture", sorted((FIXTURES / "valid").glob("*.json")), ids=lambda p: p.stem
)
def test_module_validator_accepts_valid_fixture(fixture: Path) -> None:
    ej._validate_entry(json.loads(fixture.read_text()))


@pytest.mark.parametrize(
    "fixture", sorted((FIXTURES / "invalid").glob("*.json")), ids=lambda p: p.stem
)
def test_module_validator_and_schema_both_reject_invalid_fixture(fixture: Path) -> None:
    entry = json.loads(fixture.read_text())
    assert not _schema_valid(entry)
    with pytest.raises(ej.EntryInvalid):
        ej._validate_entry(entry)


def test_valid_fixtures_carry_keys_that_match_their_identity() -> None:
    for fixture in sorted((FIXTURES / "valid").glob("*.json")):
        ej._check_key_matches_identity(json.loads(fixture.read_text()))


# ------------------------------------------------------------ builder


def test_builder_orders_identity_fields_first_and_validates_against_schema() -> None:
    entry = ej._build_entry("started", _identity(), AT, policy="verify_then_skip", attempt=1)
    assert list(entry)[:10] == [
        "schema_version",
        "key",
        "event",
        "change_id",
        "phase",
        "transition_sequence",
        "effect_kind",
        "target",
        "operation_digest",
        "at",
    ]
    assert _schema_valid(entry)


def test_result_stores_observable_identifiers_only() -> None:
    result = {"url": "https://github.com/example/repo/pull/12", "commit_sha": "a" * 40}
    entry = ej._build_entry("completed", _identity(), AT, attempt=1, result=result, resolution="executed")
    line = ej._encode_entry(entry)
    assert json.loads(line)["result"] == result
    assert _schema_valid(json.loads(line))


@pytest.mark.parametrize(
    "result",
    [
        {"note": "line one\nline two"},
        {"note": "trailing newline\n"},
        {"note": "carriage\rreturn"},
    ],
)
def test_multi_line_result_value_is_rejected(result: dict) -> None:
    with pytest.raises(ej.EntryInvalid):
        ej._build_entry("completed", _identity(), AT, attempt=1, result=result, resolution="executed")


def test_result_shape_limits() -> None:
    with pytest.raises(ej.EntryInvalid):
        ej._build_entry(
            "completed", _identity(), AT, attempt=1, result={f"k{i}": i for i in range(9)},
            resolution="executed",
        )
    with pytest.raises(ej.EntryInvalid):
        ej._build_entry(
            "completed", _identity(), AT, attempt=1, result={"note": "x" * 513}, resolution="executed"
        )
    with pytest.raises(ej.EntryInvalid):
        ej._build_entry(
            "completed", _identity(), AT, attempt=1, result={"ratio": 0.5}, resolution="executed"
        )
    entry = ej._build_entry(
        "completed", _identity(), AT, attempt=1,
        result={f"k{i}": None for i in range(8)}, resolution="executed",
    )
    assert len(entry["result"]) == 8


@pytest.mark.parametrize(
    "target",
    ["https://user:secret@host/", "git://token@github.com/org/repo"],
)
def test_credential_bearing_target_is_rejected(target: str) -> None:
    with pytest.raises(ej.EntryInvalid):
        ej._build_entry("started", _identity(target=target), AT, policy="replayable", attempt=1)


def test_credential_bearing_result_value_is_rejected() -> None:
    with pytest.raises(ej.EntryInvalid):
        ej._build_entry(
            "completed", _identity(), AT, attempt=1,
            result={"url": "https://user:secret@host/"}, resolution="executed",
        )


def test_a_null_character_is_rejected() -> None:
    """No command line can carry one, so the park hook could never report the effect."""
    with pytest.raises(ej.EntryInvalid):
        ej._build_entry("started", _identity(target="a\0b"), AT, policy="replayable", attempt=1)


def test_plain_urls_and_email_like_values_are_accepted() -> None:
    entry = ej._build_entry(
        "completed", _identity(target="https://github.com/org/repo"), AT, attempt=1,
        result={"author": "dev@example.com", "url": "https://host/path@v1"},
        resolution="executed",
    )
    assert _schema_valid(entry)


def test_error_carries_code_and_exit_code_only() -> None:
    entry = ej._build_entry(
        "failed", _identity(), AT, attempt=1, outcome="unknown",
        error={"code": "timeout_error", "exit_code": None},
    )
    assert entry["error"] == {"code": "timeout_error", "exit_code": None}
    with pytest.raises(ej.EntryInvalid):
        ej._build_entry(
            "failed", _identity(), AT, attempt=1, outcome="unknown",
            error={"code": "timeout_error", "message": "stderr with a token"},
        )


def test_oversized_entry_is_rejected() -> None:
    result = {f"k{i}": "x" * 512 for i in range(8)}
    entry = ej._build_entry("completed", _identity(), AT, attempt=1, result=result, resolution="executed")
    with pytest.raises(ej.EntryInvalid, match="4096"):
        ej._encode_entry(entry)


def test_encoded_line_ends_with_one_newline_and_is_ascii() -> None:
    entry = ej._build_entry(
        "started", _identity(target="ziel/äöü"), AT, policy="replayable", attempt=1
    )
    line = ej._encode_entry(entry)
    assert line.endswith(b"\n") and line.count(b"\n") == 1
    line.decode("ascii")
    assert len(line) <= ej.MAX_LINE_BYTES


def test_unknown_event_and_unexpected_fields_are_rejected() -> None:
    with pytest.raises(ej.EntryInvalid):
        ej._build_entry("retried", _identity(), AT)
    with pytest.raises(ej.EntryInvalid):
        ej._build_entry("started", _identity(), AT, policy="replayable")  # attempt missing
    with pytest.raises(ej.EntryInvalid):
        ej._build_entry(
            "started", _identity(), AT, policy="replayable", attempt=1, result={}
        )


def test_key_mismatch_is_detected() -> None:
    entry = ej._build_entry("started", _identity(), AT, policy="replayable", attempt=1)
    ej._check_key_matches_identity(entry)
    tampered = dict(entry, target="another-target")
    with pytest.raises(ej.EntryInvalid, match="key"):
        ej._check_key_matches_identity(tampered)
