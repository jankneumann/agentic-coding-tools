"""Vendor review summaries carry reviewer identity; the author's vendor is excluded.

Binding a verdict records who reviewed it, so each per-vendor summary must keep
the dispatcher's ``agent_id`` and ``model_used``. Independence starts at
dispatch: the PR author's vendor is excluded alongside the orchestrating
``claude_code`` lane.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

HEAD_A = "a" * 40
HEAD_B = "b" * 40

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "merge-pull-requests" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (["init", "-b", "main"], ["commit", "--allow-empty", "-m", "c1"]):
        subprocess.run(
            ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
            capture_output=True, text=True, check=True,
        )
    monkeypatch.chdir(repo)
    monkeypatch.setenv("MERGE_VENDOR_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    return repo


def _install_fake(monkeypatch: pytest.MonkeyPatch, results: list) -> dict:
    import vendor_review

    seen: dict = {}

    class FakeOrchestrator:
        adapters = {"fake": object()}

        @classmethod
        def from_coordinator(cls) -> "FakeOrchestrator":
            return cls()

        def discover_reviewers(self, exclude_vendor=None):
            seen["discover"] = exclude_vendor
            return [SimpleNamespace(available=True)]

        def dispatch_and_wait(self, *, exclude_vendor=None, **kwargs):
            seen["dispatch"] = exclude_vendor
            seen["prompt"] = kwargs.get("prompt")
            return results

    fake = ModuleType("review_dispatcher")
    fake.ReviewOrchestrator = FakeOrchestrator
    fake.ReviewResult = object
    monkeypatch.setitem(sys.modules, "review_dispatcher", fake)
    monkeypatch.setattr(vendor_review, "build_review_prompt", lambda *_a, **_k: "prompt")
    monkeypatch.setattr(vendor_review, "_read_head_sha", lambda _pr: HEAD_A, raising=False)
    return seen


def _result(vendor: str, agent_id: str, model: str | None, success: bool = True):
    return SimpleNamespace(
        vendor=vendor, agent_id=agent_id, success=success, model_used=model,
        elapsed_seconds=1.0, error=None if success else "boom",
        findings={"findings": []} if success else None,
    )


def test_summaries_keep_agent_id_and_model(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import vendor_review

    _install_fake(monkeypatch, [
        _result("codex", "codex-local", "gpt-5"),
        _result("gemini", "gemini-local", None, success=False),
    ])

    review = vendor_review.dispatch_vendor_reviews(5, {"changed_lines": 100})

    by_vendor = {s["vendor"]: s for s in review["vendors"]}
    assert by_vendor["codex"]["agent_id"] == "codex-local"
    assert by_vendor["codex"]["model_used"] == "gpt-5"
    assert by_vendor["gemini"]["agent_id"] == "gemini-local"


def test_without_author_vendor_only_claude_code_is_excluded(
    repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vendor_review

    seen = _install_fake(monkeypatch, [])
    vendor_review.dispatch_vendor_reviews(5, {"changed_lines": 100})

    assert set(seen["discover"]) == {"claude_code"}
    assert set(seen["dispatch"]) == {"claude_code"}


def test_author_vendor_is_excluded_alongside_claude_code(
    repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vendor_review

    seen = _install_fake(monkeypatch, [])
    vendor_review.dispatch_vendor_reviews(5, {"changed_lines": 100}, author_vendors=("codex",))

    assert set(seen["discover"]) == {"claude_code", "codex"}
    assert set(seen["dispatch"]) == {"claude_code", "codex"}


def test_every_author_vendor_is_excluded_alongside_claude_code(
    repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vendor_review

    seen = _install_fake(monkeypatch, [])
    vendor_review.dispatch_vendor_reviews(
        5, {"changed_lines": 100}, author_vendors=("codex", "gemini", None),
    )

    assert set(seen["discover"]) == {"claude_code", "codex", "gemini"}
    assert set(seen["dispatch"]) == {"claude_code", "codex", "gemini"}


# Scenario ID: merge-pull-requests.head-moved-during-review-blocks
def test_head_moved_during_dispatch_discards_the_review(
    repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vendor_review

    _install_fake(monkeypatch, [_result("codex", "codex-local", "gpt-5")])
    heads = iter([HEAD_A, HEAD_B])
    monkeypatch.setattr(vendor_review, "_read_head_sha", lambda _pr: next(heads))

    review = vendor_review.dispatch_vendor_reviews(5, {"changed_lines": 100})

    assert review["head_moved"] is True
    assert review["reviewed_head_sha"] == HEAD_A
    assert review["consensus"] is None
    assert "head moved during review" in review["error"]


def test_unchanged_head_returns_the_pre_dispatch_sha(
    repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vendor_review

    _install_fake(monkeypatch, [_result("codex", "codex-local", "gpt-5")])
    reads: list[int] = []
    monkeypatch.setattr(
        vendor_review, "_read_head_sha", lambda pr: reads.append(pr) or HEAD_A,
    )

    review = vendor_review.dispatch_vendor_reviews(5, {"changed_lines": 100})

    assert reads == [5, 5]
    assert review["head_moved"] is False
    assert review["reviewed_head_sha"] == HEAD_A
    assert review["consensus"] is not None


def test_unreadable_head_around_dispatch_is_treated_as_moved(
    repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vendor_review

    _install_fake(monkeypatch, [_result("codex", "codex-local", "gpt-5")])
    heads = iter([HEAD_A, None])
    monkeypatch.setattr(vendor_review, "_read_head_sha", lambda _pr: next(heads))

    review = vendor_review.dispatch_vendor_reviews(5, {"changed_lines": 100})

    assert review["head_moved"] is True
    assert review["consensus"] is None


# Scenario ID: merge-pull-requests.multi-trailer-commit-all-identities
def test_codex_session_on_a_claude_commit_is_excluded_from_dispatch(
    repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vendor_review
    from verdict_binding import author_identities, derive_author

    author = derive_author({"author": {"login": "jan"}, "commits": [{
        "oid": "c" * 40,
        "messageHeadline": "feat: x",
        "messageBody": (
            "Claude-Session: https://claude.ai/code/session_c\n"
            "Codex-Session: https://example.test/sessions/codex-9\n"
        ),
    }]})
    seen = _install_fake(monkeypatch, [])
    vendor_review.dispatch_vendor_reviews(
        5, {"changed_lines": 100},
        author_vendors=[identity["vendor"] for identity in author_identities(author)],
    )

    assert set(seen["dispatch"]) == {"claude_code", "codex"}
    assert set(seen["discover"]) == {"claude_code", "codex"}


# --- vendors review the pinned diff (D7) ------------------------------------

MERGE_BASE = "9" * 40
SIZE = {"changed_lines": 100, "changed_files": 1, "additions": 90, "deletions": 10,
        "files": ["a.py"]}


def _pinned(head: str = HEAD_A):
    from verdict_binding import PinnedRevision

    return PinnedRevision(head_sha=head, merge_base_sha=MERGE_BASE, patch_id="1" * 40)


# Scenario ID: merge-pull-requests.vendor-prompt-pinned-diff
def test_pinned_revision_prompt_names_the_exact_diff(
    repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vendor_review

    real_prompt = vendor_review.build_review_prompt
    seen = _install_fake(monkeypatch, [])
    monkeypatch.setattr(vendor_review, "build_review_prompt", real_prompt)
    monkeypatch.setattr(vendor_review, "_read_head_sha", lambda _pr: HEAD_B)

    review = vendor_review.dispatch_vendor_reviews(
        5, SIZE, revision=_pinned(),
    )

    assert f"git diff {MERGE_BASE} {HEAD_A}" in seen["prompt"]
    assert "gh pr diff" not in seen["prompt"]
    # The endpoint guard still runs: the live head moved off the pinned one.
    assert review["reviewed_head_sha"] == HEAD_A
    assert review["head_moved"] is True


def test_without_a_revision_the_prompt_is_unchanged(
    repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vendor_review

    real_prompt = vendor_review.build_review_prompt
    seen = _install_fake(monkeypatch, [])
    monkeypatch.setattr(vendor_review, "build_review_prompt", real_prompt)
    size = SIZE

    vendor_review.dispatch_vendor_reviews(5, size)

    assert seen["prompt"] == real_prompt(5, size)
    assert "Use `gh pr diff 5` to read the actual diff" in seen["prompt"]


def test_pinned_review_of_an_unmoved_head_keeps_its_consensus(
    repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vendor_review

    _install_fake(monkeypatch, [_result("codex", "codex-local", "gpt-5")])
    monkeypatch.setattr(vendor_review, "_read_head_sha", lambda _pr: HEAD_A)

    review = vendor_review.dispatch_vendor_reviews(
        5, {"changed_lines": 100}, revision=_pinned(),
    )

    assert review["head_moved"] is False
    assert review["reviewed_head_sha"] == HEAD_A
    assert review["consensus"] is not None


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        capture_output=True, text=True, check=True,
    ).stdout.strip()


def test_pinned_size_and_file_list_come_from_the_same_pair(
    repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import vendor_review
    from verdict_binding import PinnedRevision

    base = _git(repo, "rev-parse", "HEAD")
    (repo / "a.py").write_text("one\ntwo\nthree\n")
    (repo / "b.py").write_text("x\n")
    _git(repo, "add", "a.py", "b.py")
    _git(repo, "commit", "-q", "-m", "pinned")
    pinned = _git(repo, "rev-parse", "HEAD")
    (repo / "c.py").write_text("later push\n")
    _git(repo, "add", "c.py")
    _git(repo, "commit", "-q", "-m", "pushed after the pin")

    calls: list[list[str]] = []

    def gh(args, **_kwargs):
        calls.append(list(args))
        if "--name-only" in args or args[:2] == ["pr", "diff"]:
            raise AssertionError("the pinned size must not read gh pr diff")
        return '{"title": "T", "body": "B", "additions": 999, "deletions": 999}'

    monkeypatch.setattr(vendor_review, "run_gh", gh)
    size = vendor_review.compute_pr_size(
        5, revision=PinnedRevision(head_sha=pinned, merge_base_sha=base, patch_id=None),
    )

    assert size["files"] == ["a.py", "b.py"]
    assert size["changed_files"] == 2
    assert (size["additions"], size["deletions"], size["changed_lines"]) == (4, 0, 4)
    assert (size["title"], size["body"]) == ("T", "B")
