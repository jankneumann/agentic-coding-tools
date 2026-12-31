"""Verdict binding: what a stored review covered, and who wrote the code.

A vendor verdict used to carry neither the head it reviewed nor the PR
author, so execution could not tell a current verdict from one taken before
a later push, nor a self-review from an independent one. These tests pin the
pure binding helpers; the patch-id tests use a real throwaway repository
because the ``rebased`` path rests entirely on git's own ``patch-id``.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from verdict_binding import (
    POLICY_WAIVABLE_REASONS,
    bind,
    derive_author,
    family_of,
    PinnedRevision,
    _pinned_patch_id,
    independence_violation,
    patch_id_from_diff,
    stale_reason,
    validate_binding,
    verdict_currency,
)

SHA_A = "a" * 40
SHA_B = "b" * 40
PID_1 = "1" * 40
PID_2 = "2" * 40
MB = "9" * 40


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=test", "-c", "user.email=test@test", *args],
        capture_output=True, text=True, check=True,
    )
    return result.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """main with one file; ``feature`` adds a hunk far from main's later edit."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    (repo / "base.txt").write_text("".join(f"line {i}\n" for i in range(1, 41)))
    _git(repo, "add", "base.txt")
    _git(repo, "commit", "-m", "base")
    _git(repo, "checkout", "-b", "feature")
    (repo / "feature.txt").write_text("feature one\n")
    _git(repo, "add", "feature.txt")
    _git(repo, "commit", "-m", "feature")
    return repo


def _move_main(repo: Path) -> None:
    _git(repo, "checkout", "main")
    lines = (repo / "base.txt").read_text().splitlines(keepends=True)
    lines[0] = "line 1 changed on main\n"
    (repo / "base.txt").write_text("".join(lines))
    _git(repo, "commit", "-am", "main moves")
    _git(repo, "checkout", "feature")


def _revision(repo: Path, base: str, head: str) -> PinnedRevision:
    head_sha = _git(repo, "rev-parse", head)
    merge_base = _git(repo, "merge-base", base, head_sha)
    return PinnedRevision(head_sha, merge_base, _pinned_patch_id(repo, merge_base, head_sha))


def _live(head: str = SHA_B, pid: str | None = PID_1) -> PinnedRevision:
    return PinnedRevision(head_sha=head, merge_base_sha=MB, patch_id=pid)


def _binding(**overrides) -> dict:
    binding = {
        "head_sha": SHA_A,
        "merge_base_sha": MB,
        "patch_id": PID_1,
        "reviewers": [{"vendor": "codex", "family": "openai", "model": "gpt-5", "agent_id": "codex-local"}],
        "author": {"login": "bot", "vendor": "claude_code", "session_id": "session_1"},
        "same_family": False,
        "bound_at": "2026-10-23T12:00:00Z",
    }
    binding.update(overrides)
    return binding


# --- currency (1.1) --------------------------------------------------------


def test_unchanged_head_is_current() -> None:
    assert verdict_currency(_binding(), SHA_A, None) == "current"


# Scenario ID: merge-pull-requests.verdict-rebased
def test_rebase_with_identical_diff_is_rebased(repo: Path) -> None:
    before = _revision(repo, "main", "feature")
    _move_main(repo)
    _git(repo, "rebase", "main")
    after = _revision(repo, "main", "feature")

    assert before.head_sha != after.head_sha
    assert before.patch_id is not None and before.patch_id == after.patch_id
    binding = bind({}, revision=before, author=None)["binding"]
    assert verdict_currency(binding, after.head_sha, after) == "rebased"


# Scenario ID: merge-pull-requests.verdict-stale
def test_changed_diff_is_stale(repo: Path) -> None:
    before = _revision(repo, "main", "feature")
    (repo / "feature.txt").write_text("feature one\nfeature two\n")
    _git(repo, "commit", "-am", "more feature")
    after = _revision(repo, "main", "feature")

    assert before.patch_id != after.patch_id
    binding = bind({}, revision=before, author=None)["binding"]
    assert verdict_currency(binding, after.head_sha, after) == "stale"
    reason = stale_reason(binding, after.head_sha)
    assert reason == f"stale verdict: reviewed {before.head_sha[:7]}, live {after.head_sha[:7]}"


def test_patch_id_from_diff_matches_the_pinned_patch_id(repo: Path) -> None:
    diff = _git(repo, "diff", "main...feature") + "\n"
    assert patch_id_from_diff(diff) == _revision(repo, "main", "feature").patch_id


def test_empty_diff_has_no_patch_id() -> None:
    assert patch_id_from_diff("") is None
    assert patch_id_from_diff("   \n") is None


@pytest.mark.parametrize(
    ("stored", "live"),
    [(None, PID_1), (PID_1, None), (None, None)],
)
def test_uncomputable_patch_id_is_stale(stored: str | None, live: str | None) -> None:
    assert verdict_currency(_binding(patch_id=stored), SHA_B, _live(pid=live)) == "stale"


def test_different_patch_ids_are_stale() -> None:
    assert verdict_currency(_binding(), SHA_B, _live(pid=PID_2)) == "stale"


# Scenario ID: merge-pull-requests.verdict-unbound-stale
@pytest.mark.parametrize("binding", [None, {}, {"head_sha": None}, {"head_sha": ""}, "x"])
def test_missing_binding_is_stale(binding) -> None:
    assert verdict_currency(binding, SHA_A, _live(head=SHA_A)) == "stale"


# Scenario ID: merge-pull-requests.live-revision-for-other-head-stale
def test_live_revision_for_another_head_is_never_rebased() -> None:
    # Same patch-id, but the revision describes SHA_A while the live head is SHA_B.
    assert verdict_currency(_binding(head_sha="c" * 40), SHA_B, _live(head=SHA_A)) == "stale"


def test_no_live_revision_on_a_moved_head_is_stale() -> None:
    assert verdict_currency(_binding(), SHA_B, None) == "stale"


# Scenario ID: merge-pull-requests.legacy-record-never-rebased
def test_legacy_binding_is_current_or_stale_never_rebased() -> None:
    legacy = _binding()
    del legacy["merge_base_sha"]
    assert verdict_currency(legacy, SHA_A, None) == "current"
    assert verdict_currency(legacy, SHA_B, _live(pid=PID_1)) == "stale"


@pytest.mark.parametrize("revision", [None, "c" * 40, {"head_sha": SHA_A}, ("a", "b", "c")])
def test_bind_rejects_anything_but_a_pinned_revision(revision) -> None:
    with pytest.raises(TypeError):
        bind({}, revision=revision, author=None)


def test_validate_binding_checks_an_optional_merge_base_sha() -> None:
    assert validate_binding(_binding()) == []
    legacy = _binding()
    del legacy["merge_base_sha"]
    assert validate_binding(legacy) == []
    for bad in ("nope", "A" * 40, None, 7):
        errors = validate_binding(_binding(merge_base_sha=bad))
        assert any("merge_base_sha" in error for error in errors), bad


def test_stale_reason_names_unbound_verdict() -> None:
    assert stale_reason(None, SHA_B) == f"stale verdict: reviewed unbound, live {SHA_B[:7]}"


# --- independence and family (1.2) ----------------------------------------


def test_self_review_is_rejected() -> None:
    binding = _binding(
        reviewers=[{"vendor": "codex", "family": "openai", "model": "gpt-5", "agent_id": "s-9"}],
        author={"login": "bot", "vendor": "codex", "session_id": "s-9"},
    )
    reason = independence_violation(binding)
    assert reason is not None and "self-review" in reason


def test_same_vendor_with_unknown_author_session_is_rejected() -> None:
    binding = _binding(
        reviewers=[{"vendor": "codex", "family": "openai", "model": "gpt-5", "agent_id": "codex-local"}],
        author={"login": "bot", "vendor": "codex", "session_id": None},
    )
    reason = independence_violation(binding)
    assert reason is not None and "cannot be shown" in reason


def test_same_vendor_with_different_session_is_independent() -> None:
    binding = _binding(
        reviewers=[{"vendor": "codex", "family": "openai", "model": "gpt-5", "agent_id": "codex-local"}],
        author={"login": "bot", "vendor": "codex", "session_id": "s-1"},
    )
    assert independence_violation(binding) is None


def test_human_author_is_independent_of_every_reviewer() -> None:
    binding = _binding(author={"login": "alice", "vendor": None, "session_id": None})
    assert independence_violation(binding) is None


def test_same_family_reviewer_is_accepted_and_recorded() -> None:
    review = {
        "eligibility": {"eligible": True, "reason": "needs_review"},
        "dispatched": True,
        "vendors": [{"vendor": "codex", "success": True, "model_used": "claude-opus", "agent_id": "codex-x"}],
    }
    author = {"login": "bot", "vendor": "claude_code", "session_id": "s-1"}
    bound = bind(review, revision=_live(head=SHA_A), author=author, now="2026-10-23T12:00:00Z")
    binding = bound["binding"]
    assert binding["same_family"] is True
    assert independence_violation(binding) is None


def test_bind_keeps_review_and_records_successful_reviewers_only() -> None:
    review = {
        "eligibility": {"eligible": True, "reason": "needs_review"},
        "dispatched": True,
        "vendors": [
            {"vendor": "codex", "success": True, "model_used": "gpt-5", "agent_id": "codex-local"},
            {"vendor": "gemini", "success": False, "model_used": None, "agent_id": "gemini-local"},
        ],
        "consensus": {"summary": {"blocking_count": 0}},
    }
    bound = bind(review, revision=_live(head=SHA_A, pid=None), author=None, now="2026-10-23T12:00:00Z")
    assert bound is not review
    assert "binding" not in review
    assert bound["consensus"] == review["consensus"]
    binding = bound["binding"]
    assert binding["reviewers"] == [
        {"vendor": "codex", "family": "openai", "model": "gpt-5", "agent_id": "codex-local"},
    ]
    assert binding["author"] == {"login": None, "vendor": None, "session_id": None}
    assert binding["same_family"] is None
    assert binding["head_sha"] == SHA_A and binding["patch_id"] is None
    assert binding["merge_base_sha"] == MB
    assert binding["bound_at"] == "2026-10-23T12:00:00Z"
    assert validate_binding(binding) == []


def test_validate_binding_reports_missing_fields() -> None:
    errors = validate_binding({"head_sha": "nope"})
    assert any("head_sha" in error for error in errors)
    assert any("reviewers" in error for error in errors)
    assert validate_binding(None) == ["binding is not an object"]


@pytest.mark.parametrize(
    ("vendor", "model", "family"),
    [
        (None, "claude-opus", "anthropic"),
        ("codex", "claude-sonnet", "anthropic"),
        (None, "gpt-5", "openai"),
        (None, "o3-mini", "openai"),
        (None, "gemini-2.5-pro", "google"),
        (None, "grok-4", "xai"),
        ("claude_code", None, "anthropic"),
        ("codex", None, "openai"),
        ("antigravity", None, "google"),
        ("gemini", "unknown-model", "google"),
        ("grok", None, "xai"),
        ("pi", None, None),
        (None, None, None),
    ],
)
def test_family_of(vendor, model, family) -> None:
    assert family_of(vendor=vendor, model=model) == family


# --- author derivation (1.2) ----------------------------------------------


def _commit(body: str, oid: str = "c" * 40) -> dict:
    return {"oid": oid, "messageHeadline": "feat: x", "messageBody": body}


def test_derive_author_from_claude_trailers() -> None:
    body = (
        "Details.\n\n"
        "Co-Authored-By: Claude <noreply@anthropic.com>\n"
        "Claude-Session: https://claude.ai/code/session_abc123\n"
    )
    author = derive_author({"author": {"login": "jan"}, "commits": [_commit(body)]})
    assert author == {
        "login": "jan", "vendor": "claude_code", "session_id": "session_abc123",
        "authors": [{"vendor": "claude_code", "session_id": "session_abc123"}],
    }


def test_derive_author_from_generic_session_trailer() -> None:
    body = "Codex-Session: https://example.test/sessions/xyz/\n"
    author = derive_author({"author": {"login": "bot"}, "commits": [_commit(body)]})
    assert author == {
        "login": "bot", "vendor": "codex", "session_id": "xyz",
        "authors": [{"vendor": "codex", "session_id": "xyz"}],
    }


def test_derive_author_for_human_pr_is_all_null_vendor() -> None:
    author = derive_author({"author": {"login": "alice"}, "commits": [_commit("Plain message.")]})
    assert author == {"login": "alice", "vendor": None, "session_id": None, "authors": []}


def test_derive_author_latest_session_wins() -> None:
    older = _commit("Claude-Session: https://claude.ai/code/session_old\n", oid="1" * 40)
    newer = _commit("Claude-Session: https://claude.ai/code/session_new\n", oid="2" * 40)
    author = derive_author({"author": {"login": "jan"}, "commits": [older, newer, _commit("fixup")]})
    assert author["session_id"] == "session_new"
    assert author["vendor"] == "claude_code"


def test_derive_author_tolerates_missing_fields() -> None:
    assert derive_author({}) == {
        "login": None, "vendor": None, "session_id": None, "authors": [],
    }


def test_policy_waivable_reasons_are_closed() -> None:
    assert POLICY_WAIVABLE_REASONS == frozenset({
        "skip_origin", "small_pr", "has_approval", "low_risk_judged", "automation_cheap_path",
    })


# --- every commit's author counts (merge-pull-requests.earlier-commit-author-rejected)


def test_derive_author_lists_every_commit_identity_once() -> None:
    older = _commit("Codex-Session: https://example.test/sessions/codex-1\n", oid="1" * 40)
    newer = _commit("Claude-Session: https://claude.ai/code/session_new\n", oid="2" * 40)
    again = _commit("Codex-Session: https://example.test/sessions/codex-1\n", oid="3" * 40)
    author = derive_author({"author": {"login": "jan"}, "commits": [older, newer, again]})
    assert author["vendor"] == "codex" and author["session_id"] == "codex-1"
    assert author["authors"] == [
        {"vendor": "codex", "session_id": "codex-1"},
        {"vendor": "claude_code", "session_id": "session_new"},
    ]


def test_bind_records_every_author_identity() -> None:
    review = {"vendors": [{"vendor": "codex", "success": True, "agent_id": "codex-1"}]}
    author = {
        "login": "jan", "vendor": "claude_code", "session_id": "s-2",
        "authors": [
            {"vendor": "codex", "session_id": "codex-1"},
            {"vendor": "claude_code", "session_id": "s-2"},
        ],
    }
    binding = bind(review, revision=_live(head=SHA_A, pid=None), author=author)["binding"]
    assert binding["author"] == {"login": "jan", "vendor": "claude_code", "session_id": "s-2"}
    assert binding["authors"] == author["authors"]
    assert validate_binding(binding) == []


def test_bind_without_authors_falls_back_to_the_single_author() -> None:
    review = {"vendors": [{"vendor": "codex", "success": True, "agent_id": "x"}]}
    author = {"login": "jan", "vendor": "claude_code", "session_id": "s-2"}
    binding = bind(review, revision=_live(head=SHA_A, pid=None), author=author)["binding"]
    assert binding["authors"] == [{"vendor": "claude_code", "session_id": "s-2"}]


def test_reviewer_that_authored_an_earlier_commit_is_rejected() -> None:
    binding = _binding(
        reviewers=[{"vendor": "codex", "family": "openai", "model": "gpt-5", "agent_id": "codex-1"}],
        author={"login": "bot", "vendor": "claude_code", "session_id": "s-2"},
        authors=[
            {"vendor": "codex", "session_id": "codex-1"},
            {"vendor": "claude_code", "session_id": "s-2"},
        ],
    )
    reason = independence_violation(binding)
    assert reason is not None and "self-review" in reason


def test_earlier_commit_author_with_unknown_session_blocks_its_vendor() -> None:
    binding = _binding(
        reviewers=[{"vendor": "codex", "family": "openai", "model": "gpt-5", "agent_id": "codex-1"}],
        author={"login": "bot", "vendor": "claude_code", "session_id": "s-2"},
        authors=[
            {"vendor": "codex", "session_id": None},
            {"vendor": "claude_code", "session_id": "s-2"},
        ],
    )
    reason = independence_violation(binding)
    assert reason is not None and "cannot be shown" in reason


def test_validate_binding_rejects_malformed_authors() -> None:
    errors = validate_binding(_binding(authors=[{"session_id": "x"}]))
    assert any("authors" in error for error in errors)
    assert validate_binding(_binding(authors="codex"))


# --- every identity on a commit counts (D8) ----------------------------------


# Scenario ID: merge-pull-requests.multi-trailer-commit-all-identities
def test_one_commit_with_two_session_trailers_yields_both_identities() -> None:
    body = (
        "Claude-Session: https://claude.ai/code/session_c\n"
        "Codex-Session: https://example.test/sessions/codex-9\n"
    )
    author = derive_author({"author": {"login": "jan"}, "commits": [_commit(body)]})
    assert author["authors"] == [
        {"vendor": "claude_code", "session_id": "session_c"},
        {"vendor": "codex", "session_id": "codex-9"},
    ]
    assert set(author) == {"login", "vendor", "session_id", "authors"}


# Scenario ID: merge-pull-requests.vendor-coauthor-recognised
@pytest.mark.parametrize(
    ("line", "vendor"),
    [
        ("Co-Authored-By: Codex <noreply@openai.com>", "codex"),
        ("Co-authored-by: OpenAI Agent <bot@example.test>", "codex"),
        ("Co-Authored-By: Some Bot <agent@openai.com>", "codex"),
        ("Co-Authored-By: Grok <bot@example.test>", "grok"),
        ("Co-Authored-By: xAI agent <bot@example.test>", "grok"),
        ("Co-Authored-By: Agent <noreply@x.ai>", "grok"),
        ("Co-Authored-By: Gemini <bot@example.test>", "gemini"),
        ("Co-Authored-By: Antigravity <bot@example.test>", "antigravity"),
        ("Co-Authored-By: Agent <noreply@anthropic.com>", "claude_code"),
        ("Co-Authored-By: Pi <bot@example.test>", "pi"),
    ],
)
def test_vendor_coauthor_yields_a_sessionless_identity(line: str, vendor: str) -> None:
    author = derive_author({"author": {"login": "jan"}, "commits": [_commit(line + "\n")]})
    assert author["authors"] == [{"vendor": vendor, "session_id": None}]


def test_session_trailer_and_coauthor_of_one_vendor_do_not_duplicate() -> None:
    body = (
        "Co-Authored-By: Codex <noreply@openai.com>\n"
        "Codex-Session: https://example.test/sessions/codex-9\n"
    )
    author = derive_author({"author": {"login": "jan"}, "commits": [_commit(body)]})
    assert author["authors"] == [{"vendor": "codex", "session_id": "codex-9"}]


# Scenario ID: merge-pull-requests.human-coauthor-ignored
@pytest.mark.parametrize(
    "line",
    [
        "Co-Authored-By: Alice Example <alice@example.test>",
        "Co-Authored-By: Pierre Dupont <pierre@example.test>",
        "Co-Authored-By: Pi Patel <pi@example.test>",
        "Co-Authored-By: Megrok Fan <m@example.test>",
    ],
)
def test_human_coauthor_contributes_nothing(line: str) -> None:
    author = derive_author({"author": {"login": "jan"}, "commits": [_commit(line + "\n")]})
    assert author["authors"] == []
    assert author["vendor"] is None


# Scenario ID: merge-pull-requests.unknown-author-same-vendor-rejected
def test_pi_coauthor_rejects_a_pi_reviewer_with_family_undetermined() -> None:
    author = derive_author({
        "author": {"login": "jan"},
        "commits": [_commit("Co-Authored-By: Pi <bot@example.test>\n")],
    })
    review = {"vendors": [{"success": True, "vendor": "pi", "agent_id": "pi-local"}]}
    binding = bind(review, revision=_live(), author=author)["binding"]
    assert binding["same_family"] is None
    assert "pi" in (independence_violation(binding) or "")
