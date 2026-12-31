"""Verified-head evidence survives autopilot bookkeeping, not code changes.

Answering Gate.MERGE writes ``loop-state.json``. Committing it moves the head
SHA, so the evidence patch-id must leave that file out, or cleanup would
refuse every autopilot merge. Any other change must still move it.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "merge-pull-requests" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from merge_evidence import (  # noqa: E402
    EvidenceUnavailable,
    bookkeeping_paths,
    check_evidence,
    diff_patch_id,
    head_evidence,
    strip_paths,
)

from verdict_binding import PinnedRevision  # noqa: E402

CHANGE = "demo-change"
CHANGE_DIR = f"openspec/changes/{CHANGE}"


def _rev(evidence: dict) -> PinnedRevision:
    """The live revision an evidence record's own head pins to."""
    return PinnedRevision(evidence["head_sha"], evidence["merge_base_sha"], evidence["patch_id"])


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True, capture_output=True, text=True,
    ).stdout


def _commit(repo: Path, files: dict[str, str], message: str) -> str:
    for name, content in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD").strip()


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    _commit(root, {"src/a.py": "x = 1\n"}, "base")
    _git(root, "checkout", "-q", "-b", "feature")
    _commit(root, {
        "src/a.py": "x = 2\n",
        f"{CHANGE_DIR}/tasks.md": "- [x] done\n",
        f"{CHANGE_DIR}/loop-state.json": '{"current_phase": "SUBMIT_PR"}\n',
    }, "feature")
    return root


# Scenario ID: skill-workflow.merge-evidence-bookkeeping-stable
def test_committing_only_bookkeeping_keeps_the_patch_id(repo: Path) -> None:
    before = head_evidence(repo, "main", "HEAD", CHANGE)
    _commit(repo, {
        f"{CHANGE_DIR}/loop-state.json": '{"current_phase": "DONE"}\n',
        f"{CHANGE_DIR}/dispatch-results/r1.json": "{}\n",
    }, "bookkeeping")
    after = head_evidence(repo, "main", "HEAD", CHANGE)

    assert after["head_sha"] != before["head_sha"]
    assert after["patch_id"] == before["patch_id"] is not None
    assert check_evidence(before, after["head_sha"], _rev(after))["currency"] == "rebased"


def test_a_code_edit_or_other_change_file_moves_the_patch_id(repo: Path) -> None:
    before = head_evidence(repo, "main", "HEAD", CHANGE)
    _commit(repo, {"src/a.py": "x = 3\n"}, "code")
    code = head_evidence(repo, "main", "HEAD", CHANGE)
    _commit(repo, {f"{CHANGE_DIR}/tasks.md": "- [ ] reopened\n"}, "tasks")
    tasks = head_evidence(repo, "main", "HEAD", CHANGE)

    assert len({before["patch_id"], code["patch_id"], tasks["patch_id"]}) == 3
    verdict = check_evidence(before, code["head_sha"], _rev(code))
    assert verdict["status"] == "mismatch"
    assert verdict["reason"] == (
        f"verified head mismatch: authorized {before['head_sha'][:7]} "
        f"(patch-id {before['patch_id'][:7]}), live {code['head_sha'][:7]} "
        f"(patch-id {code['patch_id'][:7]})"
    )


def test_live_diff_patch_id_matches_the_recorded_evidence(repo: Path) -> None:
    evidence = head_evidence(repo, "main", "HEAD", CHANGE)
    diff = _git(repo, "diff", "main...HEAD")

    assert "loop-state.json" in diff
    assert diff_patch_id(diff, CHANGE) == evidence["patch_id"]
    assert diff_patch_id(diff, None) != evidence["patch_id"]
    assert evidence["excluded"] == list(bookkeeping_paths(CHANGE))
    assert evidence["base"] == "main"


def test_unknown_base_raises_evidence_unavailable(repo: Path) -> None:
    with pytest.raises(EvidenceUnavailable, match="merge-base"):
        head_evidence(repo, "origin/nope", "HEAD", CHANGE)


def test_not_a_repository_raises_evidence_unavailable(tmp_path: Path) -> None:
    with pytest.raises(EvidenceUnavailable):
        head_evidence(tmp_path, "main", "HEAD", CHANGE)


def test_strip_paths_keeps_other_changes_with_similar_names() -> None:
    diff = (
        "diff --git a/openspec/changes/demo-change-2/loop-state.json "
        "b/openspec/changes/demo-change-2/loop-state.json\n+x\n"
        f"diff --git a/{CHANGE_DIR}/loop-state.json b/{CHANGE_DIR}/loop-state.json\n+y\n"
    )
    stripped = strip_paths(diff, bookkeeping_paths(CHANGE))
    assert "demo-change-2" in stripped
    assert "+y" not in stripped


def test_unbound_or_unpinnable_live_revision_is_a_mismatch() -> None:
    assert check_evidence(None, "a" * 40, None)["status"] == "mismatch"
    stored = {"head_sha": "a" * 40, "merge_base_sha": "9" * 40, "patch_id": "p" * 40}
    assert check_evidence(stored, "a" * 40, None)["currency"] == "current"
    verdict = check_evidence(stored, "b" * 40, None)
    assert verdict["status"] == "mismatch"
    assert verdict["reason"].endswith("(patch-id unknown)")


# Scenario ID: merge-pull-requests.legacy-record-never-rebased
def test_legacy_evidence_matches_an_unchanged_head_only() -> None:
    legacy = {"head_sha": "a" * 40, "patch_id": "p" * 40, "base": "main"}
    live = PinnedRevision("b" * 40, "9" * 40, "p" * 40)
    assert check_evidence(legacy, "a" * 40, None)["status"] == "match"
    verdict = check_evidence(legacy, "b" * 40, live)
    assert verdict["status"] == "mismatch"
    assert verdict["currency"] == "stale"


def test_a_revision_for_another_head_is_a_mismatch() -> None:
    stored = {"head_sha": "a" * 40, "merge_base_sha": "9" * 40, "patch_id": "p" * 40}
    other = PinnedRevision("c" * 40, "9" * 40, "p" * 40)
    assert check_evidence(stored, "b" * 40, other)["status"] == "mismatch"


def test_renaming_code_into_bookkeeping_moves_the_patch_id(repo: Path) -> None:
    # A rename that crosses the exclusion boundary removes a production path,
    # so it must stay in the evidence even though its destination is excluded.
    # The file must be unchanged from main, or git reports delete + add.
    _git(repo, "checkout", "-q", "main")
    _commit(repo, {"src/app.py": "".join(f"line {i}\n" for i in range(20))}, "app")
    _git(repo, "checkout", "-q", "feature")
    _git(repo, "merge", "-q", "--no-edit", "main")
    before = head_evidence(repo, "main", "HEAD", CHANGE)
    target = f"{CHANGE_DIR}/dispatch-results/app.py"
    (repo / target).parent.mkdir(parents=True, exist_ok=True)
    _git(repo, "mv", "src/app.py", target)
    _git(repo, "commit", "-q", "-m", "move code into bookkeeping")
    after = head_evidence(repo, "main", "HEAD", CHANGE)
    live = diff_patch_id(_git(repo, "diff", "main...HEAD"), CHANGE)

    assert after["patch_id"] != before["patch_id"]
    assert live == after["patch_id"]
    assert check_evidence(before, after["head_sha"], _rev(after))["status"] == "mismatch"


def test_strip_paths_drops_a_rename_only_when_both_sides_are_bookkeeping() -> None:
    inner = f"{CHANGE_DIR}/dispatch-results"
    diff = (
        f"diff --git a/{inner}/r1.json b/{inner}/r2.json\n"
        "similarity index 100%\n"
        f"rename from {inner}/r1.json\nrename to {inner}/r2.json\n"
        f"diff --git a/app.py b/{inner}/app.py\n"
        "similarity index 100%\n"
        f"rename from app.py\nrename to {inner}/app.py\n"
    )
    stripped = strip_paths(diff, bookkeeping_paths(CHANGE))
    assert "r1.json" not in stripped
    assert "rename from app.py" in stripped


# Scenario ID: merge-pull-requests.pinned-revision-names-its-head
def test_head_evidence_records_the_merge_base_and_the_pinned_patch_id(
    repo: Path, tmp_path: Path,
) -> None:
    from verdict_binding import pin_revision

    evidence = head_evidence(repo, "main", "HEAD", CHANGE)
    merge_base = _git(repo, "merge-base", "main", "HEAD").strip()
    assert evidence["merge_base_sha"] == merge_base

    # The same SHA pair pinned through a remote hashes the identical bytes.
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(origin)], check=True)
    _git(origin, "update-ref", "refs/pull/7/head", evidence["head_sha"])
    local = tmp_path / "local"
    subprocess.run(["git", "clone", "-q", str(origin), str(local)], check=True)
    revision = pin_revision(
        7, evidence["head_sha"], base_ref="main",
        exclude=bookkeeping_paths(CHANGE), repo=local,
    )
    assert revision is not None
    assert revision.merge_base_sha == evidence["merge_base_sha"]
    assert revision.patch_id == evidence["patch_id"]


def test_head_evidence_keys_only_grow_for_the_autopilot_caller(repo: Path) -> None:
    # skills/autopilot/scripts/autopilot.py reads these keys; they may only be added to.
    evidence = head_evidence(repo, "main", "HEAD", CHANGE)
    assert {"head_sha", "patch_id", "base", "bound_at", "excluded"} <= set(evidence)
    assert "merge_base_sha" in evidence
