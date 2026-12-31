"""``effects.jsonl`` merges line-wise with ``merge=union`` (design D8).

Spec: effects-journal / "Two branches append and merge cleanly".

The merge itself is exercised with raw fixture lines and a throwaway git
repository, so it does not depend on the journal module.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from openspec_paths import repo_root_from

ROOT = repo_root_from(__file__, 3)
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "effects_journal" / "valid"
RULE = "openspec/changes/**/effects.jsonl merge=union text eol=lf"
JOURNAL = "openspec/changes/demo-change/effects.jsonl"


def _line(fixture: str, **changes: Any) -> str:
    entry = json.loads((FIXTURES / f"{fixture}.json").read_text())
    entry.update(changes)
    return json.dumps(entry, separators=(",", ":"), ensure_ascii=True) + "\n"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_AUTHOR_NAME="test",
        GIT_AUTHOR_EMAIL="test@example.invalid",
        GIT_COMMITTER_NAME="test",
        GIT_COMMITTER_EMAIL="test@example.invalid",
    )
    return subprocess.run(
        ["git", "-c", "commit.gpgsign=false", *args],
        cwd=repo, env=env, capture_output=True, text=True, check=False,
    )


def _ok(proc: subprocess.CompletedProcess[str]) -> str:
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc.stdout


def _append_and_commit(repo: Path, lines: list[str], message: str) -> None:
    with (repo / JOURNAL).open("a") as handle:
        handle.writelines(lines)
    _ok(_git(repo, "commit", "-q", "-am", message))


def _merged_repo(tmp_path: Path, base: list[str], ours: list[str], theirs: list[str]) -> Path:
    """Base journal on main; ``ours`` appended on main, ``theirs`` on a branch; merge."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _ok(_git(repo, "init", "-q", "-b", "main"))
    (repo / ".gitattributes").write_text(RULE + "\n")
    (repo / JOURNAL).parent.mkdir(parents=True)
    (repo / JOURNAL).write_text("".join(base))
    _ok(_git(repo, "add", "-A"))
    _ok(_git(repo, "commit", "-q", "-m", "base"))
    _ok(_git(repo, "checkout", "-q", "-b", "theirs"))
    _append_and_commit(repo, theirs, "theirs")
    _ok(_git(repo, "checkout", "-q", "main"))
    _append_and_commit(repo, ours, "ours")
    merge = _git(repo, "merge", "--no-edit", "theirs")
    assert merge.returncode == 0, f"merge conflicted:\n{merge.stdout}{merge.stderr}"
    assert _ok(_git(repo, "status", "--porcelain")) == ""
    return repo


BASE = [_line("started")]
OURS = [_line("completed_executed")]
_IDENTITY = ("key", "change_id", "phase", "transition_sequence", "effect_kind", "target",
             "operation_digest")
_TEARDOWN = json.loads(_line("started_standalone_skill"))
THEIRS = [
    _line("started_standalone_skill", attempt=1, at="2026-12-10T12:01:00Z"),
    _line("failed_unknown", at="2026-12-10T12:02:00Z",
          **{field: _TEARDOWN[field] for field in _IDENTITY}),
]


def test_repository_declares_the_union_rule() -> None:
    attributes = (ROOT / ".gitattributes").read_text().splitlines()
    assert RULE in attributes
    check = subprocess.run(
        ["git", "check-attr", "merge", "--", JOURNAL],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    if check.returncode != 0:
        pytest.skip(f"git check-attr unavailable here: {check.stderr.strip()}")
    assert check.stdout.strip().endswith("merge: union")
    other = subprocess.run(
        ["git", "check-attr", "merge", "--", "openspec/changes/demo-change/loop-state.json"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    assert other.stdout.strip().endswith("merge: unspecified")


def test_two_branches_append_and_merge_cleanly(tmp_path: Path) -> None:
    repo = _merged_repo(tmp_path, BASE, OURS, THEIRS)
    merged = (repo / JOURNAL).read_text().splitlines(keepends=True)

    assert merged[: len(BASE)] == BASE
    assert sorted(merged) == sorted(BASE + OURS + THEIRS)
    for line in merged:
        json.loads(line)


def test_identical_lines_on_both_branches_merge_cleanly(tmp_path: Path) -> None:
    repo = _merged_repo(tmp_path, BASE, OURS, OURS)
    merged = (repo / JOURNAL).read_text().splitlines(keepends=True)
    assert set(merged) == set(BASE + OURS)


def test_a_checkout_never_converts_line_endings(tmp_path: Path) -> None:
    """A carriage return changes ``history_digest``, which voids operator verdicts."""
    repo = _merged_repo(tmp_path, BASE, OURS, THEIRS)
    _ok(_git(repo, "config", "core.autocrlf", "true"))
    (repo / JOURNAL).unlink()
    _ok(_git(repo, "checkout", "--", JOURNAL))
    assert b"\r" not in (repo / JOURNAL).read_bytes()


# ------------------------------------------------------------ fold with the real module


def _fold(path: Path, lock_dir: Path) -> dict[str, str]:
    import sys

    shared = str(Path(__file__).resolve().parents[2] / "shared")
    if shared not in sys.path:
        sys.path.insert(0, shared)
    import effects_journal as ej

    journal = ej.EffectsJournal(path, lock_dir=lock_dir)
    return {record.key: record.state for record in journal.effects()}


def test_merged_journal_folds_to_the_union_of_both_branches(tmp_path: Path) -> None:
    repo = _merged_repo(tmp_path, BASE, OURS, THEIRS)
    branch_files = {}
    for name, lines in (("ours", BASE + OURS), ("theirs", BASE + THEIRS)):
        branch_files[name] = tmp_path / f"{name}.jsonl"
        branch_files[name].write_text("".join(lines))

    ours = _fold(branch_files["ours"], tmp_path / "locks")
    theirs = _fold(branch_files["theirs"], tmp_path / "locks")
    merged = _fold(repo / JOURNAL, tmp_path / "locks")

    teardown_key = _TEARDOWN["key"]
    pr_key = json.loads(BASE[0])["key"]
    assert ours == {pr_key: "completed"}
    assert theirs == {pr_key: "started", teardown_key: "indeterminate"}
    assert merged == {pr_key: "completed", teardown_key: "indeterminate"}


def test_interleaved_events_for_one_effect_fold_conservatively(tmp_path: Path) -> None:
    # Both branches resolved the same interrupted pr_create differently.
    repo = _merged_repo(
        tmp_path, BASE, OURS, [_line("failed_unknown", at="2026-12-10T12:03:00Z")]
    )
    pr_key = json.loads(BASE[0])["key"]
    assert _fold(repo / JOURNAL, tmp_path / "locks") == {pr_key: "completed"}


def test_identical_lines_fold_once(tmp_path: Path) -> None:
    repo = _merged_repo(tmp_path, BASE, OURS, OURS)
    pr_key = json.loads(BASE[0])["key"]
    assert _fold(repo / JOURNAL, tmp_path / "locks") == {pr_key: "completed"}
