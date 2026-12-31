"""Storage: locked append with fsync, fold-on-read, corruption and size rules.

Design D1, D7, D8, D10. Spec: effects-journal / Effects Journal Artifact;
Corruption and Merge Handling; Bounded Entries Without Transcripts.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parents[2] / "shared"
sys.path.insert(0, str(SHARED))

import effects_journal as ej  # noqa: E402

AT = "2026-12-10T12:00:00Z"
SCOPE = ej.EffectScope("demo-change", "SUBMIT_PR", 7)


def _identity(target: str = "t", kind: str = "pr_create", scope: ej.EffectScope = SCOPE) -> dict:
    return ej._identity_fields(scope, kind, target, ej.operation_digest({"target": target}))


def _line(event: str, identity: dict | None = None, **fields: object) -> bytes:
    return ej._encode_entry(ej._build_entry(event, identity or _identity(), AT, **fields))


def _started(identity: dict | None = None, attempt: int = 1) -> bytes:
    return _line("started", identity, policy="verify_then_skip", attempt=attempt)


def _completed(identity: dict | None = None, attempt: int = 1, **result: object) -> bytes:
    return _line(
        "completed", identity, attempt=attempt, result=result or {"url": "u"}, resolution="executed"
    )


def _journal(tmp_path: Path, name: str = "effects.jsonl") -> ej.EffectsJournal:
    return ej.EffectsJournal(tmp_path / name, lock_dir=tmp_path / "locks")


def _append(journal: ej.EffectsJournal, line: bytes) -> None:
    entry = json.loads(line)
    journal._write(lambda _fold: entry)


# ------------------------------------------------------------ absent / create


def test_absent_journal_reads_as_empty_and_is_not_created(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    assert journal.lookup("ek1_" + "0" * 64) is None
    assert journal.effects() == []
    assert journal.unresolved() == []
    assert journal.warnings() == []
    assert not journal.path.exists()


def test_first_append_creates_the_journal_with_one_fsynced_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _journal(tmp_path)
    synced: list[int] = []
    real_fsync = os.fsync

    def recording_fsync(fd: int) -> None:
        synced.append(fd)
        real_fsync(fd)

    monkeypatch.setattr(ej.os, "fsync", recording_fsync)
    _append(journal, _started())

    assert journal.path.read_bytes() == _started()
    assert len(synced) >= 2, "file and directory must both be fsynced on creation"


def test_for_change_uses_the_change_directory(tmp_path: Path) -> None:
    change = tmp_path / "openspec" / "changes" / "demo-change"
    change.mkdir(parents=True)
    journal = ej.EffectsJournal.for_change(change, lock_dir=tmp_path / "locks")
    assert journal.path == change / ej.JOURNAL_FILENAME
    assert ej.JOURNAL_FILENAME == "effects.jsonl"


def test_journal_opened_at_an_explicit_path(tmp_path: Path) -> None:
    elsewhere = tmp_path / "not-openspec" / "custom.jsonl"
    elsewhere.parent.mkdir()
    journal = ej.EffectsJournal(str(elsewhere), lock_dir=tmp_path / "locks")
    _append(journal, _started())
    assert isinstance(journal.path, Path)
    assert journal.lookup(_identity()["key"]).state == "started"


# ------------------------------------------------------------ append-only


def test_earlier_lines_are_never_modified(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    lines = [
        _started(_identity("a")),
        _started(_identity("b")),
        _completed(_identity("a")),
        _line("failed", _identity("b"), attempt=1, outcome="unknown", error={"code": "boom"}),
    ]
    for line in lines:
        before = journal.path.read_bytes() if journal.path.exists() else b""
        _append(journal, line)
        after = journal.path.read_bytes()
        assert after.startswith(before)
        assert after[len(before):] == line


# ------------------------------------------------------------ fold


def test_fold_derives_state_attempts_policy_and_result(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    ident = _identity()
    _append(journal, _started(ident))
    _append(journal, _line("failed", ident, attempt=1, outcome="not_performed", error={"code": "rejected"}))
    _append(journal, _started(ident, attempt=2))
    _append(journal, _completed(ident, attempt=2, url="https://example/pull/1", number=1))

    record = journal.lookup(ident["key"])
    assert record is not None
    assert record.state == "completed"
    assert record.attempts == 2
    assert record.policy is ej.ReplayPolicy.VERIFY_THEN_SKIP
    assert record.result == {"url": "https://example/pull/1", "number": 1}
    assert record.scope == SCOPE
    assert record.effect_kind == "pr_create" and record.target == "t"
    assert record.operation_digest == ident["operation_digest"]


def test_unknown_failure_is_indeterminate_and_unresolved(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    ident = _identity()
    _append(journal, _started(ident))
    _append(journal, _line("failed", ident, attempt=1, outcome="unknown", error={"code": "timeout_error"}))
    assert journal.lookup(ident["key"]).state == "indeterminate"
    assert [r.key for r in journal.unresolved()] == [ident["key"]]


def test_effects_for_scope_filters_by_transition(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    later = ej.EffectScope("demo-change", "SUBMIT_PR", 8)
    _append(journal, _started(_identity("a")))
    _append(journal, _started(_identity("b", scope=later)))
    assert [r.target for r in journal.effects()] == ["a", "b"]
    assert [r.target for r in journal.effects_for_scope(later)] == ["b"]
    assert [r.target for r in journal.effects_for_scope(SCOPE)] == ["a"]


def test_duplicate_identical_line_is_ignored(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    journal.path.write_bytes(_started() + _started() + _completed())
    record = journal.lookup(_identity()["key"])
    assert record.state == "completed" and record.attempts == 1
    assert journal.warnings() == []


def test_completed_absorbs_a_later_conflicting_event(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    ident = _identity()
    failed = _line("failed", ident, attempt=1, outcome="not_performed", error={"code": "rejected"})
    journal.path.write_bytes(_started(ident) + _completed(ident) + failed)
    assert journal.lookup(ident["key"]).state == "completed"
    assert any(w.startswith("merge_anomaly") for w in journal.warnings())


def test_illegal_merged_sequence_quarantines(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    ident = _identity()
    journal.path.write_bytes(
        _line("requested", ident, policy="verify_then_skip")
        + _line("cancelled", ident, reason_code="aborted")
        + _completed(ident)
    )
    record = journal.lookup(ident["key"])
    assert record.state == "quarantined"
    assert record.reason_code == "merge_anomaly"
    assert any(w.startswith("merge_anomaly") for w in journal.warnings())


def test_two_branches_starting_the_same_attempt_quarantines(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    ident = _identity()
    other_at = _started(ident).replace(AT.encode(), b"2026-12-10T12:00:01Z")
    journal.path.write_bytes(_started(ident) + other_at)
    assert journal.lookup(ident["key"]).state == "quarantined"


# ------------------------------------------------------------ corruption


def test_torn_tail_is_skipped_and_the_next_append_starts_a_fresh_line(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    good = _started(_identity("a"))
    journal.path.write_bytes(good + b'{"schema_version":1,"key":"ek1_')

    assert [r.target for r in journal.effects()] == ["a"]
    assert any(w.startswith("torn_tail") for w in journal.warnings())

    _append(journal, _started(_identity("b")))
    data = journal.path.read_bytes()
    assert data == good + _started(_identity("b"))
    assert [r.target for r in journal.effects()] == ["a", "b"]
    # The fragment is gone, so this instance is the only one that can still tell.
    assert [w.split(":")[0] for w in journal.warnings()] == ["torn_tail"]
    assert _journal(tmp_path).warnings() == []


def test_a_torn_tail_that_begin_cuts_off_is_reported_once(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    journal.path.write_bytes(b'{"schema_version":1,"key":"ek1_')
    decision = journal.begin(SCOPE, "pr_create", "t", {})
    assert [w.split(":")[0] for w in decision.warnings] == ["torn_tail"]


def _five_lines_with_bad_third(bad: bytes) -> bytes:
    lines = [_started(_identity(t)) for t in ("a", "b", "c", "d")]
    return lines[0] + lines[1] + bad + lines[2] + lines[3]


@pytest.mark.parametrize(
    "bad",
    [
        b"this is not json\n",
        b"\n",
        b'{"schema_version": 1}\n',
        b"[1, 2, 3]\n",
    ],
    ids=["not-json", "empty-line", "schema-violation", "not-an-object"],
)
def test_invalid_interior_line_fails_closed(tmp_path: Path, bad: bytes) -> None:
    journal = _journal(tmp_path)
    journal.path.write_bytes(_five_lines_with_bad_third(bad))
    before = journal.path.read_bytes()

    for read in (journal.effects, journal.unresolved, journal.warnings):
        with pytest.raises(ej.JournalCorrupt) as excinfo:
            read()
        assert excinfo.value.line_number == 3
        assert "line 3" in str(excinfo.value)
    with pytest.raises(ej.JournalCorrupt):
        journal.lookup(_identity("a")["key"])
    with pytest.raises(ej.JournalCorrupt):
        _append(journal, _started(_identity("e")))
    assert journal.path.read_bytes() == before


def test_tampered_identity_is_detected(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    tampered = _started(_identity("a")).replace(b'"target":"a"', b'"target":"z"')
    journal.path.write_bytes(_started(_identity("b")) + tampered)
    with pytest.raises(ej.JournalCorrupt) as excinfo:
        journal.effects()
    assert excinfo.value.line_number == 2


# ------------------------------------------------------------ size


def _bulk_lines(count: int) -> bytes:
    chunks = []
    for index in range(count // 2):
        ident = _identity(f"target-{index}")
        chunks.append(_started(ident))
        chunks.append(_completed(ident))
    return b"".join(chunks)


def test_full_journal_fails_closed(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    journal.path.write_bytes(_bulk_lines(ej.MAX_JOURNAL_LINES))
    before = journal.path.read_bytes()
    assert ej.MAX_JOURNAL_LINES == 2000
    with pytest.raises(ej.JournalFull):
        _append(journal, _started(_identity("one-more")))
    assert journal.path.read_bytes() == before


def test_journal_below_the_limit_accepts_one_more_line(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    journal.path.write_bytes(_bulk_lines(ej.MAX_JOURNAL_LINES - 4))
    _append(journal, _started(_identity("last")))
    assert journal.lookup(_identity("last")["key"]).state == "started"


def test_fold_of_a_full_journal_is_fast(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    journal.path.write_bytes(_bulk_lines(ej.MAX_JOURNAL_LINES))
    started = time.perf_counter()
    records = journal.effects()
    elapsed = time.perf_counter() - started
    assert len(records) == ej.MAX_JOURNAL_LINES // 2
    assert elapsed < 1.0, f"fold of 2000 lines took {elapsed:.3f}s (target <= 0.1s)"


def test_a_line_over_the_byte_limit_is_corrupt(tmp_path: Path) -> None:
    """The writer refuses such a line, so only a merge or a hand edit can add one."""
    journal = _journal(tmp_path)
    key = journal.begin(SCOPE, "pr_create", "head-branch", {}).key
    journal.complete(key, {"id": "1"})
    lines = journal.path.read_bytes().splitlines()
    entry = json.loads(lines[-1])
    entry["result"] = {f"field_{index}": "x" * 512 for index in range(8)}
    ej._validate_entry(entry)
    lines[-1] = json.dumps(entry).encode()
    journal.path.write_bytes(b"\n".join(lines) + b"\n")

    with pytest.raises(ej.JournalCorrupt, match="4096") as excinfo:
        journal.lookup(key)
    assert excinfo.value.line_number == len(lines)


# ------------------------------------------------------------ last line without a newline


def test_a_complete_last_line_without_its_newline_is_kept(tmp_path: Path) -> None:
    """Dropping it would forget that the effect was started, and run it again."""
    journal = _journal(tmp_path)
    ident = _identity(kind="deploy")
    line = _line("started", ident, policy="never_replay", attempt=1)
    journal.path.write_bytes(line[:-1])

    assert journal.lookup(ident["key"]).state == "started"
    assert journal.warnings() == []

    _append(journal, _started(_identity("b")))
    assert journal.path.read_bytes() == line + _started(_identity("b"))


@pytest.mark.parametrize("tail", [b"{}", b"[1]", b"7", b"x" * ej.MAX_LINE_BYTES])
def test_a_last_line_no_torn_append_can_leave_is_corrupt(tmp_path: Path, tail: bytes) -> None:
    journal = _journal(tmp_path)
    data = _started(_identity("a")) + tail
    journal.path.write_bytes(data)
    with pytest.raises(ej.JournalCorrupt) as excinfo:
        journal.effects()
    assert excinfo.value.line_number == 2
    with pytest.raises(ej.JournalCorrupt):
        _append(journal, _started(_identity("b")))
    assert journal.path.read_bytes() == data


def test_every_truncation_of_a_line_is_a_torn_tail(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    line = _started()
    for length in range(1, len(line) - 1):
        journal.path.write_bytes(line[:length])
        assert journal.effects() == []
        assert [w.split(":")[0] for w in journal.warnings()] == ["torn_tail"]


@pytest.mark.parametrize("suffix", [".append.lock", ".lock"])
def test_a_symlinked_lock_file_is_refused(tmp_path: Path, suffix: str) -> None:
    journal = _journal(tmp_path)
    lock = journal._lock_path(suffix)
    lock.parent.mkdir(parents=True, exist_ok=True)
    elsewhere = tmp_path / "elsewhere"
    lock.symlink_to(elsewhere)
    with pytest.raises(OSError):
        journal.begin(SCOPE, "pr_create", "t", {})
    assert not elsewhere.exists()


def test_a_symlinked_journal_is_refused(tmp_path: Path) -> None:
    """Its target would be cut back like a torn tail and written to."""
    elsewhere = tmp_path / "notes.txt"
    elsewhere.write_text("draft")
    journal = _journal(tmp_path)
    journal.path.symlink_to(elsewhere)
    with pytest.raises(OSError):
        journal.begin(SCOPE, "pr_create", "t", {})
    with pytest.raises(OSError):
        journal.effects()
    assert elsewhere.read_text() == "draft"


@pytest.mark.parametrize("end", ["\n", ""], ids=["whole line", "last line without newline"])
def test_json_nested_too_deeply_is_corrupt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, end: str
) -> None:
    """Some Python versions raise RecursionError for nesting that fits in one line."""
    path = tmp_path / "effects.jsonl"
    path.write_text("[" * 1500 + "]" * 1500 + end)

    def too_deep(_raw: bytes) -> object:
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr(ej.json, "loads", too_deep)
    with pytest.raises(ej.JournalCorrupt):
        ej.EffectsJournal(path, lock_dir=tmp_path / "l").effects()
