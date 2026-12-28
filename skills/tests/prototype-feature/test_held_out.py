"""Held-out check set: sealed before dispatch, scored after every variant.

Spec: skill-workflow "Held-Out Check Set Scored After Variants Finish"
(design D2). Synthetic checks, synthetic runner, tmp directories only.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SKILL_SCRIPTS = Path(__file__).resolve().parents[2] / "prototype-feature" / "scripts"
if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

from held_out import (  # noqa: E402
    HeldOutCheck,
    HeldOutError,
    HeldOutLeak,
    HeldOutOrderError,
    HeldOutTampered,
    assert_source_outside_repo,
    held_out_record,
    load_checks,
    score_held_out,
    seal_check_set,
    verify_unseen,
)

CHECKS = [
    HeldOutCheck("h1", "widget endpoint answers", ("python", "-c", "print('widget-ok')")),
    HeldOutCheck("h2", "frobnicate retries thrice", ("python", "-m", "frob_check")),
]


@pytest.fixture()
def layout(tmp_path: Path) -> dict:
    wts = {v: tmp_path / "worktrees" / v for v in ("v1", "v2", "v3")}
    for p in wts.values():
        p.mkdir(parents=True)
    holdout = tmp_path / "gitdir" / "prototype-holdout" / "add-foo"
    return {"worktrees": wts, "holdout": holdout}


class TestSeal:
    def test_seal_records_digest_time_and_ids(self, layout: dict) -> None:
        sealed = seal_check_set(CHECKS, layout["holdout"])
        assert sealed.path.parent == layout["holdout"]
        assert len(sealed.sha256) == 64
        assert sealed.sealed_at.endswith("Z")
        assert sealed.check_ids == ("h1", "h2")
        assert sealed.count == 2
        assert json.loads(sealed.path.read_text())[0]["command"] == ["python", "-c", "print('widget-ok')"]

    def test_empty_set_refused(self, layout: dict) -> None:
        with pytest.raises(HeldOutError, match="empty"):
            seal_check_set([], layout["holdout"])

    def test_duplicate_ids_refused(self, layout: dict) -> None:
        with pytest.raises(HeldOutError, match="duplicate"):
            seal_check_set([CHECKS[0], CHECKS[0]], layout["holdout"])

    def test_shell_string_command_refused(self, tmp_path: Path) -> None:
        f = tmp_path / "checks.json"
        f.write_text(json.dumps([{"id": "h1", "description": "d", "command": "make test; rm x"}]))
        with pytest.raises(HeldOutError, match="argv"):
            load_checks(f)

    def test_load_checks_round_trip(self, tmp_path: Path) -> None:
        f = tmp_path / "in.json"
        f.write_text(json.dumps([c.to_dict() for c in CHECKS]))
        assert load_checks(f) == CHECKS


class TestVerifyUnseen:
    def test_clean_prompts_pass(self, layout: dict) -> None:
        sealed = seal_check_set(CHECKS, layout["holdout"])
        verify_unseen(sealed, {"v1": "Build a small widget service."}, layout["worktrees"].values())

    @pytest.mark.parametrize(
        "leak",
        [
            "make sure h2 passes",
            "frobnicate retries thrice",
            "python -m frob_check",
            "see {holdout}",
        ],
    )
    def test_prompt_revealing_a_check_is_refused(self, layout: dict, leak: str) -> None:
        sealed = seal_check_set(CHECKS, layout["holdout"])
        text = leak.format(holdout=layout["holdout"])
        with pytest.raises(HeldOutLeak):
            verify_unseen(sealed, {"v2": f"Build it. {text}"}, layout["worktrees"].values())

    def test_holdout_inside_a_worktree_is_refused(self, layout: dict) -> None:
        inside = layout["worktrees"]["v1"] / ".holdout"
        sealed = seal_check_set(CHECKS, inside)
        with pytest.raises(HeldOutLeak, match="inside worktree"):
            verify_unseen(sealed, {"v1": "clean"}, layout["worktrees"].values())


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", "-C", str(cwd), *args],
        check=True, capture_output=True,
    )


@pytest.fixture()
def repo(tmp_path: Path) -> dict:
    """A repo with a tracked checks file and one linked variant worktree."""
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    (root / "checks").mkdir()
    tracked = root / "checks" / "held.json"
    tracked.write_text(json.dumps([c.to_dict() for c in CHECKS]))
    _git(root, "add", "checks/held.json")
    _git(root, "commit", "-q", "-m", "base")
    variant = tmp_path / "variant-v1"
    _git(root, "worktree", "add", "-q", "-b", "prototype/add-foo/v1", str(variant))
    outside = tmp_path / "outside" / "held.json"
    outside.parent.mkdir()
    outside.write_text(tracked.read_text())
    return {"root": root, "tracked": tracked, "variant": variant, "outside": outside}


class TestHeldOutSource:
    def test_tracked_file_is_refused_because_variants_see_it(self, repo: dict) -> None:
        # The tracked file is already checked out in the variant worktree.
        assert (repo["variant"] / "checks" / "held.json").is_file()
        with pytest.raises(HeldOutLeak, match="outside the repository"):
            assert_source_outside_repo(repo["tracked"], repo["root"])

    def test_file_in_a_linked_worktree_is_refused(self, repo: dict) -> None:
        with pytest.raises(HeldOutLeak):
            assert_source_outside_repo(repo["variant"] / "checks" / "held.json", repo["root"])
        # Same answer when the orchestrator runs from inside a worktree.
        with pytest.raises(HeldOutLeak):
            assert_source_outside_repo(repo["tracked"], repo["variant"])

    def test_untracked_file_inside_the_repo_is_refused(self, repo: dict) -> None:
        loose = repo["root"] / "loose.json"
        loose.write_text("[]")
        with pytest.raises(HeldOutLeak):
            assert_source_outside_repo(loose, repo["root"])

    def test_symlink_in_the_repo_to_an_outside_file_is_refused(self, repo: dict) -> None:
        link = repo["root"] / "held-link.json"
        link.symlink_to(repo["outside"])
        with pytest.raises(HeldOutLeak):
            assert_source_outside_repo(link, repo["root"])

    def test_file_outside_the_repo_is_accepted(self, repo: dict) -> None:
        assert_source_outside_repo(repo["outside"], repo["root"])
        assert_source_outside_repo(repo["outside"], repo["variant"])

    def test_skill_step_3a_checks_the_source_before_sealing(self) -> None:
        text = (SKILL_SCRIPTS.parent / "SKILL.md").read_text()
        step = text[text.index("### 3a. "):text.index("\n### 4. ")]
        assert step.index("assert_source_outside_repo(") < step.index("seal_check_set(\n")


class TestScore:
    def test_scoring_while_a_variant_runs_is_refused(self, layout: dict) -> None:
        sealed = seal_check_set(CHECKS, layout["holdout"])
        calls: list = []
        with pytest.raises(HeldOutOrderError, match="v2"):
            score_held_out(
                sealed,
                {"v1": "finished", "v2": "running", "v3": "failed"},
                layout["worktrees"],
                runner=lambda argv, cwd: calls.append(argv) or 0,
            )
        assert calls == []

    def test_results_per_variant(self, layout: dict) -> None:
        sealed = seal_check_set(CHECKS, layout["holdout"])
        calls: list[tuple] = []

        def runner(argv, cwd: Path) -> int:
            calls.append((tuple(argv), cwd.name))
            # v1 passes everything; v2 fails h2.
            return 1 if (cwd.name == "v2" and "frob_check" in argv) else 0

        scored = score_held_out(
            sealed,
            {"v1": "finished", "v2": "finished", "v3": "failed"},
            layout["worktrees"],
            runner=runner,
        )
        assert scored["results"] == {
            "v1": {"passed": 2, "total": 2, "failed": []},
            "v2": {"passed": 1, "total": 2, "failed": ["h2"]},
            "v3": {"passed": 0, "total": 2, "failed": ["h1", "h2"]},
        }
        # The failed variant ran nothing; each finished variant ran in its own tree.
        assert {wt for _, wt in calls} == {"v1", "v2"}
        assert len(calls) == 4
        rec = held_out_record(sealed, scored)
        assert rec["check_ids"] == ["h1", "h2"] and rec["sha256"] == sealed.sha256

    def test_tampered_set_is_refused(self, layout: dict) -> None:
        sealed = seal_check_set(CHECKS, layout["holdout"])
        sealed.path.write_text(sealed.path.read_text().replace("thrice", "twice"))
        with pytest.raises(HeldOutTampered):
            score_held_out(sealed, {"v1": "finished"}, layout["worktrees"], runner=lambda a, c: 0)

    def test_default_runner_runs_without_shell(self, layout: dict) -> None:
        checks = [
            HeldOutCheck("ok", "exits zero", (sys.executable, "-c", "raise SystemExit(0)")),
            HeldOutCheck("bad", "exits one", (sys.executable, "-c", "raise SystemExit(1)")),
        ]
        sealed = seal_check_set(checks, layout["holdout"])
        scored = score_held_out(sealed, {"v1": "finished"}, layout["worktrees"])
        assert scored["results"]["v1"] == {"passed": 1, "total": 2, "failed": ["bad"]}
