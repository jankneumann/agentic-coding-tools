"""A pinned revision names one head and the patch-id of exactly that head.

Every reader of "the PR" used to sample ``gh pr diff`` at its own moment, so
a binding could pair head ``A`` with head ``B``'s patch-id. ``pin_revision``
resolves the PR once, by SHA, from objects fetched into the local store.
These tests run it against a throwaway bare "origin" that publishes
``refs/pull/<n>/head`` the way GitHub does.
"""

from __future__ import annotations

import dataclasses
import subprocess
from pathlib import Path

import pytest

import verdict_binding
from verdict_binding import (
    PinnedRevision,
    patch_id_from_diff,
    pin_ref,
    pin_revision,
    strip_paths,
)

PR = 7
CHANGE_DIR = "openspec/changes/demo"
EXCLUDE = (f"{CHANGE_DIR}/loop-state.json", f"{CHANGE_DIR}/dispatch-results/")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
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


class Remote:
    """A bare origin, an author clone that pushes PR heads, and a local clone."""

    def __init__(self, root: Path) -> None:
        self.origin = root / "origin.git"
        self.author = root / "author"
        self.local = root / "local"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.author)], check=True,
                       capture_output=True)
        _git(self.author, "checkout", "-q", "-b", "main")
        self.base = _commit(self.author, {"src/a.py": "x = 1\n"}, "base")
        _git(self.author, "push", "-q", "origin", "main")
        # The local clone predates the PR: it holds none of the PR's objects.
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.local)], check=True,
                       capture_output=True)

    def publish(self, pr: int, files: dict[str, str], message: str, *, start: str = "main") -> str:
        _git(self.author, "checkout", "-q", "--detach", start)
        sha = _commit(self.author, files, message)
        _git(self.author, "push", "-q", "--force", "origin", f"{sha}:refs/pull/{pr}/head")
        return sha

    def diff_patch_id(self, base: str, head: str, exclude: tuple[str, ...] = ()) -> str | None:
        return patch_id_from_diff(strip_paths(_git(self.author, "diff", base, head), exclude))


@pytest.fixture()
def remote(tmp_path: Path) -> Remote:
    return Remote(tmp_path)


# Scenario ID: merge-pull-requests.pinned-revision-names-its-head
def test_revision_describes_the_requested_head_after_the_pr_moves(remote: Remote) -> None:
    head_a = remote.publish(PR, {"src/a.py": "x = 2\n"}, "A")
    head_b = remote.publish(PR, {"src/a.py": "x = 3\n"}, "B", start=head_a)

    revision = pin_revision(PR, head_a, base_ref="main", repo=remote.local)

    assert isinstance(revision, PinnedRevision)
    assert revision.head_sha == head_a
    assert revision.merge_base_sha == remote.base
    assert revision.patch_id == remote.diff_patch_id(remote.base, head_a)
    assert revision.patch_id != remote.diff_patch_id(remote.base, head_b)
    # The fetched objects stay reachable under the private pin namespace.
    assert _git(remote.local, "rev-parse", pin_ref(PR)).strip() == head_b


def test_pinned_revision_is_frozen(remote: Remote) -> None:
    head = remote.publish(PR, {"src/a.py": "x = 2\n"}, "A")
    revision = pin_revision(PR, head, base_ref="main", repo=remote.local)
    assert revision is not None
    with pytest.raises(dataclasses.FrozenInstanceError):
        revision.patch_id = "x"  # type: ignore[misc]


# Scenario ID: merge-pull-requests.pinned-revision-fails-closed
def test_fetch_failure_returns_none(remote: Remote) -> None:
    head = remote.publish(PR, {"src/a.py": "x = 2\n"}, "A")
    assert pin_revision(PR, head, base_ref="no-such-base", repo=remote.local) is None
    assert pin_revision(PR + 1, head, base_ref="main", repo=remote.local) is None


def test_head_absent_after_fetch_returns_none(remote: Remote) -> None:
    remote.publish(PR, {"src/a.py": "x = 2\n"}, "A")
    # Force-pushed away before it was ever fetched: the object never arrives.
    _git(remote.author, "checkout", "-q", "--detach", "main")
    orphaned = _commit(remote.author, {"src/a.py": "x = 9\n"}, "never pushed")
    assert pin_revision(PR, orphaned, base_ref="main", repo=remote.local) is None


def test_missing_merge_base_returns_none(remote: Remote) -> None:
    _git(remote.author, "checkout", "-q", "--orphan", "unrelated")
    _git(remote.author, "rm", "-rq", "--cached", ".")
    orphan = _commit(remote.author, {"other.txt": "no shared history\n"}, "orphan")
    _git(remote.author, "push", "-q", "origin", f"{orphan}:refs/pull/{PR}/head")
    assert pin_revision(PR, orphan, base_ref="main", repo=remote.local) is None


@pytest.mark.parametrize("head", ["", "abc", "z" * 40, None])
def test_malformed_head_returns_none_without_running_git(head) -> None:
    def explode(*_args):
        raise AssertionError("git must not run for a malformed head")

    assert pin_revision(PR, head, base_ref="main", git=explode) is None


def test_git_error_at_any_step_returns_none(remote: Remote) -> None:
    head = remote.publish(PR, {"src/a.py": "x = 2\n"}, "A")
    for failing in ("fetch", "cat-file", "merge-base", "diff"):
        def flaky(repo, *args, failing=failing):
            if args[0] == failing:
                raise subprocess.CalledProcessError(1, ["git", *args])
            return verdict_binding._git(repo, *args)

        assert pin_revision(PR, head, base_ref="main", repo=remote.local, git=flaky) is None, failing


def test_empty_diff_has_no_patch_id(remote: Remote) -> None:
    _git(remote.author, "push", "-q", "origin", f"{remote.base}:refs/pull/{PR}/head")
    revision = pin_revision(PR, remote.base, base_ref="main", repo=remote.local)
    assert revision is not None
    assert revision.head_sha == remote.base
    assert revision.patch_id is None


def test_exclude_strips_bookkeeping_paths(remote: Remote) -> None:
    head = remote.publish(PR, {
        "src/a.py": "x = 2\n",
        f"{CHANGE_DIR}/loop-state.json": "{}\n",
        f"{CHANGE_DIR}/dispatch-results/r.json": "{}\n",
    }, "A")
    stripped = pin_revision(PR, head, base_ref="main", exclude=EXCLUDE, repo=remote.local)
    raw = pin_revision(PR, head, base_ref="main", repo=remote.local)

    assert stripped is not None and raw is not None
    assert stripped.patch_id != raw.patch_id
    assert stripped.patch_id == remote.diff_patch_id(remote.base, head, EXCLUDE)


# Scenario ID: merge-pull-requests.pinned-revision-no-checkout
def test_git_argv_is_fetch_lookup_merge_base_and_diff_only(remote: Remote) -> None:
    head = remote.publish(PR, {"src/a.py": "x = 2\n"}, "A")
    calls: list[tuple[str, ...]] = []

    def recording(repo, *args):
        calls.append(args)
        return verdict_binding._git(repo, *args)

    assert pin_revision(PR, head, base_ref="main", repo=remote.local, git=recording) is not None
    assert [call[0] for call in calls] == ["fetch", "cat-file", "merge-base", "diff"]
    flat = [arg for call in calls for arg in call]
    for forbidden in ("checkout", "commit", "push", "switch", "reset"):
        assert forbidden not in flat
    # The PR head is fetched into the private namespace, never a local branch.
    assert not any("refs/heads/" in arg and f"refs/pull/{PR}" in arg for arg in flat)
    assert not any(arg.endswith(":refs/heads/main") for arg in flat)
    assert _git(remote.local, "branch", "--list").split() == ["*", "main"]
