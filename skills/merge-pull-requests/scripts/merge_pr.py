#!/usr/bin/env python3
"""Merge or close pull requests with pre-merge validation.

Actions:
  merge           - Merge a single PR (squash/merge/rebase)
  close           - Close a single PR with a comment
  batch-close     - Close multiple obsolete PRs with explanatory comments
  rerun-checks    - Re-run failed CI workflow runs for a PR (transient failures)
  refresh-branch  - Merge base branch into PR to get fresh CI (stale merge commit)

Usage:
  python merge_pr.py merge <pr_number> [--strategy squash|merge|rebase] [--validation-report PATH] [--force] [--force-approval] [--dry-run]
  python merge_pr.py close <pr_number> --reason <text> [--dry-run]
  python merge_pr.py batch-close <pr_numbers_comma_sep> --reason <text> [--dry-run]
  python merge_pr.py rerun-checks <pr_number> [--dry-run]
  python merge_pr.py refresh-branch <pr_number> [--dry-run]

Force flags (narrowly scoped — opt into each bypass deliberately):
  --force            Override the validation-report pre-merge gate. Does NOT
                     bypass the approval (review_decision) gate.
  --force-approval   Bypass the review-approval gate. Intended for sole-
                     maintainer workflows where no formal review applies.
                     Branch protection on GitHub still enforces server-side.

Output: JSON result to stdout.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from _helpers import (
    GH_TIMEOUT,
    capture_head,
    check_gh,
    parse_pr_numbers,
    run_gh,
    run_gh_unchecked,
    update_branch_already_current,
)
from merge_evidence import bookkeeping_paths, check_evidence
from verdict_binding import drop_pin, pin_revision

# Use a longer timeout for merge operations which can be slow
MERGE_TIMEOUT = 60

# How long to watch an enqueued PR for the queue's verdict before reporting it
# as still pending. Callers treat a pending result as non-terminal and confirm
# later; 0 skips the wait entirely.
MERGE_QUEUE_POLL_SECONDS = int(os.environ.get("MERGE_QUEUE_POLL_SECONDS", "300"))
MERGE_QUEUE_POLL_INTERVAL = 10

# Origin-to-strategy mapping: agent-authored PRs use rebase to preserve
# granular commit history; everything else uses squash.
ORIGIN_STRATEGY_MAP: dict[str, str] = {
    "openspec": "rebase",
    "codex": "rebase",
}
FALLBACK_STRATEGY = "squash"


def get_default_strategy(origin: str) -> str:
    """Return the default merge strategy for a given PR origin."""
    return ORIGIN_STRATEGY_MAP.get(origin, FALLBACK_STRATEGY)


def resolve_strategy(
    explicit_strategy: str | None, origin: str | None,
) -> str:
    """Resolve the effective merge strategy.

    If the operator provided an explicit --strategy, use it (override).
    Otherwise, look up the default for the PR origin.
    If no origin is provided, fall back to squash.
    """
    if explicit_strategy is not None:
        return explicit_strategy
    if origin is not None:
        return get_default_strategy(origin)
    return FALLBACK_STRATEGY


def get_pr_status(pr_number: int) -> dict:
    try:
        raw = run_gh([
            "pr", "view", str(pr_number), "--json",
            "state,mergeable,statusCheckRollup,reviewDecision,"
            "headRefName,headRefOid,baseRefName,title,isDraft,isCrossRepository,reviewRequests",
        ], timeout=GH_TIMEOUT)
    except RuntimeError as e:
        print(f"Error: Could not fetch PR #{pr_number}: {e}", file=sys.stderr)
        sys.exit(1)
    status = json.loads(raw)
    status["head_sha"] = status.get("headRefOid") or None
    return status


#: gh / GitHub phrasing for a ``--match-head-commit`` refusal.
_HEAD_MISMATCH_MARKERS = (
    "head branch was modified",
    "match-head-commit",
    "expected head sha",
)


def _is_head_mismatch(stderr: str) -> bool:
    lowered = stderr.lower()
    return any(marker in lowered for marker in _HEAD_MISMATCH_MARKERS)


def _pin_args(merge_args: list[str], expected_head_sha: str | None) -> list[str]:
    """Pin a merge to the head the review predicate saw (no-op when unset)."""
    if expected_head_sha:
        merge_args.extend(["--match-head-commit", expected_head_sha])
    return merge_args


def _base_branch_requires_approval(base_branch: str) -> bool:
    """Return True iff the base branch's protection requires approving reviews.

    Mirrors GitHub's own enforcement so we only gate when GitHub would also gate.

    Decision matrix:
      - 404 ("Branch not protected") → False (solo-dev / unprotected branch)
      - 200 with ``required_pull_request_reviews`` absent → False
      - 200 with ``required_approving_review_count == 0`` → False
      - 200 with ``required_approving_review_count >= 1`` → True
      - Any other failure (403, timeout, parse error, empty base) → True
        (fail-closed: never silently merge unapproved PRs in protected repos
        we couldn't probe).
    """
    if not base_branch:
        return True

    try:
        result = run_gh_unchecked(
            ["api", f"repos/:owner/:repo/branches/{base_branch}/protection"],
            timeout=GH_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return True

    if result.returncode != 0:
        stderr_lower = (result.stderr or "").lower()
        if "not found" in stderr_lower or "http 404" in stderr_lower:
            return False
        return True

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return True

    pr_reviews = data.get("required_pull_request_reviews")
    if not pr_reviews:
        return False
    required_count = pr_reviews.get("required_approving_review_count") or 0
    return required_count >= 1


def check_approval_freshness(pr_number: int) -> dict:
    """Check if the latest commit is newer than the latest approval.

    Returns a dict with stale approval info. This is informational —
    repos with 'Dismiss stale reviews on push' enforce this server-side,
    but repos without that setting should still be warned.
    """
    try:
        raw = run_gh([
            "pr", "view", str(pr_number), "--json", "commits,reviews",
        ], timeout=GH_TIMEOUT)
    except RuntimeError as e:
        print(
            f"Warning: Could not verify approval freshness for PR #{pr_number}: {e}",
            file=sys.stderr,
        )
        return {
            "approval_may_be_stale": False,
            "reason": "could_not_check",
            "warning": "Could not verify approval freshness",
        }

    data = json.loads(raw)
    commits = data.get("commits", [])
    reviews = data.get("reviews", [])

    if not commits or not reviews:
        return {"approval_may_be_stale": False}

    # Get latest commit date
    last_commit = commits[-1]
    commit_date = last_commit.get("committedDate", "")

    # Get latest APPROVED review date
    approved_dates = [
        r.get("submittedAt", "")
        for r in reviews
        if r.get("state") == "APPROVED" and r.get("submittedAt")
    ]
    if not approved_dates:
        return {"approval_may_be_stale": False}

    latest_approval = max(approved_dates)

    # Check if any CHANGES_REQUESTED review was submitted after the latest approval
    changes_requested_dates = [
        r.get("submittedAt", "")
        for r in reviews
        if r.get("state") == "CHANGES_REQUESTED" and r.get("submittedAt")
    ]
    if changes_requested_dates and max(changes_requested_dates) > latest_approval:
        return {
            "approval_may_be_stale": True,
            "reason": "changes_requested_after_approval",
            "latest_approval": latest_approval,
            "latest_changes_requested": max(changes_requested_dates),
        }

    # ISO date strings are lexicographically comparable
    if commit_date and latest_approval and commit_date > latest_approval:
        return {
            "approval_may_be_stale": True,
            "reason": "commits_after_approval",
            "latest_commit": commit_date,
            "latest_approval": latest_approval,
        }

    return {"approval_may_be_stale": False}


def format_pending_reviewers(review_requests: list) -> list[str]:
    """Extract pending reviewer names from reviewRequests."""
    reviewers = []
    for req in review_requests or []:
        # User reviewers have 'login', team reviewers have 'name'/'slug'
        login = req.get("login")
        if login:
            reviewers.append(login)
        else:
            name = req.get("name") or req.get("slug")
            if name:
                reviewers.append(f"team:{name}")
    return reviewers


def validate_pr(pr_number: int) -> dict:
    """Pre-merge validation: CI status, approval, mergeability, and warnings."""
    status = get_pr_status(pr_number)
    is_draft = status.get("isDraft", False)
    is_fork = status.get("isCrossRepository", False)
    mergeable = status.get("mergeable", "UNKNOWN")
    has_conflicts = mergeable == "CONFLICTING"

    checks_ok = True
    checks_pending = False
    check_details = []
    for check in status.get("statusCheckRollup", []) or []:
        conclusion = check.get("conclusion") or ""
        state = check.get("state") or check.get("status") or ""
        name = check.get("name") or check.get("context", "unknown")

        # Determine effective status
        if conclusion:
            effective = conclusion.upper()
        elif state:
            effective = state.upper()
        else:
            effective = "UNKNOWN"

        check_details.append({"name": name, "state": effective})

        passed_states = {"SUCCESS", "NEUTRAL", "SKIPPED"}
        pending_states = {"PENDING", "QUEUED", "IN_PROGRESS", "WAITING", "REQUESTED"}

        if effective in passed_states:
            continue
        elif effective in pending_states:
            checks_pending = True
        elif effective == "UNKNOWN":
            # Treat truly unknown checks as pending rather than failed
            checks_pending = True
        else:
            checks_ok = False

    review_decision = status.get("reviewDecision", "")
    approved = review_decision == "APPROVED"

    # Mirror GitHub's own enforcement: only require approval when the base
    # branch's protection rules require it. Solo-dev repos with no protection
    # land in the no-gate branch and can merge unapproved PRs the same way
    # `gh pr merge` would allow.
    base_branch = status.get("baseRefName", "")
    approval_required = _base_branch_requires_approval(base_branch)

    # Check for stale approval (commits pushed after last approval)
    approval_freshness = {}
    if approved:
        approval_freshness = check_approval_freshness(pr_number)

    # Extract pending reviewers (CODEOWNERS or manually requested)
    pending_reviewers = format_pending_reviewers(
        status.get("reviewRequests", []),
    )

    # Build a clear status summary
    if not checks_ok:
        check_summary = "failed"
    elif checks_pending:
        check_summary = "pending"
    else:
        check_summary = "passing"

    return {
        "pr_number": pr_number,
        "state": status.get("state", ""),
        "merged": status.get("state") == "MERGED",
        "title": status.get("title", ""),
        "branch": status.get("headRefName", ""),
        "head_sha": status.get("head_sha"),
        "base_branch": base_branch,
        "is_draft": is_draft,
        "is_fork": is_fork,
        "mergeable": mergeable,
        "has_conflicts": has_conflicts,
        "check_summary": check_summary,
        "checks_passing": checks_ok and not checks_pending,
        "checks_pending": checks_pending,
        "checks_failed": not checks_ok,
        "check_details": check_details,
        "review_decision": review_decision,
        "approved": approved,
        "approval_required": approval_required,
        "approval_may_be_stale": approval_freshness.get(
            "approval_may_be_stale", False,
        ),
        "pending_reviewers": pending_reviewers,
        "can_merge": (
            mergeable == "MERGEABLE"
            and checks_ok
            and not checks_pending
            and not is_draft
            and (approved or not approval_required)
        ),
    }


def merge_queue_required(base_branch: str) -> bool:
    """Return True when ``base_branch`` is governed by a merge-queue rule.

    ``gh`` has no merge-queue switch to probe, so read the branch's effective
    rules from the REST API and look for a ``merge_queue`` rule. This sees
    rulesets, which is where GitHub configures queues today; a queue set only
    through a legacy branch-protection rule is not reported here and falls
    back to the direct-merge path. Any lookup failure answers False so a
    transient API error never turns into a merge that waits on a queue.
    """
    if not base_branch:
        return False
    try:
        raw = run_gh(
            ["api", f"repos/:owner/:repo/rules/branches/{base_branch}"],
            timeout=GH_TIMEOUT,
        )
        rules = json.loads(raw)
    except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return False
    if not isinstance(rules, list):
        return False
    return any(
        isinstance(rule, dict) and rule.get("type") == "merge_queue"
        for rule in rules
    )


def _has_merge_queue(pr_number: int) -> bool:
    """Check whether the PR's base branch requires a merge queue."""
    try:
        base = run_gh(
            ["pr", "view", str(pr_number), "--json", "baseRefName",
             "--jq", ".baseRefName"],
            timeout=GH_TIMEOUT,
        ).strip()
    except (RuntimeError, subprocess.TimeoutExpired):
        return False
    return merge_queue_required(base)


def _delete_remote_branch_via_api(branch: str) -> dict:
    """Delete a remote branch via the GitHub REST API.

    Used as a fallback after `gh pr merge --delete-branch` succeeds at
    merging but fails its local-branch-update step (a fatal failure mode
    when local main is checked out in a worktree). When that happens, gh
    aborts before the remote-branch DELETE that should follow, leaving
    a dangling remote branch — `git fetch --prune` later catches it,
    but the cleanup script should clean up explicitly.
    """
    if not branch:
        return {"deleted": False, "reason": "no_branch_name"}

    try:
        result = run_gh_unchecked(
            [
                "api", "-X", "DELETE",
                f"repos/:owner/:repo/git/refs/heads/{branch}",
            ],
            timeout=GH_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return {"deleted": False, "reason": "timeout", "branch": branch}

    if result.returncode == 0:
        return {"deleted": True, "branch": branch}

    stderr = (result.stderr or "").strip()
    # Reference Already Does Not Exist — branch was already deleted server-side
    if "not found" in stderr.lower() or "reference does not exist" in stderr.lower():
        return {"deleted": True, "branch": branch, "already_absent": True}

    return {"deleted": False, "branch": branch, "error": stderr}


def _try_merge(
    pr_number: int, strategy: str, is_fork: bool, branch: str = "",
    expected_head_sha: str | None = None,
) -> dict:
    """Attempt the actual gh pr merge command, handling edge cases.

    ``expected_head_sha`` pins the merge with ``--match-head-commit`` so a push
    after the review check makes GitHub refuse the merge.
    """
    # A required queue owns the outcome: if it drops or rejects the PR, a
    # direct merge would only bypass the queue's checks, so return its answer.
    if _has_merge_queue(pr_number):
        return _try_merge_queue(
            pr_number, strategy, is_fork, branch=branch,
            expected_head_sha=expected_head_sha,
        )

    strategy_flag = f"--{strategy}"
    merge_args = ["pr", "merge", str(pr_number), strategy_flag]

    # Fork PRs: can't delete the remote branch (no push access to fork)
    if not is_fork:
        merge_args.append("--delete-branch")
    _pin_args(merge_args, expected_head_sha)

    try:
        result = run_gh_unchecked(merge_args, timeout=MERGE_TIMEOUT)
    except subprocess.TimeoutExpired:
        resp = {
            "action": "merge",
            "success": False,
            "pr_number": pr_number,
            "error": "Merge command timed out",
        }
        if is_fork:
            resp["note"] = "Fork PR — remote branch not deleted"
        return resp

    if result.returncode == 0:
        resp = {
            "action": "merge",
            "success": True,
            "status": "merged",
            "pr_number": pr_number,
            "strategy": strategy,
        }
        if is_fork:
            resp["note"] = "Fork PR — remote branch not deleted"
        return resp

    stderr = result.stderr.strip()

    # Detect merge queue requirement and retry
    stderr_lower = stderr.lower()
    if "merge queue" in stderr_lower or "enqueue" in stderr_lower:
        return _try_merge_queue(
            pr_number, strategy, is_fork, branch=branch,
            expected_head_sha=expected_head_sha,
        )

    # Merge may have succeeded but branch deletion failed. The most common
    # mode is gh's local-branch update step erroring out (e.g. "fatal: not
    # a git repository" when main is checked out in a worktree, or "branch
    # is not fully merged" against a stale local copy). gh aborts before
    # the remote DELETE that should follow, so attempt the API cleanup.
    post_status = get_pr_status(pr_number)
    if post_status.get("state") == "MERGED":
        delete_result: dict | None = None
        if not is_fork and branch:
            delete_result = _delete_remote_branch_via_api(branch)

        warning = "PR merged but branch deletion may have failed"
        if delete_result and delete_result.get("deleted"):
            warning += "; remote branch cleaned up via API fallback"

        resp = {
            "action": "merge",
            "success": True,
            "status": "merged",
            "pr_number": pr_number,
            "strategy": strategy,
            "warning": warning,
            "stderr": stderr,
        }
        if delete_result:
            resp["remote_branch_delete"] = delete_result
        if is_fork:
            resp["note"] = "Fork PR — remote branch not deleted"
        return resp

    resp = {
        "action": "merge",
        "success": False,
        "pr_number": pr_number,
        "error": stderr or "Merge command failed",
    }
    if expected_head_sha and _is_head_mismatch(stderr):
        resp["head_mismatch"] = True
    if is_fork:
        resp["note"] = "Fork PR — remote branch not deleted"
    return resp


def _in_merge_queue(pr_number: int) -> bool | None:
    """Ask GitHub whether the PR currently has a merge-queue entry.

    ``gh pr view`` does not expose queue membership, so this uses GraphQL.
    Returns None when the answer is unavailable, so callers never infer
    removal from a failed lookup.
    """
    query = (
        "query($owner:String!,$name:String!,$number:Int!){"
        "repository(owner:$owner,name:$name){"
        "pullRequest(number:$number){isInMergeQueue}}}"
    )
    try:
        raw = run_gh([
            "api", "graphql", "-f", f"query={query}",
            "-F", "owner={owner}", "-F", "name={repo}",
            "-F", f"number={pr_number}",
        ], timeout=GH_TIMEOUT)
        pr = json.loads(raw)["data"]["repository"]["pullRequest"]
        return bool(pr["isInMergeQueue"])
    except (RuntimeError, subprocess.TimeoutExpired, KeyError, TypeError,
            json.JSONDecodeError):
        return None


def _await_queue_outcome(
    pr_number: int,
    poll_seconds: int,
    *,
    sleep=time.sleep,
    interval: int = MERGE_QUEUE_POLL_INTERVAL,
) -> tuple[str, str]:
    """Poll an enqueued PR until it lands, is dropped, or the window ends.

    Returns ``(outcome, status)``. ``outcome`` is ``merged``, ``closed``,
    ``removed`` or ``pending``. ``status`` labels a ``pending`` PR:
    ``enqueued`` once queue membership was seen, ``auto_merge_pending`` while
    only auto-merge is armed and the PR has not reached the queue.

    ``gh pr merge`` prints nothing parseable outside a terminal, so the state
    comes from the API instead. Removal needs membership to have been
    confirmed first, then two consecutive "not in queue" answers while the PR
    is still open. An unavailable lookup is never read as removal.
    """
    waited = 0
    misses = 0
    seen_in_queue = False
    armed = False
    while waited < poll_seconds:
        sleep(interval)
        waited += interval
        try:
            pr = json.loads(run_gh(
                ["pr", "view", str(pr_number),
                 "--json", "state,autoMergeRequest"],
                timeout=GH_TIMEOUT,
            ))
        except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError):
            continue
        state = pr.get("state")
        if state == "MERGED":
            return "merged", "merged"
        if state == "CLOSED":
            return "closed", "closed"
        armed = bool(pr.get("autoMergeRequest"))
        member = _in_merge_queue(pr_number)
        if member:
            seen_in_queue, misses = True, 0
        elif member is False and seen_in_queue:
            misses += 1
            if misses >= 2:
                return "removed", "removed"
        else:
            misses = 0
    pending = "auto_merge_pending" if armed and not seen_in_queue else "enqueued"
    return "pending", pending


def _try_merge_queue(
    pr_number: int,
    strategy: str,
    is_fork: bool,
    branch: str = "",
    *,
    poll_seconds: int | None = None,
    sleep=time.sleep,
    expected_head_sha: str | None = None,
) -> dict:
    """Hand the PR to the merge queue, then wait for the queue's verdict.

    ``gh pr merge`` has no queue switch: when the base branch requires a queue
    it enqueues the PR, and it takes no merge strategy because the queue's own
    configuration chooses the method. If required checks are still running,
    gh arms auto-merge instead and the queue picks the PR up later. The
    remote branch is left for the repository's delete-on-merge setting, or for
    the API cleanup below once the PR is seen merged.

    ``expected_head_sha`` pins the enqueue with ``--match-head-commit`` so a
    push after the review check makes GitHub refuse it.
    """
    window = MERGE_QUEUE_POLL_SECONDS if poll_seconds is None else poll_seconds
    try:
        result = run_gh_unchecked(
            _pin_args(["pr", "merge", str(pr_number)], expected_head_sha),
            timeout=MERGE_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return {
            "action": "merge",
            "success": False,
            "pr_number": pr_number,
            "error": "Merge queue command timed out",
        }

    stderr = (result.stderr or "").strip()
    base = {
        "action": "merge",
        "pr_number": pr_number,
        "strategy": strategy,
        "merge_queue": True,
    }

    if result.returncode != 0:
        # The queue can finish the merge even when gh reports an error.
        if get_pr_status(pr_number).get("state") == "MERGED":
            return _queue_merged(base, is_fork, branch, stderr=stderr)
        resp = {
            "action": "merge",
            "success": False,
            "pr_number": pr_number,
            "error": stderr or "Merge queue command failed",
        }
        if expected_head_sha and _is_head_mismatch(stderr):
            resp["head_mismatch"] = True
        return resp

    outcome, status = _await_queue_outcome(pr_number, window, sleep=sleep)
    if outcome == "merged":
        return _queue_merged(base, is_fork, branch)
    if outcome in ("removed", "closed"):
        reason = ("removed from the merge queue without merging"
                  if outcome == "removed" else "closed without merging")
        return {**base, "success": False, "status": outcome,
                "error": f"PR #{pr_number} was {reason}"}

    note = (
        "Auto-merge enabled — the PR enters the merge queue once required "
        "checks pass"
        if status == "auto_merge_pending"
        else "PR added to merge queue — will merge automatically when ready"
    )
    if is_fork:
        note += "; fork PR — remote branch not deleted"
    return {**base, "success": True, "status": status, "note": note}


def _queue_merged(
    base: dict, is_fork: bool, branch: str, *, stderr: str = "",
) -> dict:
    """Build the success response for a PR the queue merged."""
    resp = {**base, "success": True, "status": "merged"}
    if stderr:
        resp["warning"] = "PR merged via queue but gh reported an error"
        resp["stderr"] = stderr
    if not is_fork and branch:
        resp["remote_branch_delete"] = _delete_remote_branch_via_api(branch)
    if is_fork:
        resp["note"] = "Fork PR — remote branch not deleted"
    return resp


def _check_pre_merge_gate(
    report_path: str, *, force: bool = False,
) -> dict:
    """Run pre-merge gate check via gate_logic script.

    Returns dict with 'action', 'reason', and 'phase_statuses'.
    Falls back gracefully if gate_logic is not available.
    """
    gate_script = Path(__file__).resolve().parent.parent.parent / (
        "validate-feature/scripts/gate_logic.py"
    )
    if not gate_script.exists():
        return {
            "action": "continue",
            "reason": "Gate script not found — skipping gate check",
            "phase_statuses": {},
        }

    cmd = [sys.executable, str(gate_script), report_path]
    report = Path(report_path)
    if report.name == "validation-report.md" and report.parent.is_dir():
        cmd.extend(["--change-dir", str(report.parent)])
    if force:
        cmd.append("--force")

    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=10,
        )
        return json.loads(result.stdout)
    except (subprocess.TimeoutExpired, json.JSONDecodeError, OSError) as e:
        # Gate script failure is treated as halt (fail-closed)
        return {
            "action": "halt",
            "reason": f"Gate check failed: {e}",
            "phase_statuses": {},
        }


def _record_merge_event(
    result: dict,
    *,
    pr_number: int,
    strategy: str,
    origin: str | None,
    duration_seconds: float | None,
    review_waiver: dict | None = None,
) -> None:
    """Record a completed merge to the merge-metrics log.

    A merge that went through on a review waiver records the waiver's source
    and reason; without one the record is unchanged.

    This lives in ``merge_pr`` rather than in ``post_merge_pipeline`` because
    the pipeline runs only behind ``--pipeline``, which also switches on
    auto-cascading-rebase and a 15-minute CI rollback monitor. Those two are
    outward-facing and rightly opt-in; a local append to a JSONL file is not,
    and bundling it with them meant no merge was ever recorded. As of
    2026-08-25 the metrics log held 28 rows, all of them test fixtures, and
    zero ``merge`` events -- ``revert_rate`` was computing 2 reverts against 0
    merges.

    ``backend="direct"`` is accurate for every caller: the GitHub-queue and
    coordinator-train backends do not route through ``merge_pr`` (they use
    ``_try_merge_queue`` and the coordinator API, and emit their own event
    types), so anything reaching here merged directly.

    Only a confirmed ``status == "merged"`` is recorded. ``success: True`` alone
    is not enough: when the repository has a merge queue, ``_try_merge`` returns
    ``_try_merge_queue``'s ``{"success": True, "status": "enqueued"}``, and an
    enqueued PR can still fail required checks and never merge. Counting that as
    a merge would inflate merge_count, deflate revert_rate, pollute the duration
    percentiles with a queue-admission time, and label a queued PR
    ``backend="direct"``. Under-recording a queued merge is the right trade: the
    queue completes it asynchronously and this process cannot observe that, so
    the alternative is not a better number but a wrong one.

    Never raises. A metrics write must not turn a successful merge into a
    failed command, matching how the pipeline hooks isolate their failures.
    """
    if result.get("status") != "merged" or result.get("dry_run"):
        return
    try:
        from merge_events import MergeEvent, emit_event

        emit_event(MergeEvent(
            event_type="merge",
            pr_number=pr_number,
            origin=origin,
            strategy=result.get("strategy", strategy),
            backend="direct",
            duration_seconds=round(duration_seconds, 3) if duration_seconds else None,
            success=True,
            waiver_source=(review_waiver or {}).get("source"),
            waiver_reason=(review_waiver or {}).get("reason"),
        ))
        result["event_emitted"] = True
    except Exception as exc:  # noqa: BLE001 - metrics must never fail a merge
        result["event_emitted"] = False
        result["event_error"] = str(exc)
        print(f"Warning: merge event emission failed: {exc}", file=sys.stderr)



def _loop_state_path(
    validation_report: str | None, loop_state: str | None,
) -> Path | None:
    """The change's loop-state: explicit, else next to ``validation-report.md``."""
    if loop_state:
        return Path(loop_state)
    if validation_report:
        report = Path(validation_report)
        if report.name == "validation-report.md":
            return report.parent / "loop-state.json"
    return None


def _verified_head_check(
    pr_number: int,
    live_head_sha: str | None,
    *,
    base_ref: str | None,
    validation_report: str | None,
    loop_state: str | None,
) -> dict:
    """Compare Gate.MERGE verified-head evidence with the live PR.

    Returns ``{"status": "absent" | "match" | "mismatch", ...}``. A mismatch
    (including evidence that cannot be read) carries a ``reason`` and refuses
    the merge; neither ``--force`` nor ``--force-approval`` bypasses it.
    """
    path = _loop_state_path(validation_report, loop_state)
    if path is None or not path.is_file():
        return {"status": "absent", "loop_state": str(path) if path else None}
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        return {
            "status": "mismatch",
            "loop_state": str(path),
            "reason": f"verified head evidence unreadable: {type(exc).__name__}: {exc}",
        }
    goal_gate = state.get("goal_gate") if isinstance(state, dict) else None
    evidence_block = goal_gate.get("evidence") if isinstance(goal_gate, dict) else None
    evidence = (
        evidence_block.get("verified_head") if isinstance(evidence_block, dict) else None
    )
    if not isinstance(evidence, dict):
        return {"status": "absent", "loop_state": str(path)}

    # A moved head is pinned by SHA: the patch-id describes exactly
    # ``live_head_sha``, never whatever ``gh pr diff`` returns a moment later.
    live_revision = None
    unpinnable = False
    if live_head_sha and evidence.get("head_sha") != live_head_sha:
        change_id = state.get("change_id")
        if base_ref:
            live_revision = pin_revision(
                pr_number,
                live_head_sha,
                base_ref=base_ref,
                exclude=bookkeeping_paths(change_id) if isinstance(change_id, str) else (),
            )
        unpinnable = live_revision is None
    verdict = check_evidence(evidence, live_head_sha, live_revision)
    if unpinnable and verdict["status"] == "mismatch":
        verdict["reason"] += f" (pinned revision unavailable for head {live_head_sha[:7]})"
    live_patch_id = live_revision.patch_id if live_revision else None
    return {
        **verdict,
        "loop_state": str(path),
        "authorized_head_sha": evidence.get("head_sha"),
        "authorized_patch_id": evidence.get("patch_id"),
        "live_head_sha": live_head_sha,
        "live_patch_id": live_patch_id,
    }


def merge_pr(pr_number: int, strategy: str = "squash",
             dry_run: bool = False,
             validation_report: str | None = None,
             force: bool = False,
             force_approval: bool = False,
             origin: str | None = None,
             expected_head_sha: str | None = None,
             review_waiver: dict | None = None,
             loop_state: str | None = None) -> dict:
    # Sync-point guard (issue #349): vendor CLIs have detached the shared
    # checkout's HEAD during review dispatch. Merging while detached means
    # every local verification ran against the wrong tree — refuse rather
    # than silently continue.
    head = capture_head()
    if head["branch"] is None:
        return {
            "action": "merge",
            "success": False,
            "pr_number": pr_number,
            "reason": "detached_head",
            "message": (
                f"Shared checkout is on a detached HEAD ({head['sha'][:12]}). "
                "Local validation may have run against the wrong tree. "
                "Check out the intended branch (e.g. `git checkout main`) and "
                "re-verify before merging."
            ),
        }

    validation = validate_pr(pr_number)

    # Gate.MERGE evidence: a human authorized one head (and its patch-id). A
    # different diff on the live PR refuses the merge; the same diff pins it.
    verified_head = _verified_head_check(
        pr_number, validation.get("head_sha"),
        base_ref=validation.get("base_branch"),
        validation_report=validation_report, loop_state=loop_state,
    )
    if verified_head["status"] == "match" and not expected_head_sha:
        expected_head_sha = validation.get("head_sha")

    # Pre-merge gate: if a validation report is provided, check all required
    # phases passed before allowing merge. Use --force for explicit override.
    gate_result = None
    if validation_report:
        gate_result = _check_pre_merge_gate(
            validation_report, force=force,
        )

    # --force-approval mutates the validation view rather than threading a
    # bypass flag through every gate: any caller that reads validation["approved"]
    # or validation["can_merge"] downstream sees the operator's explicit
    # decision, and the JSON result records why the bypass was applied.
    bypassed_approval = False
    if force_approval and not validation["approved"]:
        validation["bypassed_approval"] = True
        validation["original_review_decision"] = validation["review_decision"]
        validation["approved"] = True
        validation["can_merge"] = (
            validation["mergeable"] == "MERGEABLE"
            and not validation["checks_failed"]
            and not validation["checks_pending"]
            and not validation["is_draft"]
        )
        bypassed_approval = True

    if dry_run:
        result = {
            "action": "merge",
            "dry_run": True,
            "pr_number": pr_number,
            "strategy": strategy,
            "validation": validation,
            "would_merge": validation["can_merge"],
            "verified_head": verified_head,
        }
        if verified_head["status"] == "mismatch":
            result["would_merge"] = False
            result["reason"] = verified_head["reason"]
        if gate_result:
            result["gate"] = gate_result
            if gate_result["action"] == "halt":
                result["would_merge"] = False
        if bypassed_approval:
            result["bypassed_approval"] = True
        return result

    # Gate check: block merge if gate halted (and not forced)
    if gate_result and gate_result["action"] == "halt":
        return {
            "action": "merge",
            "success": False,
            "pr_number": pr_number,
            "reason": gate_result["reason"],
            "gate": gate_result,
            "validation": validation,
        }

    if verified_head["status"] == "mismatch":
        return {
            "action": "merge",
            "success": False,
            "pr_number": pr_number,
            "reason": verified_head["reason"],
            "verified_head": verified_head,
            "validation": validation,
        }

    if validation["is_draft"]:
        return {
            "action": "merge",
            "success": False,
            "pr_number": pr_number,
            "reason": "PR is a draft — mark as ready before merging",
            "validation": validation,
        }

    if validation["has_conflicts"]:
        return {
            "action": "merge",
            "success": False,
            "pr_number": pr_number,
            "reason": (
                "PR has merge conflicts — rebase onto the base branch "
                "or merge the base branch into the PR branch to resolve"
            ),
            "validation": validation,
        }

    if validation["checks_pending"]:
        return {
            "action": "merge",
            "success": False,
            "pr_number": pr_number,
            "reason": "CI checks still running — wait for completion",
            "validation": validation,
        }

    if validation["approval_required"] and not validation["approved"]:
        reason = "Review approval required before merging"
        if validation["pending_reviewers"]:
            reviewers = ", ".join(validation["pending_reviewers"])
            reason += f" (pending: {reviewers})"
        reason += " (use --force-approval for sole-maintainer workflows)"
        return {
            "action": "merge",
            "success": False,
            "pr_number": pr_number,
            "reason": reason,
            "validation": validation,
        }

    if not validation["can_merge"]:
        return {
            "action": "merge",
            "success": False,
            "pr_number": pr_number,
            "reason": "Pre-merge validation failed",
            "validation": validation,
        }

    merge_started = time.perf_counter()
    result = _try_merge(
        pr_number, strategy, validation.get("is_fork", False),
        branch=validation.get("branch") or "",
        expected_head_sha=expected_head_sha,
    )
    merge_duration = time.perf_counter() - merge_started

    # Include stale approval warning on successful merges
    if result.get("success") and validation.get("approval_may_be_stale"):
        result["warning"] = result.get("warning", "")
        if result["warning"]:
            result["warning"] += "; "
        result["warning"] += (
            "Approval may be stale — commits were pushed after the last approval"
        )

    # Surface the bypass on every successful or failed merge response so
    # callers (and the audit log) can see that approval was overridden.
    if bypassed_approval:
        result["bypassed_approval"] = True

    # Include gate result if present
    if gate_result:
        result["gate"] = gate_result
    result["verified_head"] = verified_head
    if result.get("success"):
        drop_pin(pr_number)

    _record_merge_event(
        result,
        pr_number=pr_number,
        strategy=strategy,
        origin=origin,
        duration_seconds=merge_duration,
        review_waiver=review_waiver,
    )

    return result


def rerun_failed_checks(pr_number: int, dry_run: bool = False) -> dict:
    """Re-run failed CI workflow runs for a PR."""
    # Get PR branch
    try:
        raw = run_gh([
            "pr", "view", str(pr_number), "--json", "headRefName",
        ], timeout=GH_TIMEOUT)
    except RuntimeError as e:
        return {
            "action": "rerun-checks",
            "success": False,
            "pr_number": pr_number,
            "error": f"Could not fetch PR: {e}",
        }

    branch = json.loads(raw).get("headRefName", "")
    if not branch:
        return {
            "action": "rerun-checks",
            "success": False,
            "pr_number": pr_number,
            "error": "Could not determine PR branch",
        }

    # Find failed workflow runs on this branch
    try:
        raw = run_gh([
            "run", "list", "--branch", branch, "--status", "failure",
            "--limit", "10", "--json", "databaseId,name,conclusion",
        ], timeout=GH_TIMEOUT)
    except RuntimeError as e:
        return {
            "action": "rerun-checks",
            "success": False,
            "pr_number": pr_number,
            "error": f"Could not list runs: {e}",
        }

    runs = json.loads(raw) if raw else []
    if not runs:
        return {
            "action": "rerun-checks",
            "success": True,
            "pr_number": pr_number,
            "message": "No failed workflow runs found",
            "rerun_count": 0,
        }

    if dry_run:
        return {
            "action": "rerun-checks",
            "dry_run": True,
            "pr_number": pr_number,
            "failed_runs": [
                {"id": r["databaseId"], "name": r["name"]} for r in runs
            ],
        }

    rerun_results = []
    for run in runs:
        run_id = run["databaseId"]
        try:
            rr = run_gh_unchecked(
                ["run", "rerun", str(run_id), "--failed"], timeout=GH_TIMEOUT,
            )
            rerun_results.append({
                "id": run_id,
                "name": run["name"],
                "rerun": rr.returncode == 0,
                "error": rr.stderr.strip() if rr.returncode != 0 else None,
            })
        except subprocess.TimeoutExpired:
            rerun_results.append({
                "id": run_id,
                "name": run["name"],
                "rerun": False,
                "error": "timeout",
            })

    return {
        "action": "rerun-checks",
        "success": True,
        "pr_number": pr_number,
        "rerun_count": sum(1 for r in rerun_results if r["rerun"]),
        "results": rerun_results,
    }


def refresh_branch(pr_number: int, dry_run: bool = False) -> dict:
    """Merge base branch into PR branch to get a fresh merge commit.

    Uses GitHub's Update Branch API (PUT /repos/{owner}/{repo}/pulls/{n}/update-branch).
    This triggers fresh CI against the current base without requiring a local rebase.

    Use this instead of ``rerun-checks`` when CI failures are caused by stale
    base-branch code rather than transient issues. ``rerun-checks`` replays
    the workflow against the same merge commit snapshot, so it will never pick
    up fixes that landed on main after the PR was last pushed.
    """
    try:
        raw = run_gh([
            "pr", "view", str(pr_number),
            "--json", "headRefOid,baseRefName",
        ], timeout=GH_TIMEOUT)
    except RuntimeError as e:
        return {
            "action": "refresh-branch",
            "success": False,
            "pr_number": pr_number,
            "error": f"Could not fetch PR: {e}",
        }

    pr_data = json.loads(raw)
    head_sha = pr_data.get("headRefOid", "")
    base_ref = pr_data.get("baseRefName", "main")

    if not head_sha:
        return {
            "action": "refresh-branch",
            "success": False,
            "pr_number": pr_number,
            "error": "Could not determine PR head SHA",
        }

    if dry_run:
        return {
            "action": "refresh-branch",
            "success": True,
            "pr_number": pr_number,
            "dry_run": True,
            "message": (
                f"Would merge {base_ref} into PR #{pr_number} "
                f"(head: {head_sha[:8]})"
            ),
        }

    # Call the GitHub Update Branch API
    result = run_gh_unchecked(
        [
            "api", f"repos/:owner/:repo/pulls/{pr_number}/update-branch",
            "-X", "PUT",
            "-f", f"expected_head_sha={head_sha}",
        ],
        timeout=GH_TIMEOUT,
    )

    if result.returncode != 0:
        error = result.stderr.strip()
        # Common case: branch is already up to date
        if update_branch_already_current(error):
            return {
                "action": "refresh-branch",
                "success": True,
                "pr_number": pr_number,
                "was_stale": False,
                "message": f"Branch already up to date with {base_ref}",
            }
        return {
            "action": "refresh-branch",
            "success": False,
            "pr_number": pr_number,
            "reason": error,
        }

    return {
        "action": "refresh-branch",
        "success": True,
        "pr_number": pr_number,
        "was_stale": True,
        "message": (
            f"Merged {base_ref} into PR branch — "
            "fresh CI will trigger automatically"
        ),
    }


def close_pr(pr_number: int, reason: str,
             dry_run: bool = False) -> dict:
    if dry_run:
        return {
            "action": "close",
            "dry_run": True,
            "pr_number": pr_number,
            "reason": reason,
        }

    # Close first, then comment. If close fails we don't leave orphan comments.
    try:
        close_result = run_gh_unchecked(["pr", "close", str(pr_number)],
                                        timeout=GH_TIMEOUT)
        if close_result.returncode != 0:
            return {
                "action": "close",
                "success": False,
                "pr_number": pr_number,
                "error": close_result.stderr.strip() or "Close command failed",
            }
    except subprocess.TimeoutExpired:
        return {
            "action": "close",
            "success": False,
            "pr_number": pr_number,
            "error": "Close command timed out",
        }

    # Post the comment after successful close — failure here is non-fatal
    comment_warning = None
    try:
        comment_result = run_gh_unchecked([
            "pr", "comment", str(pr_number), "--body", reason,
        ], timeout=GH_TIMEOUT)
        if comment_result.returncode != 0:
            comment_warning = (
                f"PR closed but comment failed: {comment_result.stderr.strip()}"
            )
    except subprocess.TimeoutExpired:
        comment_warning = "PR closed but comment timed out"

    drop_pin(pr_number)
    result = {
        "action": "close",
        "success": True,
        "pr_number": pr_number,
        "reason": reason,
    }
    if comment_warning:
        result["warning"] = comment_warning
    return result


def batch_close(pr_numbers: list[int], reason: str,
                dry_run: bool = False) -> dict:
    results = []
    remaining = []
    for i, num in enumerate(pr_numbers):
        result = close_pr(num, reason, dry_run)
        results.append(result)
        # Stop on first real failure (not dry-run)
        if not dry_run and not result.get("success"):
            remaining = pr_numbers[i + 1:]
            break

    succeeded = sum(1 for r in results if r.get("success") or r.get("dry_run"))
    failed = sum(1 for r in results if not r.get("success") and not r.get("dry_run"))

    resp = {
        "action": "batch-close",
        "dry_run": dry_run,
        "count": len(pr_numbers),
        "succeeded": succeeded,
        "failed": failed,
        "results": results,
    }
    if remaining:
        resp["partial"] = True
        resp["remaining"] = remaining
    return resp


def merge_with_pipeline(
    pr_number: int,
    strategy: str = "squash",
    *,
    origin: str | None = None,
    dry_run: bool = False,
    validation_report: str | None = None,
    force: bool = False,
    force_approval: bool = False,
    enable_rebase: bool = True,
    enable_rollback: bool = True,
    loop_state: str | None = None,
) -> dict:
    """Merge a PR and run the opt-in post-merge pipeline (rebase, rollback).

    This is the high-level entry point that combines validation, merge
    execution, and the composable post-merge hooks. Metrics are NOT part of the
    pipeline: ``merge_pr`` records every successful merge on its own, so a
    plain ``merge`` is recorded exactly like a ``--pipeline`` one.
    """
    from check_staleness import get_pr_changed_files
    from post_merge_pipeline import post_merge_pipeline

    result = merge_pr(
        pr_number, strategy, dry_run,
        validation_report=validation_report,
        force=force,
        force_approval=force_approval,
        origin=origin,
        loop_state=loop_state,
    )

    if dry_run or not result.get("success"):
        return result

    merged_files = []
    try:
        merged_files = get_pr_changed_files(pr_number)
    except Exception:
        pass

    merge_sha = result.get("merge_commit_sha", "")
    pr_title = result.get("title", "")

    pipeline_result = post_merge_pipeline(
        pr_number=pr_number,
        merge_sha=merge_sha,
        pr_title=pr_title,
        merged_files=merged_files,
        enable_rebase=enable_rebase,
        enable_rollback=enable_rollback,
    )

    result["post_merge"] = pipeline_result
    return result


def main():
    parser = argparse.ArgumentParser(
        description="Merge or close pull requests with pre-merge validation.",
    )
    subparsers = parser.add_subparsers(dest="action", required=True)

    # merge subcommand
    merge_parser = subparsers.add_parser("merge", help="Merge a single PR")
    merge_parser.add_argument("pr_number", type=int, help="PR number to merge")
    merge_parser.add_argument(
        "--strategy", default=None, choices=["squash", "merge", "rebase"],
        help=(
            "Merge strategy override. If omitted, strategy is selected by "
            "origin: openspec/codex use rebase, all others use squash."
        ),
    )
    merge_parser.add_argument(
        "--origin", default=None,
        help="PR origin (openspec, codex, dependabot, etc.) for strategy selection",
    )
    merge_parser.add_argument(
        "--validation-report", default=None,
        help="Path to validation-report.md for pre-merge gate check",
    )
    merge_parser.add_argument(
        "--force", action="store_true",
        help=(
            "Override pre-merge validation-report gate. Does NOT bypass the "
            "review-approval gate; pair with --force-approval if required."
        ),
    )
    merge_parser.add_argument(
        "--force-approval", dest="force_approval", action="store_true",
        help=(
            "Bypass the review-approval gate for sole-maintainer workflows. "
            "GitHub branch protection still applies server-side."
        ),
    )
    merge_parser.add_argument(
        "--loop-state", default=None,
        help=(
            "Path to the change's loop-state.json holding Gate.MERGE verified-head "
            "evidence (default: next to --validation-report). A live diff that "
            "differs from the authorized one refuses the merge, even with --force."
        ),
    )
    merge_parser.add_argument("--dry-run", action="store_true")
    merge_parser.add_argument(
        "--pipeline", action="store_true",
        help="Run post-merge pipeline (auto-rebase, auto-rollback, metrics)",
    )

    # close subcommand
    close_parser = subparsers.add_parser("close", help="Close a single PR")
    close_parser.add_argument("pr_number", type=int, help="PR number to close")
    close_parser.add_argument(
        "--reason", default="Closed by merge-pull-requests skill.",
        help="Reason for closing",
    )
    close_parser.add_argument("--dry-run", action="store_true")

    # batch-close subcommand
    batch_parser = subparsers.add_parser("batch-close", help="Close multiple PRs")
    batch_parser.add_argument(
        "pr_numbers", help="Comma-separated PR numbers (e.g. 1,2,3)",
    )
    batch_parser.add_argument(
        "--reason", default="Closed as obsolete by merge-pull-requests skill.",
        help="Reason for closing",
    )
    batch_parser.add_argument("--dry-run", action="store_true")

    # rerun-checks subcommand
    rerun_parser = subparsers.add_parser(
        "rerun-checks",
        help="Re-run failed CI checks (transient failures only)",
    )
    rerun_parser.add_argument("pr_number", type=int, help="PR number")
    rerun_parser.add_argument("--dry-run", action="store_true")

    # refresh-branch subcommand
    refresh_parser = subparsers.add_parser(
        "refresh-branch",
        help="Merge base branch into PR for fresh CI (stale merge commit)",
    )
    refresh_parser.add_argument("pr_number", type=int, help="PR number")
    refresh_parser.add_argument("--dry-run", action="store_true")

    args = parser.parse_args()
    check_gh()

    if args.action == "merge":
        strategy = resolve_strategy(args.strategy, args.origin)
        if getattr(args, "pipeline", False):
            result = merge_with_pipeline(
                args.pr_number, strategy,
                origin=args.origin,
                dry_run=args.dry_run,
                validation_report=args.validation_report,
                force=args.force,
                force_approval=args.force_approval,
                loop_state=args.loop_state,
            )
        else:
            result = merge_pr(
                args.pr_number, strategy, args.dry_run,
                validation_report=args.validation_report,
                force=args.force,
                force_approval=args.force_approval,
                origin=args.origin,
                loop_state=args.loop_state,
            )
    elif args.action == "close":
        result = close_pr(args.pr_number, args.reason, args.dry_run)
    elif args.action == "batch-close":
        pr_numbers = parse_pr_numbers(args.pr_numbers)
        result = batch_close(pr_numbers, args.reason, args.dry_run)
    elif args.action == "rerun-checks":
        result = rerun_failed_checks(args.pr_number, args.dry_run)
    elif args.action == "refresh-branch":
        result = refresh_branch(args.pr_number, args.dry_run)
    else:
        parser.print_help()
        sys.exit(1)

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
