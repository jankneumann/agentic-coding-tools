"""Grandfather-baseline tests for plan_lint.py --all (plan-artifact-lint 10-13)."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SKILLS_ROOT = Path(__file__).resolve().parents[2]
LINTER_PATH = SKILLS_ROOT / "plan-feature" / "scripts" / "plan_lint.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "plan_lint"


def _load_linter():
    spec = importlib.util.spec_from_file_location("plan_lint_baseline_under_test", LINTER_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


plan_lint = _load_linter()


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository root with one passing and one failing active change."""
    changes = tmp_path / "openspec" / "changes"
    shutil.copytree(FIXTURES / "template", changes / "good-change")
    shutil.copytree(FIXTURES / "malformed", changes / "legacy-change")
    (changes / "archive" / "2026-01-01-old-change").mkdir(parents=True)
    (tmp_path / "docs" / "enforcement").mkdir(parents=True)
    return tmp_path


def _write_baseline(repo: Path, *entries: str) -> Path:
    path = repo / "docs" / "enforcement" / "plan-lint-baseline.txt"
    path.write_text("# grandfathered changes\n" + "".join(f"{e}\n" for e in entries))
    return path


def test_new_failing_change_blocks(repo, capsys):
    """plan-artifact-lint.10: a failing change not in the baseline is an error."""
    _write_baseline(repo)
    assert plan_lint.main(["--root", str(repo), "--all"]) == 1
    out = capsys.readouterr().out
    assert "openspec/changes/legacy-change/tasks.md:5: error: task-field" in out
    assert "good-change" not in out


def test_grandfathered_change_only_warns(repo, capsys):
    """plan-artifact-lint.11: baselined change produces ::warning, exit 0."""
    _write_baseline(repo, "legacy-change")
    assert plan_lint.main(["--root", str(repo), "--all", "--github"]) == 0
    out = capsys.readouterr().out
    assert "::warning file=openspec/changes/legacy-change/tasks.md,line=5" in out
    assert "::error" not in out


def test_archive_is_not_linted(repo):
    findings, _ = plan_lint.lint_all(repo, _write_baseline(repo, "legacy-change"))
    assert not any("archive" in f.path for f in findings)


def test_stale_baseline_entries_warn(repo, capsys):
    """plan-artifact-lint.13: passing or missing entries warn without failing."""
    _write_baseline(repo, "legacy-change", "good-change", "gone-change")
    assert plan_lint.main(["--root", str(repo), "--all"]) == 0
    stale = [line for line in capsys.readouterr().out.splitlines() if "baseline-stale" in line]
    assert len(stale) == 2
    assert any("'good-change' now passes" in line for line in stale)
    assert any("'gone-change' is not an active change" in line for line in stale)
    assert all(": warning: " in line for line in stale)


def test_baseline_growth_is_rejected(repo, capsys):
    """plan-artifact-lint.12: an entry absent at --base-ref blocks."""
    _write_baseline(repo, "legacy-change")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    shutil.copytree(FIXTURES / "malformed", repo / "openspec" / "changes" / "new-change")
    _write_baseline(repo, "legacy-change", "new-change")
    assert plan_lint.main(["--root", str(repo), "--all", "--base-ref", "HEAD"]) == 1
    growth = [line for line in capsys.readouterr().out.splitlines() if "baseline-growth" in line]
    assert len(growth) == 1 and "'new-change'" in growth[0]
    assert "docs/enforcement/plan-lint-baseline.txt:3: error" in growth[0]


def test_shrinking_baseline_passes_growth_check(repo):
    _write_baseline(repo, "legacy-change", "gone-change")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _write_baseline(repo, "legacy-change")
    assert plan_lint.main(["--root", str(repo), "--all", "--base-ref", "HEAD"]) == 0


def test_baseline_absent_at_base_ref_skips_growth_check(repo, capsys):
    (repo / "README.md").write_text("x\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "before the linter")
    _write_baseline(repo, "legacy-change")
    assert plan_lint.main(["--root", str(repo), "--all", "--base-ref", "HEAD"]) == 0
    assert "growth check skipped" in capsys.readouterr().err


def test_unknown_base_ref_is_a_usage_error(repo):
    _write_baseline(repo, "legacy-change")
    _git(repo, "init", "-q")
    assert plan_lint.main(["--root", str(repo), "--all", "--base-ref", "no-such-ref"]) == 2
