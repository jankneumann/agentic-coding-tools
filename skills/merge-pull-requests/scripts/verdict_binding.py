"""Bind a vendor review verdict to the code it reviewed and to the PR author.

A stored verdict is only evidence about one specific diff. ``bind`` records
which head (and which patch-id) the reviewers saw, who reviewed, and who
authored the PR, so that execution can later decide whether the verdict still
describes the live PR (``verdict_currency``) and whether it was independent of
the author (``independence_violation``).

Everything here is pure apart from the git helpers (``pin_revision`` and the
``git patch-id`` wrapper). Nothing calls ``gh``: callers pass ``gh`` output in.

Author identity is derived from commit trailers. That is advisory provenance,
not authentication: a trailer is text anyone can write.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

Currency = Literal["current", "rebased", "stale"]

#: Policy decisions that may stand in for a vendor review. Anything else that
#: makes a PR ineligible for review does not waive it.
POLICY_WAIVABLE_REASONS: frozenset[str] = frozenset({
    "skip_origin",
    "small_pr",
    "has_approval",
    "low_risk_judged",
    "automation_cheap_path",
})

# The family table lives in ``skills/shared/model_independence.py`` so that
# every author/checker independence check (this one, audit-choices) shares one
# rule. The skills root is put on sys.path lazily, the same way
# execution_safety reaches ``shared.active_agents``.
_SKILLS_ROOT = Path(__file__).resolve().parents[2]
if str(_SKILLS_ROOT) not in sys.path:
    sys.path.insert(0, str(_SKILLS_ROOT))

from shared.model_independence import model_family as _model_family  # noqa: E402

# Lower-cased trailer prefix ("<Vendor>-Session:") to the vendor name used by
# the review dispatcher.
_SESSION_TRAILER_VENDOR: dict[str, str] = {
    "claude": "claude_code",
    "codex": "codex",
    "gemini": "gemini",
    "antigravity": "antigravity",
    "grok": "grok",
    "pi": "pi",
}

_SESSION_TRAILER = re.compile(r"^\s*([A-Za-z][A-Za-z0-9_]*)-Session:\s*(\S+)\s*$", re.IGNORECASE)
_COAUTHOR = re.compile(r"^\s*Co-Authored-By:\s*(?P<name>[^<]*?)\s*(?:<(?P<email>[^>]*)>)?\s*$",
                       re.IGNORECASE)

#: ``(vendor, name pattern, email domain)`` for agent co-authors. A name
#: matches case-insensitively at a word start; ``pi`` matches only as the whole
#: name, so ``Pierre`` or ``Pi Patel`` stay human. A co-author matching nothing
#: here is a human and contributes no identity.
_COAUTHOR_VENDORS: tuple[tuple[str, re.Pattern[str], str | None], ...] = (
    ("claude_code", re.compile(r"\bClaude", re.IGNORECASE), "anthropic.com"),
    ("codex", re.compile(r"\b(?:Codex|OpenAI)", re.IGNORECASE), "openai.com"),
    ("grok", re.compile(r"\b(?:Grok|xAI)", re.IGNORECASE), "x.ai"),
    ("gemini", re.compile(r"\bGemini", re.IGNORECASE), None),
    ("antigravity", re.compile(r"\bAntigravity", re.IGNORECASE), None),
    ("pi", re.compile(r"^Pi$", re.IGNORECASE), None),
)
_SHA = re.compile(r"^[0-9a-f]{40}$")
_DIFF_HEADER = re.compile(r"^diff --git a/(.+?) b/(.+)$")

#: Private namespace that keeps fetched PR heads reachable without a branch.
PIN_REF_PREFIX = "refs/merge-pr/pin/"

_AUTHOR_KEYS = ("login", "vendor", "session_id")


@dataclass(frozen=True)
class PinnedRevision:
    """One PR head, the merge-base it was diffed against, and that diff's patch-id."""

    head_sha: str
    merge_base_sha: str
    patch_id: str | None


def family_of(*, vendor: str | None, model: str | None) -> str | None:
    """Return the model family for a reviewer, or None when it is unknown.

    Delegates to :func:`shared.model_independence.model_family`.
    """
    return _model_family(vendor=vendor, model=model)


def _normalize_author(author: Mapping[str, Any] | None) -> dict[str, Any]:
    source = author if isinstance(author, Mapping) else {}
    return {key: source.get(key) or None for key in _AUTHOR_KEYS}


def _identity(vendor: Any, session_id: Any) -> dict[str, Any]:
    return {"vendor": vendor or None, "session_id": session_id or None}


def _dedupe_identities(identities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    for identity in identities:
        if identity["vendor"] and identity not in seen:
            seen.append(identity)
    return seen


def author_identities(author: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Every agent ``{vendor, session_id}`` that authored part of the PR.

    ``author["authors"]`` (from ``derive_author``) lists each commit's identity;
    the single ``author`` identity is always included so a caller that only
    knows the latest commit still gets its check.
    """
    if not isinstance(author, Mapping):
        return []
    identities = [
        _identity(entry.get("vendor"), entry.get("session_id"))
        for entry in author.get("authors") or []
        if isinstance(entry, Mapping)
    ]
    identities.append(_identity(author.get("vendor"), author.get("session_id")))
    return _dedupe_identities(identities)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _same_family(reviewers: list[dict[str, Any]], author: dict[str, Any]) -> bool | None:
    author_family = family_of(vendor=author.get("vendor"), model=None)
    if author_family is None or not reviewers:
        return None
    families = [reviewer.get("family") for reviewer in reviewers]
    if author_family in families:
        return True
    if any(family is None for family in families):
        return None
    return False


def bind(
    review: Mapping[str, Any],
    *,
    revision: PinnedRevision,
    author: Mapping[str, Any] | None,
    now: str | None = None,
) -> dict[str, Any]:
    """Return a copy of ``review`` carrying a ``binding`` block.

    ``revision`` is the pinned revision the reviewers were shown; the binding
    takes its head, merge-base and patch-id together, so it can never pair one
    head with another head's patch-id. Only reviewers whose dispatch succeeded
    are recorded: a failed lane saw nothing and vouches for nothing. The input
    is not modified.
    """
    if not isinstance(revision, PinnedRevision):
        raise TypeError(f"bind() needs a PinnedRevision, got {type(revision).__name__}")
    reviewers: list[dict[str, Any]] = []
    for entry in review.get("vendors") or []:
        if not isinstance(entry, Mapping) or not entry.get("success"):
            continue
        vendor = entry.get("vendor")
        model = entry.get("model_used")
        reviewers.append({
            "vendor": vendor,
            "family": family_of(vendor=vendor, model=model),
            "model": model,
            "agent_id": entry.get("agent_id"),
        })
    normalized_author = _normalize_author(author)
    bound = dict(review)
    bound["binding"] = {
        "head_sha": revision.head_sha,
        "merge_base_sha": revision.merge_base_sha,
        "patch_id": revision.patch_id,
        "reviewers": reviewers,
        "author": normalized_author,
        "authors": author_identities(author),
        "same_family": _same_family(reviewers, normalized_author),
        "bound_at": now or _now(),
    }
    return bound


def bind_unreviewed(
    review: Mapping[str, Any],
    *,
    head_sha: str | None,
    now: str | None = None,
) -> dict[str, Any]:
    """Record the head a policy-waived (never reviewed) result was taken at.

    No revision is pinned, so the record has no merge-base: it is a legacy
    shape that can only ever be ``current`` or ``stale``, never ``rebased``,
    and it names no reviewer, so it never passes ``validate_binding``.
    """
    bound = dict(review)
    bound["binding"] = {
        "head_sha": head_sha,
        "patch_id": None,
        "reviewers": [],
        "author": _normalize_author(None),
        "authors": [],
        "same_family": None,
        "bound_at": now or _now(),
    }
    return bound


def verdict_currency(
    binding: Any,
    live_head_sha: str | None,
    live_revision: PinnedRevision | None,
) -> Currency:
    """Classify a stored binding against the live PR.

    ``current`` when the head is unchanged. ``rebased`` only when the binding
    records a merge-base (legacy records never rebase), ``live_revision``
    describes exactly ``live_head_sha``, and both patch-ids are known and
    equal. ``stale`` otherwise, including when the verdict was never bound.
    """
    if not isinstance(binding, Mapping):
        return "stale"
    stored_head = binding.get("head_sha")
    if not stored_head:
        return "stale"
    if live_head_sha and stored_head == live_head_sha:
        return "current"
    if not binding.get("merge_base_sha"):
        return "stale"
    if not isinstance(live_revision, PinnedRevision) or live_revision.head_sha != live_head_sha:
        return "stale"
    stored_patch = binding.get("patch_id")
    if stored_patch and live_revision.patch_id and stored_patch == live_revision.patch_id:
        return "rebased"
    return "stale"


def stale_reason(binding: Any, live_head_sha: str | None) -> str:
    """Human-readable reason naming the reviewed and the live head."""
    stored = binding.get("head_sha") if isinstance(binding, Mapping) else None
    reviewed = stored[:7] if stored else "unbound"
    live = live_head_sha[:7] if live_head_sha else "unknown"
    return f"stale verdict: reviewed {reviewed}, live {live}"


def independence_violation(binding: Any) -> str | None:
    """Return why the review was not independent of the author, or None.

    Every author identity counts, not just the latest commit's: ``authors``
    lists each commit's ``{vendor, session_id}`` and ``author`` is always
    checked too (bindings written before ``authors`` existed carry only it).
    A reviewer from an author's vendor is accepted only when that author's
    session is known and differs from the reviewer's agent id.
    """
    if not isinstance(binding, Mapping):
        return None
    author = binding.get("author") if isinstance(binding.get("author"), Mapping) else {}
    authors = binding.get("authors") if isinstance(binding.get("authors"), list) else []
    identities = author_identities({**author, "authors": authors})
    for identity in identities:
        reason = _identity_violation(binding, identity["vendor"], identity["session_id"])
        if reason:
            return reason
    return None


def _identity_violation(
    binding: Mapping[str, Any], author_vendor: str, session_id: str | None,
) -> str | None:
    for reviewer in binding.get("reviewers") or []:
        if not isinstance(reviewer, Mapping) or reviewer.get("vendor") != author_vendor:
            continue
        if not session_id:
            return (
                f"review independence cannot be shown: reviewer {author_vendor} shares the "
                "author's vendor and the author session is unknown"
            )
        agent_id = reviewer.get("agent_id")
        if not agent_id:
            return (
                f"review independence cannot be shown: reviewer {author_vendor} shares the "
                "author's vendor and its agent id is unknown"
            )
        if agent_id == session_id:
            return f"self-review: {author_vendor} session {session_id} reviewed its own PR"
    return None


def _message_lines(commit: Mapping[str, Any]) -> list[str]:
    text = "\n".join(
        str(commit.get(key) or "") for key in ("messageHeadline", "messageBody")
    )
    return text.splitlines()


def _session_from_url(value: str) -> str | None:
    segments = [segment for segment in value.split("/") if segment]
    return segments[-1] if segments else None


def _coauthor_vendor(name: str, email: str | None) -> str | None:
    domain = email.rsplit("@", 1)[-1].lower() if email and "@" in email else None
    for vendor, pattern, vendor_domain in _COAUTHOR_VENDORS:
        if pattern.search(name.strip()) or (vendor_domain and domain == vendor_domain):
            return vendor
    return None


def _identities_from_commit(commit: Mapping[str, Any]) -> list[tuple[str, str | None]]:
    """Every agent identity on one commit: session trailers, then co-authors.

    A co-author yields ``(vendor, None)`` only when no session trailer of the
    same vendor is on the commit.
    """
    sessions: list[tuple[str, str | None]] = []
    coauthors: list[str] = []
    for line in _message_lines(commit):
        match = _SESSION_TRAILER.match(line)
        if match:
            vendor = _SESSION_TRAILER_VENDOR.get(match.group(1).lower())
            if vendor:
                sessions.append((vendor, _session_from_url(match.group(2))))
            continue
        coauthor = _COAUTHOR.match(line)
        if coauthor:
            vendor = _coauthor_vendor(coauthor.group("name") or "", coauthor.group("email"))
            if vendor:
                coauthors.append(vendor)
    session_vendors = {vendor for vendor, _ in sessions}
    identities = list(sessions)
    for vendor in coauthors:
        if vendor not in session_vendors and (vendor, None) not in identities:
            identities.append((vendor, None))
    return identities


def derive_author(pr_view: Mapping[str, Any]) -> dict[str, Any]:
    """Derive the PR author from ``gh pr view --json author,commits``.

    Returns ``{login, vendor, session_id, authors}``. ``vendor`` and
    ``session_id`` come from the latest commit carrying an agent trailer (its
    first identity, for display); ``authors`` lists every identity on every
    commit (each ``*-Session:`` trailer and each agent ``Co-Authored-By``),
    de-duplicated in commit order, so independence is checked against all. A PR with no
    trailer is treated as human-authored (vendor and session null, no authors).
    """
    author = pr_view.get("author") if isinstance(pr_view, Mapping) else None
    login = author.get("login") if isinstance(author, Mapping) else None
    result: dict[str, Any] = {"login": login or None, "vendor": None, "session_id": None}
    commits = pr_view.get("commits") if isinstance(pr_view, Mapping) else None
    identities: list[dict[str, Any]] = []
    for commit in commits or []:
        if not isinstance(commit, Mapping):
            continue
        commit_identities = _identities_from_commit(commit)
        if commit_identities:
            result["vendor"], result["session_id"] = commit_identities[0]
            identities.extend(_identity(*identity) for identity in commit_identities)
    result["authors"] = _dedupe_identities(identities)
    return result


def _nonblank_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_binding(binding: Any) -> list[str]:
    """Return the shape errors of a binding block (empty when valid)."""
    if not isinstance(binding, Mapping):
        return ["binding is not an object"]
    errors: list[str] = []
    head_sha = binding.get("head_sha")
    if not isinstance(head_sha, str) or not _SHA.match(head_sha):
        errors.append("binding.head_sha must be a 40-character hex sha")
    if "merge_base_sha" in binding and (
        not isinstance(binding["merge_base_sha"], str) or not _SHA.match(binding["merge_base_sha"])
    ):
        errors.append("binding.merge_base_sha must be a 40-character hex sha when present")
    if "patch_id" not in binding:
        errors.append("binding.patch_id is missing")
    elif binding["patch_id"] is not None and not isinstance(binding["patch_id"], str):
        errors.append("binding.patch_id must be a string or null")
    reviewers = binding.get("reviewers")
    if not isinstance(reviewers, list) or not all(isinstance(r, Mapping) for r in reviewers):
        errors.append("binding.reviewers must be a list of objects")
    elif not reviewers:
        errors.append("binding.reviewers must name at least one reviewer")
    elif any(not _nonblank_str(r.get("vendor")) or "agent_id" not in r for r in reviewers):
        errors.append("binding.reviewers entries need a vendor and an agent_id key")
    author = binding.get("author")
    if not isinstance(author, Mapping) or any(key not in author for key in _AUTHOR_KEYS):
        errors.append("binding.author must be an object with login, vendor and session_id")
    authors = binding.get("authors")
    if authors is not None and (
        not isinstance(authors, list)
        or any(
            not isinstance(entry, Mapping)
            or not _nonblank_str(entry.get("vendor"))
            or "session_id" not in entry
            for entry in authors
        )
    ):
        errors.append("binding.authors must be a list of {vendor, session_id} objects")
    if "same_family" not in binding or binding["same_family"] not in (True, False, None):
        errors.append("binding.same_family must be a boolean or null")
    if not isinstance(binding.get("bound_at"), str):
        errors.append("binding.bound_at must be a string")
    return errors


def patch_id_from_diff(diff_text: str) -> str | None:
    """Return the stable patch-id of a unified diff, or None when uncomputable."""
    if not diff_text or not diff_text.strip():
        return None
    try:
        result = subprocess.run(
            ["git", "patch-id", "--stable"],
            input=diff_text, capture_output=True, text=True, check=False,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    fields = result.stdout.split()
    return fields[0] if fields else None


def _excluded(path: str, patterns: tuple[str, ...]) -> bool:
    return any(
        path.startswith(pattern) if pattern.endswith("/") else path == pattern
        for pattern in patterns
    )


def strip_paths(diff_text: str, patterns: tuple[str, ...]) -> str:
    """Drop every file section of a unified diff whose paths all match ``patterns``.

    A pattern ending in ``/`` matches everything under it.
    """
    if not patterns:
        return diff_text
    kept: list[str] = []
    keep = True
    for line in diff_text.splitlines(keepends=True):
        header = _DIFF_HEADER.match(line.rstrip("\n"))
        if header:
            # Drop a section only when both sides are excluded: a rename
            # across the boundary removes or adds a real path, so it stays.
            keep = not (
                _excluded(header.group(1), patterns) and _excluded(header.group(2), patterns)
            )
        if keep:
            kept.append(line)
    return "".join(kept)


GitRunner = Callable[..., str]


def _git(repo: str | Path, *args: str) -> str:
    """Run git in ``repo``; raise ``CalledProcessError`` on a non-zero exit."""
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, check=True,
    ).stdout


def pin_ref(pr: int) -> str:
    """The private ref that keeps PR ``pr``'s fetched head reachable."""
    return f"{PIN_REF_PREFIX}{int(pr)}"


def drop_pin(pr: int, *, repo: str | Path = ".", git: GitRunner | None = None) -> bool:
    """Delete ``refs/merge-pr/pin/<pr>`` once the PR is merged or closed.

    Best effort: a missing ref or a git failure returns ``False``.
    """
    try:
        (git or _git)(repo, "update-ref", "-d", pin_ref(pr))
    except (subprocess.CalledProcessError, OSError, ValueError):
        return False
    return True


def _pinned_patch_id(
    repo: str | Path,
    merge_base: str,
    head_sha: str,
    exclude: tuple[str, ...] = (),
    *,
    git: GitRunner = _git,
) -> str | None:
    """Patch-id of ``merge_base..head_sha`` with ``exclude`` stripped.

    The one routine every binding, evidence record and live comparison uses,
    so a stored patch-id and a live one are computed the same way.
    """
    return patch_id_from_diff(strip_paths(git(repo, "diff", merge_base, head_sha), tuple(exclude)))


def pin_revision(
    pr: int,
    head_sha: Any,
    *,
    base_ref: str,
    exclude: tuple[str, ...] = (),
    repo: str | Path = ".",
    git: GitRunner = _git,
) -> PinnedRevision | None:
    """Resolve ``head_sha`` of PR ``pr`` into a :class:`PinnedRevision`, or None.

    Fetches the PR head into ``refs/merge-pr/pin/<pr>`` and the base branch
    into its remote-tracking ref, then works on objects by SHA. It never
    checks out, commits, pushes or writes ``refs/heads/*``. The result always
    describes ``head_sha``, even if the PR moved after the fetch. Any git
    failure, a head that did not arrive, or a missing merge-base returns
    None: an unpinnable revision is never treated as a match.
    """
    if not isinstance(head_sha, str) or not _SHA.match(head_sha):
        return None
    tracking = f"refs/remotes/origin/{base_ref}"
    try:
        git(
            repo, "fetch", "--no-tags", "origin",
            f"+refs/pull/{int(pr)}/head:{pin_ref(pr)}",
            f"+refs/heads/{base_ref}:{tracking}",
        )
        git(repo, "cat-file", "-e", f"{head_sha}^{{commit}}")
        merge_base = git(repo, "merge-base", tracking, head_sha).strip()
        if not _SHA.match(merge_base):
            return None
        pid = _pinned_patch_id(repo, merge_base, head_sha, exclude, git=git)
    except (subprocess.CalledProcessError, OSError, ValueError):
        return None
    return PinnedRevision(head_sha=head_sha, merge_base_sha=merge_base, patch_id=pid)
