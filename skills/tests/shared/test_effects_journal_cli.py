"""Operator command line: ``status`` and ``release`` (design D14).

Spec: effects-journal / Operator Command Line. Contract: contracts/README.md "CLI contract".
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parents[2] / "shared"
sys.path.insert(0, str(SHARED))

import effects_journal as ej  # noqa: E402

MODULE = SHARED / "effects_journal.py"
CHANGE_ID = "demo-change"
SCOPE = ej.EffectScope(CHANGE_ID, "SUBMIT_PR", 7)
NO_DIGEST = "sha256:" + "0" * 64


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "openspec" / "changes" / CHANGE_ID).mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _journal(repo: Path) -> ej.EffectsJournal:
    return ej.EffectsJournal.for_change(
        repo / "openspec" / "changes" / CHANGE_ID, lock_dir=repo / "locks"
    )


def _interrupt(journal: ej.EffectsJournal, kind: str, target: str) -> str:
    key = journal.begin(SCOPE, kind, target, {}).key
    os.close(journal._held[0])  # the executing process died
    journal._held = None
    return key


def _quarantine(journal: ej.EffectsJournal) -> str:
    key = _interrupt(journal, "deploy", "staging")
    [resolution] = journal.resolve_interrupted(keys=[key])
    assert resolution.action == "quarantined"
    return key


def _digest(repo: Path, key: str) -> str:
    """What the operator copies from ``status`` into ``release``."""
    record = _journal(repo).lookup(key)
    assert record is not None
    return record.history_digest


def _run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    code = ej.main(argv)
    out, err = capsys.readouterr()
    return code, out, err


# ------------------------------------------------------------ status


def test_clean_journal_status(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    journal = _journal(repo)
    ej.run_effect(journal, SCOPE, "pr_create", "o/r#1", {}, execute=lambda: {"number": 1})

    code, out, _ = _run(["status", "--change-id", CHANGE_ID], capsys)
    assert code == 0
    assert "1 effect" in out

    code, out, _ = _run(["status", "--json", "--change-id", CHANGE_ID], capsys)
    assert code == 0
    assert json.loads(out) == {
        "effects": 1,
        "effect_running": False,
        "unresolved": [],
        "quarantined": [],
        "warnings": [],
    }


def test_absent_journal_is_clean(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = _run(["status", "--json", "--change-id", CHANGE_ID], capsys)
    assert code == 0
    assert json.loads(out)["effects"] == 0
    assert not (repo / "openspec" / "changes" / CHANGE_ID / "effects.jsonl").exists()


def test_quarantined_status(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    key = _quarantine(_journal(repo))

    code, out, _ = _run(["status", "--json", "--change-id", CHANGE_ID], capsys)
    assert code == 4
    report = json.loads(out)
    assert report["effects"] == 1 and report["unresolved"] == []
    [item] = report["quarantined"]
    assert item == {
        "key": key,
        "effect_kind": "deploy",
        "target": "staging",
        "state": "quarantined",
        "policy": "never_replay",
        "attempts": 1,
        "reason_code": "never_replay_interrupted",
        "history_digest": _digest(repo, key),
    }

    code, out, _ = _run(["status", "--change-id", CHANGE_ID], capsys)
    assert code == 4
    assert key in out and "never_replay_interrupted" in out
    assert _digest(repo, key) in out


def test_unresolved_status(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    key = _interrupt(_journal(repo), "pr_update", "o/r#3")

    code, out, _ = _run(["status", "--json", "--change-id", CHANGE_ID], capsys)
    assert code == 3
    [item] = json.loads(out)["unresolved"]
    assert (item["key"], item["state"], item["reason_code"]) == (key, "started", None)


def test_quarantine_outranks_unresolved(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    journal = _journal(repo)
    _quarantine(journal)
    _interrupt(journal, "pr_update", "o/r#3")
    code, _, _ = _run(["status", "--journal", str(journal.path)], capsys)
    assert code == 4


def test_status_is_read_only(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    journal = _journal(repo)
    _interrupt(journal, "deploy", "staging")
    before = journal.path.read_bytes()
    _run(["status", "--journal", str(journal.path)], capsys)
    assert journal.path.read_bytes() == before


def test_corrupt_journal_status(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    journal = _journal(repo)
    ej.run_effect(journal, SCOPE, "pr_create", "o/r#1", {}, execute=lambda: {})
    lines = journal.path.read_text().splitlines(keepends=True)
    journal.path.write_text(lines[0] + "{not json}\n" + lines[1])

    code, out, err = _run(["status", "--change-id", CHANGE_ID], capsys)
    assert code == 2
    assert "line 2" in err
    assert out == ""


def test_status_reports_warnings(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    journal = _journal(repo)
    ej.run_effect(journal, SCOPE, "pr_create", "o/r#1", {}, execute=lambda: {})
    with journal.path.open("a") as handle:
        handle.write('{"schema_version": 1, "ev')

    code, out, _ = _run(["status", "--json", "--change-id", CHANGE_ID], capsys)
    assert code == 0
    [warning] = json.loads(out)["warnings"]
    assert warning.startswith("torn_tail")


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["status"],
        ["status", "--change-id", CHANGE_ID, "--journal", "x.jsonl"],
        ["status", "--change-id", "../escape"],
        ["status", "--change-id", "no-such-change"],
        ["frobnicate", "--change-id", CHANGE_ID],
    ],
)
def test_usage_errors_exit_2(
    repo: Path, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    code, _, err = _run(argv, capsys)
    assert code == 2
    assert err


def test_archived_change_is_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                  capsys: pytest.CaptureFixture[str]) -> None:
    archived = tmp_path / "openspec" / "changes" / "archive" / f"2026-12-01-{CHANGE_ID}"
    archived.mkdir(parents=True)
    journal = ej.EffectsJournal.for_change(archived, lock_dir=tmp_path / "locks")
    _quarantine(journal)
    monkeypatch.chdir(tmp_path)
    code, _, _ = _run(["status", "--change-id", CHANGE_ID], capsys)
    assert code == 4


# ------------------------------------------------------------ release


def test_release_from_the_command_line(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    journal = _journal(repo)
    key = _quarantine(journal)

    code, out, _ = _run(
        ["release", "--key", key, "--verdict", "not_performed", "--decided-by", "jan",
         "--history-digest", _digest(repo, key), "--change-id", CHANGE_ID],
        capsys,
    )
    assert code == 0
    assert key[:12] in out
    record = journal.lookup(key)
    assert (record.state, record.result) == ("failed", None)

    code, _, _ = _run(["status", "--change-id", CHANGE_ID], capsys)
    assert code == 0


def test_release_as_happened_records_the_result(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = _journal(repo)
    key = _quarantine(journal)

    code, _, _ = _run(
        ["release", "--key", key, "--verdict", "happened", "--decided-by", "jan",
         "--history-digest", _digest(repo, key),
         "--result", "url=https://example.test/deploys/9", "--result", "run=9",
         "--journal", str(journal.path)],
        capsys,
    )
    assert code == 0
    record = journal.lookup(key)
    assert record.state == "completed"
    assert dict(record.result) == {"url": "https://example.test/deploys/9", "run": 9}
    last = json.loads(journal.path.read_text().splitlines()[-1])
    assert (last["resolution"], last["decided_by"]) == ("operator", "jan")


def test_release_accepts_the_escalation_key_prefix(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = _journal(repo)
    key = _quarantine(journal)
    [escalation] = journal.blocking_escalations()
    assert key[:12] in escalation.text

    code, _, _ = _run(
        ["release", "--key", key[:12], "--verdict", "not_performed", "--decided-by", "jan",
         "--history-digest", _digest(repo, key), "--change-id", CHANGE_ID],
        capsys,
    )
    assert code == 0
    assert journal.lookup(key).state == "failed"


def test_release_of_an_effect_that_is_not_quarantined_exits_1(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = _journal(repo)
    key = _interrupt(journal, "pr_update", "o/r#3")
    before = journal.path.read_bytes()

    code, _, err = _run(
        ["release", "--key", key, "--verdict", "happened", "--decided-by", "jan",
         "--history-digest", _digest(repo, key), "--change-id", CHANGE_ID],
        capsys,
    )
    assert code == 1
    assert "not quarantined" in err
    assert journal.path.read_bytes() == before

    code, _, _ = _run(
        ["release", "--key", "ek1_" + "0" * 64, "--verdict", "happened", "--decided-by",
         "jan", "--history-digest", NO_DIGEST, "--change-id", CHANGE_ID],
        capsys,
    )
    assert code == 1


@pytest.mark.parametrize(
    "extra",
    [
        ["--verdict", "maybe", "--decided-by", "jan"],
        ["--verdict", "happened"],
        ["--verdict", "happened", "--decided-by", "  "],
        ["--verdict", "not_performed", "--decided-by", "jan", "--result", "a=b"],
        ["--verdict", "happened", "--decided-by", "jan", "--result", "no-equals"],
        ["--verdict", "happened", "--decided-by", "jan", "--result", "Bad Key=x"],
    ],
)
def test_release_usage_errors_exit_2(
    repo: Path, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    journal = _journal(repo)
    key = _quarantine(journal)
    before = journal.path.read_bytes()

    code, _, err = _run(
        ["release", "--key", key, "--history-digest", _digest(repo, key),
         "--change-id", CHANGE_ID, *extra],
        capsys,
    )
    assert code == 2
    assert err
    assert journal.path.read_bytes() == before


@pytest.mark.parametrize("digest", [[], ["--history-digest", "latest"]])
def test_release_needs_the_history_digest_from_status(
    repo: Path, capsys: pytest.CaptureFixture[str], digest: list[str]
) -> None:
    journal = _journal(repo)
    key = _quarantine(journal)
    before = journal.path.read_bytes()

    code, _, err = _run(
        ["release", "--key", key, "--verdict", "happened", "--decided-by", "jan",
         "--change-id", CHANGE_ID, *digest],
        capsys,
    )
    assert code == 2
    assert "history" in err
    assert journal.path.read_bytes() == before


def test_release_after_the_journal_changed_exits_1(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = _journal(repo)
    key = _quarantine(journal)
    before = journal.path.read_bytes()

    code, _, err = _run(
        ["release", "--key", key, "--verdict", "happened", "--decided-by", "jan",
         "--history-digest", NO_DIGEST, "--change-id", CHANGE_ID],
        capsys,
    )
    assert code == 1
    assert "status" in err and "not quarantined" not in err
    assert journal.path.read_bytes() == before


def test_release_while_an_effect_runs_exits_1(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = _journal(repo)
    key = _quarantine(journal)
    # The command line has no lock directory option, so the run uses the default one too.
    running = ej.EffectsJournal.for_change(repo / "openspec" / "changes" / CHANGE_ID)
    assert running.begin(SCOPE, "pr_create", "main", {}).action == "execute"
    code, _, err = _run(
        ["release", "--key", key, "--verdict", "not_performed", "--decided-by", "jan",
         "--history-digest", _digest(repo, key), "--change-id", CHANGE_ID],
        capsys,
    )
    assert code == 1
    assert "running" in err
    assert journal.lookup(key).state == "quarantined"
    os.close(running._held[0])
    running._held = None


def test_release_on_a_corrupt_journal_exits_2(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = _journal(repo)
    key = _quarantine(journal)
    journal.path.write_text("{oops}\n" + journal.path.read_text())

    code, _, err = _run(
        ["release", "--key", key, "--verdict", "happened", "--decided-by", "jan",
         "--history-digest", NO_DIGEST, "--change-id", CHANGE_ID],
        capsys,
    )
    assert code == 2
    assert "line 1" in err


# ------------------------------------------------------------ script entry point


def test_module_runs_as_a_script_without_skills_on_the_path(repo: Path) -> None:
    journal = _journal(repo)
    _quarantine(journal)

    help_run = subprocess.run(
        [sys.executable, "-I", str(MODULE), "--help"],
        cwd=repo, capture_output=True, text=True, check=False,
    )
    assert help_run.returncode == 0, help_run.stderr
    assert "status" in help_run.stdout and "release" in help_run.stdout

    status = subprocess.run(
        [sys.executable, "-I", str(MODULE), "status", "--json", "--change-id", CHANGE_ID],
        cwd=repo, capture_output=True, text=True, check=False,
    )
    assert status.returncode == 4, status.stderr
    assert len(json.loads(status.stdout)["quarantined"]) == 1


def test_result_values_keep_leading_zeros() -> None:
    pairs = ["run=007", "zero=0", "delta=-3", "count=42", "minus_zero=-0"]
    assert ej._cli_result(pairs) == {
        "run": "007", "zero": 0, "delta": -3, "count": 42, "minus_zero": "-0"
    }


def test_status_withholds_the_digest_while_an_effect_runs(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A verdict decided before the run ends would still match the journal afterwards."""
    key = _quarantine(_journal(repo))
    # The command line has no lock directory option, so the run uses the default one too.
    running = ej.EffectsJournal.for_change(repo / "openspec" / "changes" / CHANGE_ID)
    assert running.begin(SCOPE, "pr_create", "main", {}).action == "execute"

    code, out, _ = _run(["status", "--json", "--change-id", CHANGE_ID], capsys)
    report = json.loads(out)
    assert (code, report["effect_running"]) == (4, True)
    assert [i["history_digest"] for i in report["quarantined"] + report["unresolved"]] == [None] * 2
    code, out, _ = _run(["status", "--change-id", CHANGE_ID], capsys)
    assert _digest(repo, key) not in out
    assert "still running" in out

    running.complete(running._held[1], {})
    code, out, _ = _run(["status", "--json", "--change-id", CHANGE_ID], capsys)
    report = json.loads(out)
    assert (code, report["effect_running"]) == (4, False)
    assert report["quarantined"][0]["history_digest"] == _digest(repo, key)
