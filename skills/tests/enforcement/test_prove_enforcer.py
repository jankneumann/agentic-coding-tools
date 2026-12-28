"""prove_enforcer: today's enforcer must fail (pytest exit 1) on the recorded commit.

These tests build a throwaway git repository so they never depend on the real
history; the real seeded rules are proven by the ``enforcement-proofs`` CI job.
"""

from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

import pytest

ENFORCER = "pkg/tests/test_rule.py"

ENFORCER_SRC = textwrap.dedent(
    """
    from pathlib import Path

    ROOT = Path(__file__).resolve().parents[1]

    def test_no_forbidden_word():
        text = (ROOT / "module.txt").read_text()
        assert "forbidden" not in text, "module.txt contains the forbidden word"

    def test_unrelated():
        assert True
    """
)


def _git(repo: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        check=True, capture_output=True, text=True,
    )
    return out.stdout.strip()


@pytest.fixture()
def repo(tmp_path: Path) -> dict[str, object]:
    """bad commit: module has the word, no enforcer yet; HEAD: fixed + enforcer."""
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    _git(root, "init", "-q")
    (root / "pkg" / "pyproject.toml").write_text("[tool.pytest.ini_options]\n")
    (root / "pkg" / "module.txt").write_text("this is forbidden\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "bad")
    bad = _git(root, "rev-parse", "HEAD")
    (root / "pkg" / "module.txt").write_text("this is fine\n")
    (root / "pkg" / "tests").mkdir()
    (root / ENFORCER).write_text(ENFORCER_SRC)
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "fix and guard")
    good = _git(root, "rev-parse", "HEAD")
    return {"root": root, "bad": bad, "good": good}


def rule(sha: str, **prove) -> dict[str, object]:
    return {
        "id": "no-forbidden-word",
        "statement": "module.txt never contains the forbidden word",
        "level": "test",
        "enforcer": ENFORCER,
        "proven_failing_commit": sha,
        "source": "README.md",
        "prove": prove,
    }


def test_proven_when_enforcer_fails_on_recorded_commit(er, repo, tmp_path):
    result = er.prove_rule(rule(repo["bad"], expect="forbidden word"), repo["root"],
                           scratch=tmp_path)
    assert result.proven, result.detail
    assert result.returncode == 1


def test_not_proven_when_enforcer_passes_on_recorded_commit(er, repo, tmp_path):
    result = er.prove_rule(rule(repo["good"]), repo["root"], scratch=tmp_path)
    assert not result.proven
    assert "pytest exit 0" in result.detail


def test_select_narrows_to_the_named_test(er, repo, tmp_path):
    result = er.prove_rule(rule(repo["bad"], select="test_unrelated"), repo["root"],
                           scratch=tmp_path)
    assert not result.proven
    assert "pytest exit 0" in result.detail


def test_failure_without_expected_text_is_not_proof(er, repo, tmp_path):
    result = er.prove_rule(rule(repo["bad"], expect="some other message"), repo["root"],
                           scratch=tmp_path)
    assert not result.proven
    assert "without 'some other message'" in result.detail


def test_collection_error_is_not_proof(er, repo, tmp_path):
    (repo["root"] / ENFORCER).write_text("import does_not_exist_anywhere\n")
    result = er.prove_rule(rule(repo["bad"]), repo["root"], scratch=tmp_path)
    assert not result.proven
    assert result.returncode == 2


def test_unknown_commit_is_reported(er, repo, tmp_path):
    result = er.prove_rule(rule("f" * 40), repo["root"], scratch=tmp_path)
    assert not result.proven
    assert "not in local history" in result.detail


def test_missing_overlay_path_is_reported(er, repo, tmp_path):
    result = er.prove_rule(rule(repo["bad"], support=["pkg/nope.py"]), repo["root"],
                           scratch=tmp_path)
    assert not result.proven
    assert "pkg/nope.py" in result.detail


def test_docs_rule_has_nothing_to_prove(er, repo):
    docs = {"id": "x", "level": "docs", "enforcer": None, "proven_failing_commit": None}
    result = er.prove_rule(docs, repo["root"])
    assert not result.proven
    assert "docs-level" in result.detail


def test_cli_prove_by_id_and_all(er, repo, capsys):
    root = repo["root"]
    (root / "docs" / "enforcement").mkdir(parents=True)
    (root / er.REGISTRY_REL).write_text(
        textwrap.dedent(
            f"""
            schema_version: 1
            rules:
              - id: no-forbidden-word
                statement: module.txt never contains the forbidden word
                level: test
                enforcer: {ENFORCER}
                proven_failing_commit: {repo["bad"]}
                source: README.md
              - id: written-down
                statement: a convention
                level: docs
                enforcer: null
                proven_failing_commit: null
                source: README.md
            """
        )
    )
    assert er.main(["--root", str(root), "prove", "no-forbidden-word"]) == 0
    assert "PROVEN no-forbidden-word" in capsys.readouterr().out
    assert er.main(["--root", str(root), "prove", "--all"]) == 0
    out = capsys.readouterr().out
    assert "written-down" not in out
    assert er.main(["--root", str(root), "prove", "no-such-rule"]) == 2
