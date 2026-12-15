"""Effect lifecycle and the effect lock (design D1, D4).

Spec: effects-journal / Effect Lifecycle; Effects Journal Artifact.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from openspec_paths import repo_root_from

SHARED = Path(__file__).resolve().parents[2] / "shared"
sys.path.insert(0, str(SHARED))

import effects_journal as ej  # noqa: E402

ROOT = repo_root_from(__file__, 3)
SCHEMA = json.loads((ROOT / "openspec/schemas/effects-journal-entry.schema.json").read_text())
SCOPE = ej.EffectScope("demo-change", "SUBMIT_PR", 7)
PAYLOAD = {"head": "openspec/demo-change", "base": "main"}


def _clock() -> str:
    return "2026-12-10T12:00:00Z"


@pytest.fixture
def journal(tmp_path: Path) -> ej.EffectsJournal:
    return ej.EffectsJournal(tmp_path / "effects.jsonl", lock_dir=tmp_path / "locks", clock=_clock)


def _lines(journal: ej.EffectsJournal) -> list[dict]:
    if not journal.path.exists():
        return []
    return [json.loads(line) for line in journal.path.read_text().splitlines()]


# ------------------------------------------------------------ begin


def test_first_begin_creates_the_journal_with_one_started_line(
    journal: ej.EffectsJournal,
) -> None:
    decision = journal.begin(SCOPE, "pr_create", "openspec/demo-change", PAYLOAD)
    lines = _lines(journal)
    assert decision.action == "execute"
    assert decision.attempt == 1
    assert decision.key == lines[0]["key"]
    assert [line["event"] for line in lines] == ["started"]
    assert lines[0]["policy"] == "verify_then_skip"
    assert lines[0]["attempt"] == 1


def test_started_is_durable_before_execution(journal: ej.EffectsJournal) -> None:
    decision = journal.begin(SCOPE, "pr_create", "t", PAYLOAD)
    assert decision.action == "execute"
    on_disk = ej.EffectsJournal(journal.path, lock_dir=journal._lock_dir).lookup(decision.key)
    assert on_disk is not None and on_disk.state == "started"


def test_begin_on_a_completed_effect_skips(journal: ej.EffectsJournal) -> None:
    key = journal.begin(SCOPE, "pr_create", "t", PAYLOAD).key
    journal.complete(key, {"url": "https://example/pull/1"})
    before = journal.path.read_bytes()

    decision = journal.begin(SCOPE, "pr_create", "t", PAYLOAD)

    assert decision.action == "skip"
    assert decision.result == {"url": "https://example/pull/1"}
    assert journal.path.read_bytes() == before


def test_retry_of_the_same_effect_reuses_its_key(journal: ej.EffectsJournal) -> None:
    first = journal.begin(SCOPE, "pr_create", "t", dict(PAYLOAD))
    journal.fail(first.key, code="rejected", outcome="not_performed")
    second = journal.begin(SCOPE, "pr_create", "t", dict(PAYLOAD))
    assert first.key == second.key


def test_begin_on_an_unresolved_effect_requires_resolution(
    journal: ej.EffectsJournal, tmp_path: Path
) -> None:
    key = journal.begin(SCOPE, "pr_create", "t", PAYLOAD).key
    _release_all_locks(journal)  # as if the executing process had died
    fresh = ej.EffectsJournal(tmp_path / "effects.jsonl", lock_dir=tmp_path / "locks")
    before = fresh.path.read_bytes()

    decision = fresh.begin(SCOPE, "pr_create", "t", PAYLOAD)

    assert decision.action == "resolve_first"
    assert decision.key == key
    assert fresh.path.read_bytes() == before


def test_begin_on_an_indeterminate_effect_requires_resolution(
    journal: ej.EffectsJournal,
) -> None:
    key = journal.begin(SCOPE, "pr_create", "t", PAYLOAD).key
    journal.fail(key, code="timeout_error", outcome="unknown")
    assert journal.lookup(key).state == "indeterminate"
    assert journal.begin(SCOPE, "pr_create", "t", PAYLOAD).action == "resolve_first"


def test_definitive_failure_allows_a_retry(journal: ej.EffectsJournal) -> None:
    key = journal.begin(SCOPE, "pr_create", "t", PAYLOAD).key
    journal.fail(key, code="auth_rejected", outcome="not_performed", exit_code=128)
    assert journal.lookup(key).state == "failed"

    decision = journal.begin(SCOPE, "pr_create", "t", PAYLOAD)

    assert decision.action == "execute"
    assert decision.attempt == 2
    assert _lines(journal)[-1]["attempt"] == 2
    assert _lines(journal)[1]["error"] == {"code": "auth_rejected", "exit_code": 128}


def test_unknown_failure_stays_unresolved(journal: ej.EffectsJournal) -> None:
    key = journal.begin(SCOPE, "pr_create", "t", PAYLOAD).key
    journal.fail(key, code="timeout_error", outcome="unknown")
    assert journal.lookup(key).state == "indeterminate"
    assert [r.key for r in journal.unresolved()] == [key]


def test_unknown_kind_fails_closed_at_begin(journal: ej.EffectsJournal) -> None:
    with pytest.raises(ej.UnknownEffectKind):
        journal.begin(SCOPE, "send_fax", "t", PAYLOAD)
    assert not journal.path.exists()


def test_registering_an_additional_kind_records_its_policy(tmp_path: Path) -> None:
    registry = ej.DEFAULT_REGISTRY.with_kinds({"send_fax": ej.ReplayPolicy.REPLAYABLE})
    journal = ej.EffectsJournal(
        tmp_path / "effects.jsonl", registry=registry, lock_dir=tmp_path / "locks"
    )
    journal.begin(SCOPE, "send_fax", "+1-555-0100", {"pages": 2})
    assert _lines(journal)[0]["policy"] == "replayable"


def test_floating_point_payload_appends_nothing(journal: ej.EffectsJournal) -> None:
    with pytest.raises(ej.EntryInvalid):
        journal.begin(SCOPE, "pr_create", "t", {"ratio": 0.5})
    assert not journal.path.exists()


@pytest.mark.parametrize("target", ["", "two\nlines", "https://user:pw@host/", "x" * 257])
def test_invalid_target_appends_nothing(journal: ej.EffectsJournal, target: str) -> None:
    with pytest.raises(ej.EntryInvalid):
        journal.begin(SCOPE, "pr_create", target, PAYLOAD)
    assert not journal.path.exists()


def test_payload_is_not_stored(journal: ej.EffectsJournal) -> None:
    body = "A comment body that must never reach the journal"
    key = journal.begin(SCOPE, "issue_comment", "issue:42", {"body": body}).key
    journal.complete(key, {"comment_id": 991})
    text = journal.path.read_text()
    assert body not in text
    started = _lines(journal)[0]
    assert started["operation_digest"] == ej.operation_digest({"body": body})


# ------------------------------------------------------------ complete / fail


def test_complete_without_start_is_refused(journal: ej.EffectsJournal) -> None:
    with pytest.raises(ej.IllegalTransition):
        journal.complete("ek1_" + "0" * 64, {"url": "u"})
    key = journal.request(SCOPE, "pr_create", "t", PAYLOAD)
    before = journal.path.read_bytes()
    with pytest.raises(ej.IllegalTransition):
        journal.complete(key, {"url": "u"})
    assert journal.path.read_bytes() == before


def test_result_stores_observable_identifiers(journal: ej.EffectsJournal) -> None:
    key = journal.begin(SCOPE, "pr_create", "t", PAYLOAD).key
    journal.complete(key, {"url": "https://github.com/o/r/pull/7", "commit_sha": "a" * 40})
    assert _lines(journal)[-1]["result"] == {
        "url": "https://github.com/o/r/pull/7",
        "commit_sha": "a" * 40,
    }
    assert _lines(journal)[-1]["resolution"] == "executed"


def test_multi_line_result_appends_nothing(journal: ej.EffectsJournal) -> None:
    key = journal.begin(SCOPE, "pr_create", "t", PAYLOAD).key
    before = journal.path.read_bytes()
    with pytest.raises(ej.EntryInvalid):
        journal.complete(key, {"note": "one\ntwo"})
    with pytest.raises(ej.EntryInvalid):
        journal.complete(key, {"url": "https://user:secret@host/"})
    assert journal.path.read_bytes() == before


def test_fail_validates_code_and_outcome(journal: ej.EffectsJournal) -> None:
    key = journal.begin(SCOPE, "pr_create", "t", PAYLOAD).key
    before = journal.path.read_bytes()
    with pytest.raises(ej.EntryInvalid):
        journal.fail(key, code="Has Spaces", outcome="unknown")
    with pytest.raises(ej.EntryInvalid):
        journal.fail(key, code="ok", outcome="maybe")  # type: ignore[arg-type]
    assert journal.path.read_bytes() == before


def test_fail_after_completion_is_refused(journal: ej.EffectsJournal) -> None:
    key = journal.begin(SCOPE, "pr_create", "t", PAYLOAD).key
    journal.complete(key, {})
    with pytest.raises(ej.IllegalTransition):
        journal.fail(key, code="late", outcome="unknown")


# ------------------------------------------------------------ request / cancel


def test_requested_effect_can_be_cancelled(journal: ej.EffectsJournal) -> None:
    key = journal.request(SCOPE, "deploy", "staging", {"sha": "a" * 40})
    assert journal.lookup(key).state == "requested"
    assert journal.lookup(key).policy is ej.ReplayPolicy.NEVER_REPLAY
    journal.cancel(key, reason_code="aborted")
    record = journal.lookup(key)
    assert record.state == "cancelled" and record.reason_code == "aborted"


def test_request_is_idempotent_while_requested(journal: ej.EffectsJournal) -> None:
    key = journal.request(SCOPE, "deploy", "staging", {"sha": "a" * 40})
    before = journal.path.read_bytes()
    assert journal.request(SCOPE, "deploy", "staging", {"sha": "a" * 40}) == key
    assert journal.path.read_bytes() == before


def test_requested_effect_can_be_begun(journal: ej.EffectsJournal) -> None:
    key = journal.request(SCOPE, "deploy", "staging", {"sha": "a" * 40})
    decision = journal.begin(SCOPE, "deploy", "staging", {"sha": "a" * 40})
    assert decision.action == "execute" and decision.key == key and decision.attempt == 1


def test_cancelled_effect_can_be_requested_again(journal: ej.EffectsJournal) -> None:
    key = journal.request(SCOPE, "deploy", "staging", {})
    journal.cancel(key, reason_code="superseded")
    journal._clock = lambda: "2026-12-10T12:00:05Z"
    assert journal.request(SCOPE, "deploy", "staging", {}) == key
    assert journal.lookup(key).state == "requested"


def test_cancel_after_start_is_refused(journal: ej.EffectsJournal) -> None:
    key = journal.begin(SCOPE, "deploy", "staging", {}).key
    before = journal.path.read_bytes()
    with pytest.raises(ej.IllegalTransition):
        journal.cancel(key, reason_code="aborted")
    assert journal.path.read_bytes() == before


def test_cancel_rejects_a_quarantine_reason(journal: ej.EffectsJournal) -> None:
    key = journal.request(SCOPE, "deploy", "staging", {})
    with pytest.raises(ej.EntryInvalid):
        journal.cancel(key, reason_code="probe_unknown")  # type: ignore[arg-type]


def test_request_for_unknown_kind_fails_closed(journal: ej.EffectsJournal) -> None:
    with pytest.raises(ej.UnknownEffectKind):
        journal.request(SCOPE, "send_fax", "t", {})
    assert not journal.path.exists()


def test_request_after_start_is_refused(journal: ej.EffectsJournal) -> None:
    journal.begin(SCOPE, "deploy", "staging", {})
    with pytest.raises(ej.IllegalTransition):
        journal.request(SCOPE, "deploy", "staging", {})


# ------------------------------------------------------------ append-only, schema


def test_earlier_lines_are_never_modified_by_any_operation(journal: ej.EffectsJournal) -> None:
    snapshots: list[bytes] = []

    def check() -> None:
        data = journal.path.read_bytes() if journal.path.exists() else b""
        if snapshots:
            assert data.startswith(snapshots[-1])
        snapshots.append(data)

    check()
    a = journal.request(SCOPE, "deploy", "staging", {})
    check()
    journal.cancel(a, reason_code="aborted")
    check()
    b = journal.begin(SCOPE, "pr_create", "t", PAYLOAD).key
    check()
    journal.fail(b, code="rejected", outcome="not_performed")
    check()
    journal.begin(SCOPE, "pr_create", "t", PAYLOAD)
    check()
    journal.complete(b, {"url": "u"})
    check()
    c = journal.begin(SCOPE, "pr_update", "pr:7", {"title": "x"}).key
    check()
    journal.fail(c, code="timeout_error", outcome="unknown")
    check()
    assert len(snapshots[-1].splitlines()) == 8


def test_module_output_validates_against_the_schema(journal: ej.EffectsJournal) -> None:
    a = journal.request(SCOPE, "deploy", "staging", {})
    journal.cancel(a, reason_code="operator_cancelled")
    b = journal.begin(SCOPE, "pr_create", "t", PAYLOAD).key
    journal.fail(b, code="rejected", outcome="not_performed", exit_code=1)
    journal.begin(SCOPE, "pr_create", "t", PAYLOAD)
    journal.complete(b, {"url": "https://example/pull/1", "number": 1, "draft": False})
    c = journal.begin(SCOPE, "pr_update", "pr:7", {"title": "x"}).key
    journal.fail(c, code="timeout_error", outcome="unknown")
    validator = Draft202012Validator(SCHEMA)
    for line in _lines(journal):
        errors = [e.message for e in validator.iter_errors(line)]
        assert not errors, (line, errors)


# ------------------------------------------------------------ effect lock


def _release_all_locks(journal: ej.EffectsJournal) -> None:
    held = getattr(journal, "_held", None)
    if held is not None:
        os.close(held[0])
        journal._held = None


_HOLDER = textwrap.dedent(
    """
    import sys
    sys.path.insert(0, sys.argv[1])
    import effects_journal as ej
    journal = ej.EffectsJournal(sys.argv[2], lock_dir=sys.argv[3])
    scope = ej.EffectScope("demo-change", "SUBMIT_PR", 7)
    decision = journal.begin(scope, "pr_create", "t", {"head": "x"})
    print(decision.action, flush=True)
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


def test_begin_reports_in_flight_while_a_live_process_holds_the_effect(
    tmp_path: Path, holder: subprocess.Popen[str]
) -> None:
    journal = ej.EffectsJournal(tmp_path / "effects.jsonl", lock_dir=tmp_path / "locks")
    before = journal.path.read_bytes()

    decision = journal.begin(SCOPE, "pr_create", "t", {"head": "x"})

    assert decision.action == "in_flight"
    assert journal.path.read_bytes() == before


def test_effect_lock_is_journal_wide(tmp_path: Path, holder: subprocess.Popen[str]) -> None:
    journal = ej.EffectsJournal(tmp_path / "effects.jsonl", lock_dir=tmp_path / "locks")
    before = journal.path.read_bytes()
    assert journal.begin(SCOPE, "pr_update", "pr:9", {"title": "y"}).action == "in_flight"
    assert journal.path.read_bytes() == before


def test_killed_holder_releases_the_lock(tmp_path: Path, holder: subprocess.Popen[str]) -> None:
    holder.send_signal(signal.SIGKILL)
    holder.wait()
    journal = ej.EffectsJournal(tmp_path / "effects.jsonl", lock_dir=tmp_path / "locks")
    assert journal.begin(SCOPE, "pr_create", "t", {"head": "x"}).action == "resolve_first"


def test_same_instance_cannot_start_a_second_effect_while_holding_one(
    journal: ej.EffectsJournal,
) -> None:
    assert journal.begin(SCOPE, "pr_create", "a", PAYLOAD).action == "execute"
    assert journal.begin(SCOPE, "pr_create", "b", PAYLOAD).action == "in_flight"


def test_terminal_event_releases_the_effect_lock(journal: ej.EffectsJournal) -> None:
    a = journal.begin(SCOPE, "pr_create", "a", PAYLOAD).key
    journal.complete(a, {})
    b = journal.begin(SCOPE, "pr_create", "b", PAYLOAD)
    assert b.action == "execute"
    journal.fail(b.key, code="timeout_error", outcome="unknown")
    assert journal.begin(SCOPE, "pr_create", "c", PAYLOAD).action == "execute"


def test_lock_files_live_under_the_per_worktree_git_dir(tmp_path: Path) -> None:
    worktree = tmp_path / "worktree"
    git_dir = tmp_path / "main" / ".git" / "worktrees" / "wt"
    git_dir.mkdir(parents=True)
    (worktree / "openspec" / "changes" / "demo-change").mkdir(parents=True)
    (worktree / ".git").write_text(f"gitdir: {git_dir}\n")
    journal = ej.EffectsJournal.for_change(worktree / "openspec" / "changes" / "demo-change")

    journal.begin(SCOPE, "pr_create", "t", PAYLOAD)

    locks = sorted(p.name for p in (git_dir / "effects-journal").iterdir())
    assert locks and all(name.endswith(".lock") for name in locks)
    assert sorted(p.name for p in journal.path.parent.iterdir()) == ["effects.jsonl"]


def test_lock_files_live_under_a_plain_git_dir(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    journal = ej.EffectsJournal(tmp_path / "effects.jsonl")
    journal.begin(SCOPE, "pr_create", "t", PAYLOAD)
    assert any((tmp_path / ".git" / "effects-journal").iterdir())


def test_lock_files_fall_back_to_the_temp_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_tmp = tmp_path / "tmp"
    fake_tmp.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    monkeypatch.setattr(ej.tempfile, "gettempdir", lambda: str(fake_tmp))
    monkeypatch.setattr(ej, "_git_dir_for", lambda start: None)
    journal = ej.EffectsJournal(outside / "effects.jsonl")
    journal.begin(SCOPE, "pr_create", "t", PAYLOAD)
    assert any((fake_tmp / "effects-journal").iterdir())


def test_two_journals_in_one_lock_dir_do_not_share_a_lock(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    one = ej.EffectsJournal(tmp_path / "a" / "effects.jsonl", lock_dir=tmp_path / "locks")
    two = ej.EffectsJournal(tmp_path / "b" / "effects.jsonl", lock_dir=tmp_path / "locks")
    assert one.begin(SCOPE, "pr_create", "t", PAYLOAD).action == "execute"
    assert two.begin(SCOPE, "pr_create", "t", PAYLOAD).action == "execute"
