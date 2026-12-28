#!/usr/bin/env python3
"""Git worktree lifecycle helper for OpenSpec skills.

Manages worktree creation, teardown, status, detection, heartbeat,
pin/unpin, list, and garbage collection. Outputs machine-parseable
KEY=VALUE lines for shell eval.

Usage:
    python3 "<skill-base-dir>/scripts/worktree.py" setup <change-id> [options]
    python3 "<skill-base-dir>/scripts/worktree.py" teardown <change-id> [options]
    python3 "<skill-base-dir>/scripts/worktree.py" status [<change-id>] [options]
    python3 "<skill-base-dir>/scripts/worktree.py" detect
    python3 "<skill-base-dir>/scripts/worktree.py" heartbeat <change-id> [options]
    python3 "<skill-base-dir>/scripts/worktree.py" list
    python3 "<skill-base-dir>/scripts/worktree.py" pin <change-id> [options]
    python3 "<skill-base-dir>/scripts/worktree.py" unpin <change-id> [options]
    python3 "<skill-base-dir>/scripts/worktree.py" gc [options]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Import the shared environment profile helper. Added to sys.path so the
# import works whether worktree.py is invoked from the main repo, a
# .git-worktrees/ entry, or as a shipped copy under .claude/skills/.
# install.sh syncs skills/shared/ alongside skill dirs (see SHARED_LIBS).
# The ModuleNotFoundError fallback below is defensive — only triggered if
# shared/ is missing from the runtime layout (e.g. an out-of-tree install
# or stripped environment).
try:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
    from shared.environment_profile import EnvironmentProfile, detect  # noqa: E402
except ModuleNotFoundError:
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class IsolationPosture:
        filesystem: bool = False
        network: bool = False

    @dataclass(frozen=True, init=False)
    class EnvironmentProfile:  # type: ignore[no-redef]
        posture: IsolationPosture
        source: str
        details: dict

        def __init__(
            self,
            posture: IsolationPosture | bool | None = None,
            source: str = "unavailable",
            details: dict | None = None,
            *,
            isolation_provided: bool | None = None,
        ) -> None:
            if isinstance(posture, bool):
                if isolation_provided is not None:
                    raise TypeError(
                        "pass positional legacy value or isolation_provided, not both"
                    )
                isolation_provided = posture
                posture = None
            if posture is not None and isolation_provided is not None:
                raise TypeError("pass posture or isolation_provided, not both")
            if posture is None:
                posture = IsolationPosture(
                    filesystem=(
                        False if isolation_provided is None else isolation_provided
                    ),
                    network=False,
                )
            object.__setattr__(self, "posture", posture)
            object.__setattr__(self, "source", source)
            object.__setattr__(self, "details", {} if details is None else details)

        @property
        def isolation_provided(self) -> bool:
            return self.posture.filesystem

    def detect(agent_id: str | None = None, **_kw: object) -> EnvironmentProfile:  # type: ignore[no-redef]
        return EnvironmentProfile()

# ---------------------------------------------------------------------------
# Environment-aware short-circuit
# ---------------------------------------------------------------------------

def _short_circuit_if_isolated(op: str, agent_id: str | None = None) -> EnvironmentProfile | None:
    """Return the detected profile if the caller already has isolation.

    Callers check for a non-None return and emit operation-appropriate
    success output before exiting. A None return means no short-circuit
    applies — proceed with the original behavior.

    Args:
        op: Name of the worktree operation (for diagnostic output).
        agent_id: Optional agent ID to pass to coordinator detection layer.
    """
    profile = detect(agent_id=agent_id)
    if profile.posture.filesystem:
        print(
            f"worktree: skipped {op} (isolation_provided=true, "
            f"source={profile.source})",
            file=sys.stderr,
        )
        return profile
    return None


# ---------------------------------------------------------------------------
# Git helpers
# ---------------------------------------------------------------------------

def run_git(*args: str, cwd: str | None = None, check: bool = True) -> str:
    """Run a git command and return stripped stdout."""
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if check and result.returncode != 0:
        # Include git's stderr in the exception so the caller sees the real error
        msg = f"git {' '.join(args)} failed (exit {result.returncode})"
        if result.stderr.strip():
            msg += f": {result.stderr.strip()}"
        raise subprocess.CalledProcessError(
            result.returncode, result.args, result.stdout, result.stderr,
        )
    return result.stdout.strip()


def _git_ref_exists(main_repo: Path, ref: str) -> bool:
    """Return true when a git ref exists in the repository."""
    result = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", ref],
        cwd=str(main_repo),
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0


def _local_branch_exists(main_repo: Path, branch: str) -> bool:
    return _git_ref_exists(main_repo, f"refs/heads/{branch}")


def _remote_branch_exists(main_repo: Path, branch: str) -> bool:
    return _git_ref_exists(main_repo, f"refs/remotes/origin/{branch}")


def _existing_branch_start_point(main_repo: Path, branch: str) -> str | None:
    """Return the best existing start point for a branch name."""
    if _local_branch_exists(main_repo, branch):
        return branch
    if _remote_branch_exists(main_repo, branch):
        return f"origin/{branch}"
    return None


def _fresh_main(main_repo: Path) -> str:
    """The freshest main ref: ``origin/main`` when the remote ref exists.

    ``setup`` fetches ``origin main`` before choosing a base, but that only moves
    ``refs/remotes/origin/main``. The local ``main`` ref lags whenever another
    session merges, and branching from it put new worktrees behind the merged
    state (#619).
    """
    return "origin/main" if _remote_branch_exists(main_repo, "main") else "main"


def _intended_base(
    main_repo: Path,
    change_id: str,
    agent_id: str | None,
    prefix: str | None,
    branch_prefix: str | None,
) -> str:
    """The ref a branch for this setup should be current with.

    Agent branches belong on their parent feature branch when it exists; every
    other branch (and an agent branch whose parent is gone, e.g. a post-merge
    ``--cleanup``) belongs on the freshest main. Read-only: unlike
    ``_branch_creation_start_point`` this never creates the parent ref.
    """
    if agent_id and branch_prefix != PROTOTYPE_BRANCH_PREFIX:
        parent = _existing_branch_start_point(
            main_repo, resolve_parent_branch(change_id, prefix=prefix)
        )
        if parent:
            return parent
    return _fresh_main(main_repo)


def _has_unique_work(main_repo: Path, branch_ref: str, base: str) -> bool:
    """Whether ``branch_ref`` holds commits whose changes are not in ``base``.

    ``git cherry`` compares patches, not SHAs, so commits that reached main
    through a rebase-merge (same change, new SHA) do not count as unique work.
    A squash-merged branch still does, which errs on the side of keeping it.
    """
    out = run_git("cherry", base, branch_ref, cwd=str(main_repo))
    return any(line.startswith("+") for line in (out or "").splitlines())


def _commits_behind(main_repo: Path, branch_ref: str, base: str) -> int:
    out = run_git("rev-list", "--count", f"{branch_ref}..{base}", cwd=str(main_repo))
    return int((out or "0").strip() or 0)


def _checked_out_in_a_worktree(main_repo: Path, branch: str) -> bool:
    out = run_git("worktree", "list", "--porcelain", cwd=str(main_repo))
    return f"branch refs/heads/{branch}" in (out or "").splitlines()


def _invoking_feature_branch(cwd: str | None, exclude: set[str]) -> str | None:
    """Return the invoking checkout's current branch if it is a viable parent.

    In the coordinated workflow, ``worktree.py setup`` is invoked from the
    feature-branch worktree, so its current branch is the real parent that agent
    branches must start from (its HEAD is the base to preserve). Returns None
    when the checkout is on ``main``, detached, or already on one of the
    ``exclude`` branches (the agent branch itself or the computed parent name),
    leaving the caller to fall back to ``main`` — the correct base for a
    genuinely fresh feature with no prior work.
    """
    if not cwd:
        return None
    try:
        current = (run_git("branch", "--show-current", cwd=cwd) or "").strip()
    except subprocess.CalledProcessError:
        return None
    if not current or current == "main" or current in exclude:
        return None
    return current


def _branch_creation_start_point(
    main_repo: Path,
    change_id: str,
    branch: str,
    agent_id: str | None = None,
    prefix: str | None = None,
    explicit: str | None = None,
    branch_prefix: str | None = None,
    invoking_cwd: str | None = None,
) -> tuple[str, str]:
    """Choose the start point for a newly-created worktree branch.

    Agent branches are integration children, so when the parent feature/session
    branch already exists locally or on origin, the child must start there. This
    prevents merging an agent branch back into the feature branch from dragging
    unrelated commits from main into the feature.
    """
    explicit_branch = (explicit or "").strip()

    existing_same_name = _existing_branch_start_point(main_repo, branch)
    if existing_same_name:
        return existing_same_name, "remote" if existing_same_name.startswith("origin/") else "local"

    if agent_id and branch_prefix != PROTOTYPE_BRANCH_PREFIX:
        parent = resolve_parent_branch(change_id, prefix=prefix)
        parent_start = _existing_branch_start_point(main_repo, parent)
        if parent_start:
            return parent_start, "parent"

        if not explicit_branch:
            # The named parent ref doesn't exist. Fabricating it from main would
            # give the agent branch a stale base and drag main-only commits into
            # the feature PR on merge-back. Prefer the feature branch the operator
            # is actually on (the invoking checkout's HEAD): in the coordinated
            # workflow setup runs from the feature-branch worktree. Fall back to
            # main only when that checkout is on main/detached.
            feature_branch = _invoking_feature_branch(
                invoking_cwd, exclude={branch, parent}
            )
            base = feature_branch or _fresh_main(main_repo)
            source = "parent-created-from-feature" if feature_branch else "parent-created"
            run_git("branch", parent, base, cwd=str(main_repo))
            print(f"PARENT_BRANCH_CREATED={parent} (from {base})", file=sys.stderr)
            return parent, source

    return _fresh_main(main_repo), "main"


def _bring_branch_up_to_base(main_repo: Path, branch: str, base: str) -> None:
    """Fast-forward a stale branch that holds no work of its own; report the rest.

    A same-name branch is reused as-is by design (resuming work), which is how a
    leftover ``--cleanup`` branch from an aborted run once brought a worktree up
    on a month-old tree (#619). The branch is moved only when that is provably
    safe: it has no unique work relative to ``base`` and no worktree has it
    checked out. A branch with its own commits is never touched: a feature
    branch behind main is normal, so it is only reported.
    """
    if branch == base or not _git_ref_exists(main_repo, base):
        return
    try:
        behind = _commits_behind(main_repo, branch, base)
        if behind == 0:
            return
        safe_to_move = not _has_unique_work(
            main_repo, branch, base
        ) and not _checked_out_in_a_worktree(main_repo, branch)
        if safe_to_move:
            run_git("branch", "-f", branch, base, cwd=str(main_repo))
    except subprocess.CalledProcessError as exc:
        # Best-effort: a freshness check must never be what blocks setup.
        print(f"WARNING: could not compare {branch} with {base}: {exc}", file=sys.stderr)
        return
    if safe_to_move:
        for stream in (sys.stdout, sys.stderr):
            print(f"BRANCH_FAST_FORWARDED={base}", file=stream)
        return
    print(f"BRANCH_BEHIND_BASE={behind}")
    print(
        f"WARNING: {branch} is {behind} commit(s) behind {base} and has work of its own "
        "(or is checked out in a worktree); left unchanged. Rebase it if that is not intended.",
        file=sys.stderr,
    )


def _adopt_branch_in_isolated_checkout(args: argparse.Namespace, cwd: str) -> tuple[str, str] | None:
    """Move a harness-provided checkout onto the branch setup would have made.

    Cloud/harness worktrees are already filesystem-isolated, so we do not create
    nested ``.git-worktrees``. Some harnesses, however, create that isolated
    checkout from ``main``. For agent-scoped implementation work, that is not a
    valid base: the child branch must start at the feature/session parent.
    """
    main_repo = resolve_main_repo(cwd)
    change_id: str = args.change_id
    agent_id: str | None = getattr(args, "agent_id", None)
    prefix: str | None = getattr(args, "prefix", None)
    branch_prefix: str | None = getattr(args, "branch_prefix", None)
    explicit: str | None = getattr(args, "branch", None)
    branch = resolve_branch(
        change_id,
        agent_id,
        prefix,
        explicit=explicit,
        branch_prefix=branch_prefix,
    )
    current_branch = run_git("branch", "--show-current", cwd=cwd)
    override = os.environ.get("OPENSPEC_BRANCH_OVERRIDE", "").strip()
    explicit_branch = (explicit or "").strip()

    if not agent_id and not explicit_branch and not override and branch_prefix is None:
        return current_branch, None

    if current_branch == branch:
        return branch, None

    start_point = _existing_branch_start_point(main_repo, branch)
    if start_point:
        run_git("checkout", "-B", branch, start_point, cwd=cwd)
        return branch, f"existing:{start_point}"

    if agent_id and branch_prefix != PROTOTYPE_BRANCH_PREFIX:
        parent = resolve_parent_branch(change_id, prefix=prefix)
        parent_start = _existing_branch_start_point(main_repo, parent)
        if parent_start is None:
            if explicit_branch:
                # Explicit branch workflows outside OpenSpec feature branches
                # may not have a resolvable parent; keep backward-compatible
                # behavior and create from the current checkout below.
                pass
            else:
                print(
                    f"ERROR: isolated checkout is on '{current_branch}', but agent branch "
                    f"'{branch}' must start from parent feature branch '{parent}', which "
                    "does not exist locally or at origin.",
                    file=sys.stderr,
                )
                print(
                    "Hint: push/fetch the feature branch before dispatching sub-agents, "
                    "or set OPENSPEC_BRANCH_OVERRIDE to the actual feature branch.",
                    file=sys.stderr,
                )
                return None
        else:
            if _local_branch_exists(main_repo, branch):
                run_git("checkout", branch, cwd=cwd)
                return branch, "existing-agent"
            run_git("checkout", "-B", branch, parent_start, cwd=cwd)
            return branch, f"parent:{parent_start}"

    if current_branch:
        run_git("checkout", "-B", branch, cwd=cwd)
        return branch, "current"

    return current_branch, None


def resolve_main_repo(cwd: str | None = None) -> Path:
    """Resolve the main repository path, even from inside a worktree."""
    git_common = run_git("rev-parse", "--git-common-dir", cwd=cwd)
    if git_common == ".git":
        return Path(run_git("rev-parse", "--show-toplevel", cwd=cwd))
    # In a worktree: git-common-dir returns /path/to/main/.git
    main_git = git_common.split("/.git")[0]
    return Path(main_git)


# ---------------------------------------------------------------------------
# Path computation
# ---------------------------------------------------------------------------

def worktree_path(
    main_repo: Path,
    change_id: str,
    agent_id: str | None = None,
    prefix: str | None = None,
    sibling: bool = False,
) -> Path:
    """Compute the worktree path under .git-worktrees/.

    Default patterns (sibling=False — nested under <change-id>):
      .git-worktrees/<change-id>/                        (no agent, no prefix)
      .git-worktrees/<change-id>/<agent-id>/             (agent, no prefix)
      .git-worktrees/<prefix>/<change-id>/               (no agent, prefix)
      .git-worktrees/<prefix>/<change-id>/<agent-id>/    (agent + prefix)

    Sibling patterns (sibling=True — agent worktree placed next to <change-id>
    instead of inside it, mirroring the '--' separator used in branch names):
      .git-worktrees/<change-id>--<agent-id>/            (agent, no prefix)
      .git-worktrees/<prefix>/<change-id>--<agent-id>/   (agent + prefix)

    Use sibling=True for sync-point worktrees like cleanup-feature whose
    nested layout would otherwise pollute the parent worktree's `git status`
    with an untracked subdirectory and force a `--force` teardown when both
    worktrees are still alive. Parallel work-package agents stay nested
    (the change-id parent is the natural grouping for related work).

    sibling=True with no agent_id is silently a no-op — there is nothing to
    place as a sibling — and falls through to the default change-id path.
    """
    base = main_repo / ".git-worktrees"
    if prefix:
        base = base / prefix

    if sibling and agent_id:
        return base / f"{change_id}--{agent_id}"

    base = base / change_id
    if agent_id:
        base = base / agent_id
    return base


def default_branch(
    change_id: str,
    agent_id: str | None = None,
    prefix: str | None = None,
) -> str:
    """Compute the default branch name.

    Uses '--' separator between change-id and agent-id to avoid a git
    ref storage limitation: git cannot have both ``refs/heads/a/b`` (a
    branch) and ``refs/heads/a/b/c`` (a sub-path) simultaneously.
    Using '/' would make the feature branch ``openspec/<change-id>``
    conflict with agent branches ``openspec/<change-id>/<agent-id>``.

    Patterns:
      openspec/<change-id>                   (no agent, no prefix)
      openspec/<change-id>--<agent-id>       (agent, no prefix)
      <prefix>/<change-id>                   (no agent, prefix)
      <prefix>/<change-id>--<agent-id>       (agent, prefix)
    """
    if prefix:
        base = f"{prefix}/{change_id}"
    else:
        base = f"openspec/{change_id}"
    if agent_id:
        return f"{base}--{agent_id}"
    return base


PROTOTYPE_BRANCH_PREFIX = "prototype"
_VALID_BRANCH_PREFIXES = frozenset({PROTOTYPE_BRANCH_PREFIX})


def resolve_branch(
    change_id: str,
    agent_id: str | None = None,
    prefix: str | None = None,
    explicit: str | None = None,
    env: dict[str, str] | None = None,
    branch_prefix: str | None = None,
) -> str:
    """Resolve the branch name a caller should use, applying override precedence.

    Resolution proceeds in three steps:

    1. **Explicit override** (highest precedence):
       - ``explicit`` — if passed, used verbatim as the final branch and returned
         immediately, even when ``branch_prefix`` is also set. Useful for callers
         that pre-compose their own fully-qualified task branches and need them
         passed through untouched.

    2. **Branch-prefix scheme** (for prototype variants):
       - When ``branch_prefix='prototype'``, the result is
         ``prototype/<change-id>/<agent-id>`` (with '/' separator, not '--').
         The prototype workflow never creates a parent ``prototype/<change-id>``
         branch, so the git ref-storage limitation that forces '--' for the
         openspec/<change-id> case doesn't apply. ``OPENSPEC_BRANCH_OVERRIDE``
         is intentionally ignored here — the operator's session branch governs
         the parent feature branch (see ``resolve_parent_branch``), but the
         variants still need to land on prototype/* so cleanup-feature can
         find and delete them by pattern.

    3. **Base resolution + agent suffix** (the original two-layer logic):
       - ``OPENSPEC_BRANCH_OVERRIDE`` env var — operator-mandated base branch
         (e.g. Claude cloud harness sets ``claude/fix-branch-mismatch-9P9o1``).
         When set, it replaces the ``openspec/<change-id>`` default as the base.
       - ``default_branch`` namespace — ``<prefix>/<change-id>`` or
         ``openspec/<change-id>``.
       - When ``agent_id`` is provided, ``--<agent-id>`` is appended to the base
         (the '--' separator is required because git cannot have both
         ``refs/heads/a/b`` and ``refs/heads/a/b/c`` simultaneously).

    Passing empty/whitespace strings is treated as "not set" and falls through
    to the next layer. Unknown ``branch_prefix`` values raise ``ValueError``;
    argparse blocks them at the CLI layer via ``choices=`` but library callers
    deserve a loud failure too.
    """
    # Explicit caller-composed branch wins verbatim (skips all composition)
    if explicit:
        return explicit

    if branch_prefix is not None and branch_prefix not in _VALID_BRANCH_PREFIXES:
        raise ValueError(
            f"Unknown branch_prefix={branch_prefix!r}. "
            f"Allowed: {sorted(_VALID_BRANCH_PREFIXES)} or None."
        )

    if branch_prefix == PROTOTYPE_BRANCH_PREFIX:
        # Variants under prototype/<change>/<agent>. '/' is safe here because
        # no parent ``prototype/<change>`` ref is ever created.
        if agent_id:
            return f"{PROTOTYPE_BRANCH_PREFIX}/{change_id}/{agent_id}"
        return f"{PROTOTYPE_BRANCH_PREFIX}/{change_id}"

    environ = env if env is not None else os.environ
    override = (environ.get("OPENSPEC_BRANCH_OVERRIDE") or "").strip()

    # Determine the base branch (the parent feature/session branch)
    if override:
        base = override
    elif prefix:
        base = f"{prefix}/{change_id}"
    else:
        base = f"openspec/{change_id}"

    # Append agent-id suffix for parallel disambiguation (same convention as
    # default_branch — see module docstring for the git ref storage rationale).
    if agent_id:
        return f"{base}--{agent_id}"
    return base


def resolve_parent_branch(
    change_id: str,
    prefix: str | None = None,
    env: dict[str, str] | None = None,
) -> str:
    """Resolve the parent (feature/session) branch WITHOUT an agent suffix.

    This is the branch that agent-scoped sub-branches merge back into. Used by
    ``merge_worktrees.py`` and by ``cleanup-feature`` when it needs to refer to
    the feature branch (for ``gh pr merge``, ``git branch -d``, etc.) as
    distinct from its own ``--cleanup`` agent worktree branch.
    """
    return resolve_branch(change_id, agent_id=None, prefix=prefix, env=env)


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

REGISTRY_FILENAME = ".registry.json"


def _registry_path(main_repo: Path) -> Path:
    return main_repo / ".git-worktrees" / REGISTRY_FILENAME


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_registry(main_repo: Path) -> dict[str, Any]:
    """Load the registry file, returning an empty registry if missing."""
    path = _registry_path(main_repo)
    if not path.is_file():
        return {"version": 1, "entries": []}
    with open(path) as f:
        return json.load(f)  # type: ignore[no-any-return]


def save_registry(main_repo: Path, registry: dict[str, Any]) -> None:
    """Write the registry file atomically (best-effort)."""
    path = _registry_path(main_repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w") as f:
        json.dump(registry, f, indent=2)
        f.write("\n")
    tmp.replace(path)


def find_entry(
    registry: dict[str, Any],
    change_id: str,
    agent_id: str | None = None,
) -> dict[str, Any] | None:
    """Find a registry entry by (change_id, agent_id)."""
    for entry in registry["entries"]:
        if entry["change_id"] == change_id and entry.get("agent_id") == agent_id:
            return entry  # type: ignore[no-any-return]
    return None


def remove_entry(
    registry: dict[str, Any],
    change_id: str,
    agent_id: str | None = None,
) -> bool:
    """Remove a registry entry. Returns True if found and removed."""
    before = len(registry["entries"])
    registry["entries"] = [
        e for e in registry["entries"]
        if not (e["change_id"] == change_id and e.get("agent_id") == agent_id)
    ]
    return len(registry["entries"]) < before


# ---------------------------------------------------------------------------
# Duration parsing
# ---------------------------------------------------------------------------

def parse_duration_hours(duration: str) -> float:
    """Parse a duration string like '24h', '48h', '7d' into hours."""
    m = re.match(r"^(\d+(?:\.\d+)?)\s*(h|d|m)$", duration.strip().lower())
    if not m:
        raise ValueError(f"Invalid duration format: {duration!r}. Use e.g. 24h, 7d, 30m")
    value = float(m.group(1))
    unit = m.group(2)
    if unit == "h":
        return value
    if unit == "d":
        return value * 24
    if unit == "m":
        return value / 60
    raise ValueError(f"Unknown unit: {unit}")  # pragma: no cover


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_setup(args: argparse.Namespace) -> int:
    """Create a worktree for the given change-id.

    Branch resolution precedence (highest to lowest):
      1. ``--branch`` CLI flag (explicit caller override)
      2. ``OPENSPEC_BRANCH_OVERRIDE`` environment variable (operator mandate,
         e.g. when the Claude cloud harness injects a specific branch name)
      3. ``default_branch(change_id, agent_id, prefix)`` — the computed default

    The env var lets operator-mandated branches flow through to every caller of
    ``worktree.py setup`` without each skill needing to know about the override.

    When ``EnvironmentProfile.detect()`` reports ``isolation_provided=True``
    (e.g. a cloud harness ephemeral container), setup short-circuits: it
    emits ``WORKTREE_PATH`` and ``WORKTREE_BRANCH`` pointing at the
    current checkout and skips ``.git-worktrees/`` creation entirely.
    """
    if _short_circuit_if_isolated("setup", agent_id=getattr(args, "agent_id", None)):
        # Emit the in-place checkout values so downstream `eval` + `cd` is a
        # no-op. If the harness created this checkout from main, move it onto
        # the branch setup would have created locally before returning.
        cwd = os.getcwd()
        toplevel = run_git("rev-parse", "--show-toplevel", cwd=cwd)
        adopted = _adopt_branch_in_isolated_checkout(args, cwd)
        if adopted is None:
            return 1
        current_branch, adopted_source = adopted
        print(f"WORKTREE_PATH={toplevel}")
        print(f"WORKTREE_BRANCH={current_branch}")
        if adopted_source:
            print(f"BRANCH_ADOPTED_FROM={adopted_source}", file=sys.stderr)
        print("ISOLATION_PROVIDED=true", file=sys.stderr)
        return 0

    cwd = os.getcwd()
    main_repo = resolve_main_repo(cwd)
    change_id: str = args.change_id
    agent_id: str | None = getattr(args, "agent_id", None)
    prefix: str | None = args.prefix
    branch_prefix: str | None = getattr(args, "branch_prefix", None)
    sibling: bool = bool(getattr(args, "sibling", False))

    branch = resolve_branch(
        change_id, agent_id, prefix,
        explicit=args.branch,
        branch_prefix=branch_prefix,
    )
    if not args.branch and branch != default_branch(change_id, agent_id, prefix):
        # Emit diagnostic so operators can confirm which override took effect
        source = "branch-prefix" if branch_prefix else "env"
        print(f"BRANCH_OVERRIDE_SOURCE={source}", file=sys.stderr)
        print(f"BRANCH_OVERRIDE_VALUE={branch}", file=sys.stderr)

    # Worktree path layout is unaffected by branch_prefix — prototype variants
    # live at .git-worktrees/<change>/<agent>/, the same shape that work-package
    # agents use. The prototype namespace lives only in the branch name.
    # `sibling=True` opts agent worktrees into a peer path next to the change
    # dir; see worktree_path() docstring for the rationale.
    wt_path = worktree_path(main_repo, change_id, agent_id, prefix, sibling=sibling)

    # Check if already in the target worktree
    try:
        current_toplevel = Path(
            run_git("rev-parse", "--show-toplevel", cwd=cwd)
        )
        if current_toplevel == wt_path:
            print(f"WORKTREE_PATH={wt_path}")
            print("ALREADY_EXISTS=true", file=sys.stderr)
            return 0
    except subprocess.CalledProcessError:
        pass

    # Create parent directory
    wt_path.parent.mkdir(parents=True, exist_ok=True)

    # Ensure we have latest main
    run_git("fetch", "origin", "main", cwd=str(main_repo), check=False)

    # Create branch if it doesn't exist. Agent-scoped branches are created from
    # their parent feature branch when available, not from main.
    if not _local_branch_exists(main_repo, branch):
        start_point, start_source = _branch_creation_start_point(
            main_repo,
            change_id,
            branch,
            agent_id=agent_id,
            prefix=prefix,
            explicit=args.branch,
            branch_prefix=branch_prefix,
            invoking_cwd=cwd,
        )
        run_git("branch", branch, start_point, cwd=str(main_repo))
        print(f"BRANCH_CREATED={branch}", file=sys.stderr)
        # On stdout too: the chosen base is what a caller most needs to check,
        # and stderr is easy to lose (#619).
        for stream in (sys.stdout, sys.stderr):
            print(f"BRANCH_START_POINT={start_point}", file=stream)
            print(f"BRANCH_START_SOURCE={start_source}", file=stream)

    _bring_branch_up_to_base(
        main_repo,
        branch,
        _intended_base(main_repo, change_id, agent_id, prefix, branch_prefix),
    )

    # Prune stale worktree entries (e.g., directory was deleted but git still tracks it)
    run_git("worktree", "prune", cwd=str(main_repo), check=False)

    # Create worktree (or reuse)
    already_exists = False
    if wt_path.is_dir():
        already_exists = True
        print("ALREADY_EXISTS=true", file=sys.stderr)
    else:
        try:
            run_git("worktree", "add", str(wt_path), branch, cwd=str(main_repo))
        except subprocess.CalledProcessError as exc:
            # Surface git's actual error message for diagnosis
            stderr = exc.stderr.strip() if exc.stderr else ""
            print(f"ERROR: git worktree add failed: {stderr}", file=sys.stderr)
            raise
        print("CREATED=true", file=sys.stderr)

    # Update registry
    registry = load_registry(main_repo)
    existing = find_entry(registry, change_id, agent_id)
    now = _utcnow_iso()
    # Prototype worktrees auto-pin per D4: they must survive the 24h GC timer
    # because /cleanup-feature is the only thing that should delete them, and
    # the gap between dispatch and cleanup can span days while humans iterate.
    auto_pin = branch_prefix == PROTOTYPE_BRANCH_PREFIX
    if existing:
        existing["last_heartbeat"] = now
        if auto_pin:
            existing["pinned"] = True
    else:
        registry["entries"].append({
            "change_id": change_id,
            "agent_id": agent_id,
            "branch": branch,
            "worktree_path": str(wt_path),
            "created_at": now,
            "last_heartbeat": now,
            "pinned": auto_pin,
        })
    save_registry(main_repo, registry)
    if auto_pin:
        print("AUTO_PINNED=true (branch-prefix=prototype)", file=sys.stderr)

    # Bootstrap the worktree (copy .env, install deps, sync skills)
    bootstrapped = False
    if not args.no_bootstrap and not already_exists:
        # Resolve the co-installed helper from this skill's own directory.  In
        # consumers the skills may live under .claude/skills or .agents/skills,
        # and the main repository need not contain a canonical skills/ tree.
        bootstrap_script = _installed_bootstrap_script()
        if bootstrap_script.is_file():
            print("Bootstrapping worktree...", file=sys.stderr)
            env = os.environ.copy()
            if agent_id:
                env["AGENT_ID"] = agent_id
            # setup's stdout contract is exactly the KEY=value lines printed
            # below, for a caller to `eval "$(...)"`. Route the bootstrap
            # subprocess's own stdout to OUR stderr — left unredirected it
            # inherits our real stdout, so uv's chatty install/build output
            # (uv sends it to stderr, but worktree-bootstrap.sh merges that
            # with `2>&1`) lands ahead of WORKTREE_PATH= et al. in the same
            # stream a caller is about to eval, which is not valid shell and
            # breaks the eval before it ever reaches those assignments.
            result = subprocess.run(
                ["bash", str(bootstrap_script), str(wt_path), str(main_repo)],
                stdout=sys.stderr,
                stderr=sys.stderr,
                check=False,
                env=env,
            )
            bootstrapped = result.returncode == 0
        else:
            print("No bootstrap script found, skipping", file=sys.stderr)

    print(f"WORKTREE_PATH={wt_path}")
    print(f"WORKTREE_BRANCH={branch}")
    print(f"BOOTSTRAPPED={'true' if bootstrapped else 'false'}")
    return 0


def _installed_bootstrap_script() -> Path:
    """Return the bootstrap script co-installed with this module."""
    return Path(__file__).resolve().with_name("worktree-bootstrap.sh")


def _deinit_submodules(wt_path: Path) -> None:
    """Deinit any initialized submodules inside a worktree.

    This is the clean path before ``git worktree remove``. Git refuses to
    remove worktrees that have initialized submodule checkouts, so we
    deinit them first. If deinit fails (e.g., no submodules), we silently
    continue — the caller will handle removal errors.
    """
    try:
        run_git(
            "submodule", "deinit", "-f", "--all",
            cwd=str(wt_path), check=True,
        )
        print("Deinitialized submodules in worktree", file=sys.stderr)
    except subprocess.CalledProcessError:
        pass  # No submodules or deinit failed — proceed to removal


_SUBMODULE_REMOVE_ERROR = "working trees containing submodules cannot be moved or removed"


def cmd_teardown(args: argparse.Namespace) -> int:
    """Remove a worktree for the given change-id.

    If the worktree contains initialized submodules, deinit them first.
    If plain removal still fails with the git-specific "working trees
    containing submodules" error, fall back to ``--force``. Other removal
    errors (dirty tree, conflicting edits) are NOT force-overridden unless
    ``--force`` is explicitly passed.

    ``--force``: Remove the registry entry and best-effort ``git worktree
    remove`` even if the worktree path is dirty, missing, or already deleted.
    Used by ``POST /agents/{id}/kick`` to clear stale entries regardless of
    worktree state.

    Short-circuits to a silent no-op when the caller already has
    filesystem isolation (see ``EnvironmentProfile.detect``).
    """
    if _short_circuit_if_isolated("teardown", agent_id=getattr(args, "agent_id", None)):
        print("REMOVED=skipped")
        return 0

    cwd = os.getcwd()
    main_repo = resolve_main_repo(cwd)
    change_id: str = args.change_id
    agent_id: str | None = getattr(args, "agent_id", None)
    prefix: str | None = args.prefix
    sibling: bool = bool(getattr(args, "sibling", False))
    force: bool = bool(getattr(args, "force", False))

    wt_path = worktree_path(main_repo, change_id, agent_id, prefix, sibling=sibling)

    # Tolerate setups that created the worktree in the OPPOSITE layout.
    # Without this, an operator who set up nested but tears down with
    # --sibling (or vice-versa) would get "No worktree found" and have to
    # manually clean up. Search for the alternate layout when the primary
    # path is missing.
    if not wt_path.is_dir() and agent_id:
        alt_path = worktree_path(
            main_repo, change_id, agent_id, prefix, sibling=not sibling,
        )
        if alt_path.is_dir():
            wt_path = alt_path

    if not wt_path.is_dir():
        if force:
            # --force: registry entry may still exist even if the worktree
            # directory is gone (e.g. after a manual rm). Clear it.
            registry = load_registry(main_repo)
            remove_entry(registry, change_id, agent_id)
            save_registry(main_repo, registry)
            print("REMOVED=true")
            print(f"REMOVED_PATH={wt_path}")
            return 0
        print(f"No worktree found for {change_id}"
              + (f" (agent: {agent_id})" if agent_id else ""),
              file=sys.stderr)
        print("REMOVED=false")
        return 1

    # Deinit submodules first — the clean path when it works
    _deinit_submodules(wt_path)

    # Must run from main repo to remove worktree
    try:
        git_remove_args = ["worktree", "remove"]
        if force:
            git_remove_args.append("--force")
        git_remove_args.append(str(wt_path))
        run_git(*git_remove_args, cwd=str(main_repo))
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").strip()
        if _SUBMODULE_REMOVE_ERROR in stderr:
            # Submodule metadata persists despite deinit — safe to force
            # because teardown only runs after the worktree's branch is
            # already pushed/merged.
            print(
                f"Plain removal blocked by submodule metadata; "
                f"falling back to --force: {stderr}",
                file=sys.stderr,
            )
            run_git(
                "worktree", "remove", "--force", str(wt_path),
                cwd=str(main_repo),
            )
        elif force:
            # --force: log but continue to clear the registry entry
            print(
                f"git worktree remove --force failed (ignored by --force): {stderr}",
                file=sys.stderr,
            )
        else:
            raise  # Other errors deserve operator attention

    # Update registry
    registry = load_registry(main_repo)
    remove_entry(registry, change_id, agent_id)
    save_registry(main_repo, registry)

    print("REMOVED=true")
    print(f"REMOVED_PATH={wt_path}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    """List active worktrees or check a specific one."""
    cwd = os.getcwd()
    main_repo = resolve_main_repo(cwd)
    change_id: str | None = args.change_id
    agent_id: str | None = getattr(args, "agent_id", None)

    if change_id:
        if agent_id:
            # Check specific agent worktree
            wt_path = worktree_path(main_repo, change_id, agent_id)
            if wt_path.is_dir():
                print("EXISTS=true")
                print(f"WORKTREE_PATH={wt_path}")
            else:
                print("EXISTS=false")
                return 1
        else:
            # Check change-level (single agent or list agents)
            wt_path = worktree_path(main_repo, change_id)
            if wt_path.is_dir():
                print("EXISTS=true")
                print(f"WORKTREE_PATH={wt_path}")
            else:
                # Check if any agent worktrees exist under this change
                change_dir = main_repo / ".git-worktrees" / change_id
                if change_dir.is_dir():
                    agents = [d.name for d in change_dir.iterdir() if d.is_dir()]
                    if agents:
                        print("EXISTS=true")
                        print(f"WORKTREE_PATH={change_dir}")
                        print(f"AGENTS={','.join(agents)}")
                    else:
                        print("EXISTS=false")
                        return 1
                else:
                    print("EXISTS=false")
                    return 1
    else:
        output = run_git("worktree", "list", cwd=str(main_repo))
        print(output)
    return 0


def cmd_detect(_args: argparse.Namespace) -> int:
    """Detect if running in a worktree and output context variables."""
    cwd = os.getcwd()
    try:
        git_common = run_git("rev-parse", "--git-common-dir", cwd=cwd)
    except subprocess.CalledProcessError:
        print("IN_WORKTREE=false")
        print(f"MAIN_REPO={cwd}")
        print("OPENSPEC_PATH=openspec")
        return 0

    if git_common == ".git":
        main_repo = run_git("rev-parse", "--show-toplevel", cwd=cwd)
        print("IN_WORKTREE=false")
        print(f"MAIN_REPO={main_repo}")
        print("OPENSPEC_PATH=openspec")
    else:
        main_git = git_common.split("/.git")[0]
        print("IN_WORKTREE=true")
        print(f"MAIN_REPO={main_git}")
        print(f"OPENSPEC_PATH={main_git}/openspec")

    return 0


def cmd_heartbeat(args: argparse.Namespace) -> int:
    """Update the last_heartbeat timestamp for a registered worktree.

    No-op when the caller already has filesystem isolation.
    """
    if _short_circuit_if_isolated("heartbeat", agent_id=getattr(args, "agent_id", None)):
        return 0

    cwd = os.getcwd()
    main_repo = resolve_main_repo(cwd)
    change_id: str = args.change_id
    agent_id: str | None = getattr(args, "agent_id", None)

    registry = load_registry(main_repo)
    entry = find_entry(registry, change_id, agent_id)
    if entry is None:
        print(f"No registry entry for {change_id}"
              + (f" (agent: {agent_id})" if agent_id else ""),
              file=sys.stderr)
        return 1

    entry["last_heartbeat"] = _utcnow_iso()
    save_registry(main_repo, registry)
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    """List all registered worktrees with staleness and pin indicators."""
    cwd = os.getcwd()
    main_repo = resolve_main_repo(cwd)
    registry = load_registry(main_repo)

    json_output = getattr(args, "json_output", False)
    now = datetime.now(timezone.utc)
    stale_threshold_hours = 1.0

    if json_output:
        out = []
        for entry in registry["entries"]:
            hb = datetime.fromisoformat(entry["last_heartbeat"])
            age_hours = (now - hb).total_seconds() / 3600
            out.append({
                "change_id": entry["change_id"],
                "agent_id": entry.get("agent_id"),
                "branch": entry["branch"],
                "worktree_path": entry["worktree_path"],
                "last_heartbeat": entry["last_heartbeat"],
                "pinned": bool(entry.get("pinned")),
                "is_stale": age_hours > stale_threshold_hours,
                "age_hours": round(age_hours, 2),
            })
        print(json.dumps(out, indent=2))
        return 0

    if not registry["entries"]:
        print("No active worktrees registered.")
        return 0

    # Header
    print(f"{'CHANGE_ID':<30} {'AGENT_ID':<15} {'BRANCH':<40} {'STATUS':<20} {'PATH'}")
    print("-" * 130)

    for entry in registry["entries"]:
        hb = datetime.fromisoformat(entry["last_heartbeat"])
        age_hours = (now - hb).total_seconds() / 3600
        status_parts = []
        if entry.get("pinned"):
            status_parts.append("[pinned]")
        if age_hours > stale_threshold_hours:
            status_parts.append(f"[stale {age_hours:.1f}h]")
        else:
            status_parts.append("[active]")
        status = " ".join(status_parts)

        print(
            f"{entry['change_id']:<30} "
            f"{(entry.get('agent_id') or '-'):<15} "
            f"{entry['branch']:<40} "
            f"{status:<20} "
            f"{entry['worktree_path']}"
        )

    return 0


def cmd_pin(args: argparse.Namespace) -> int:
    """Mark a worktree as protected from garbage collection.

    No-op when the caller already has filesystem isolation.
    """
    if _short_circuit_if_isolated("pin", agent_id=getattr(args, "agent_id", None)):
        return 0

    cwd = os.getcwd()
    main_repo = resolve_main_repo(cwd)
    change_id: str = args.change_id
    agent_id: str | None = getattr(args, "agent_id", None)

    registry = load_registry(main_repo)
    entry = find_entry(registry, change_id, agent_id)
    if entry is None:
        print(f"No registry entry for {change_id}"
              + (f" (agent: {agent_id})" if agent_id else ""),
              file=sys.stderr)
        return 1

    entry["pinned"] = True
    save_registry(main_repo, registry)
    print(f"Pinned: {change_id}" + (f"/{agent_id}" if agent_id else ""),
          file=sys.stderr)
    return 0


def cmd_unpin(args: argparse.Namespace) -> int:
    """Remove garbage collection protection from a worktree.

    No-op when the caller already has filesystem isolation.
    """
    if _short_circuit_if_isolated("unpin", agent_id=getattr(args, "agent_id", None)):
        return 0

    cwd = os.getcwd()
    main_repo = resolve_main_repo(cwd)
    change_id: str = args.change_id
    agent_id: str | None = getattr(args, "agent_id", None)

    registry = load_registry(main_repo)
    entry = find_entry(registry, change_id, agent_id)
    if entry is None:
        print(f"No registry entry for {change_id}"
              + (f" (agent: {agent_id})" if agent_id else ""),
              file=sys.stderr)
        return 1

    entry["pinned"] = False
    save_registry(main_repo, registry)
    print(f"Unpinned: {change_id}" + (f"/{agent_id}" if agent_id else ""),
          file=sys.stderr)
    return 0


def cmd_resolve_branch(args: argparse.Namespace) -> int:
    """Print the resolved branch for a change-id without creating a worktree.

    Branch resolution precedence (same as ``cmd_setup``):
      1. ``--branch`` explicit override
      2. Registry entry for (change_id, agent_id) if one exists — preferred,
         because this reflects what was ACTUALLY used at setup time
      3. ``OPENSPEC_BRANCH_OVERRIDE`` env var composed with ``--agent-id`` suffix
      4. ``default_branch(change_id, agent_id, prefix)``

    With ``--parent``, the agent suffix is stripped and the parent (feature /
    session) branch is returned instead. This is what ``cleanup-feature`` uses
    to target ``gh pr merge`` and ``git branch -d`` at the feature branch
    rather than its own ``--cleanup`` worktree sub-branch.

    Shell callers should ``eval`` the output to get ``BRANCH=<value>`` exported.
    """
    cwd = os.getcwd()
    main_repo = resolve_main_repo(cwd)
    change_id: str = args.change_id
    agent_id: str | None = getattr(args, "agent_id", None)
    prefix: str | None = args.prefix
    want_parent: bool = getattr(args, "parent", False)

    # --parent means "ignore agent_id, give me the feature/session branch"
    lookup_agent_id: str | None = None if want_parent else agent_id

    # Registry wins when present — it records the truth of what setup used.
    branch: str | None = None
    source = "default"
    if args.branch:
        branch = args.branch
        source = "explicit"
    else:
        registry = load_registry(main_repo)
        entry = find_entry(registry, change_id, lookup_agent_id)
        if entry and entry.get("branch"):
            branch = entry["branch"]
            source = "registry"
        else:
            # Fall back to the same precedence cmd_setup would apply
            branch = resolve_branch(change_id, lookup_agent_id, prefix)
            source = "env" if os.environ.get("OPENSPEC_BRANCH_OVERRIDE", "").strip() else "default"

    print(f"BRANCH={branch}")
    print(f"BRANCH_SOURCE={source}")
    return 0


def cmd_gc(args: argparse.Namespace) -> int:
    """Remove stale worktrees based on heartbeat age and pin status.

    No-op when the caller already has filesystem isolation — the
    ephemeral container/harness manages its own lifecycle.
    """
    if _short_circuit_if_isolated("gc", agent_id=getattr(args, "agent_id", None)):
        return 0

    cwd = os.getcwd()
    main_repo = resolve_main_repo(cwd)
    force: bool = args.force
    stale_hours = parse_duration_hours(args.stale_after)

    registry = load_registry(main_repo)
    now = datetime.now(timezone.utc)
    removed: list[str] = []
    kept: list[dict[str, Any]] = []

    for entry in registry["entries"]:
        hb = datetime.fromisoformat(entry["last_heartbeat"])
        age_hours = (now - hb).total_seconds() / 3600
        wt = Path(entry["worktree_path"])

        # Orphaned registry entry (directory gone) — always remove
        if not wt.is_dir():
            print(f"Removing orphaned entry: {entry['change_id']}"
                  + (f"/{entry.get('agent_id', '')}" if entry.get("agent_id") else ""),
                  file=sys.stderr)
            removed.append(str(wt))
            continue

        # Not stale — keep
        if age_hours <= stale_hours:
            kept.append(entry)
            continue

        # Pinned and not forced — keep
        if entry.get("pinned") and not force:
            print(f"Skipping pinned: {entry['change_id']}"
                  + (f"/{entry.get('agent_id', '')}" if entry.get("agent_id") else ""),
                  file=sys.stderr)
            kept.append(entry)
            continue

        # Stale (and unpinned, or forced) — remove
        label = entry["change_id"] + (f"/{entry.get('agent_id', '')}" if entry.get("agent_id") else "")
        print(f"Removing stale worktree: {label} (age: {age_hours:.1f}h)",
              file=sys.stderr)
        try:
            run_git("worktree", "remove", str(wt), cwd=str(main_repo))
        except subprocess.CalledProcessError:
            # Force remove if normal remove fails
            try:
                run_git("worktree", "remove", "--force", str(wt), cwd=str(main_repo))
            except subprocess.CalledProcessError as e:
                print(f"Failed to remove {wt}: {e}", file=sys.stderr)
                kept.append(entry)
                continue

        removed.append(str(wt))

        # Prune branch if fully merged
        branch = entry["branch"]
        try:
            run_git(
                "branch", "-d", branch,
                cwd=str(main_repo),
                check=True,
            )
            print(f"Pruned merged branch: {branch}", file=sys.stderr)
        except subprocess.CalledProcessError:
            pass  # Branch not fully merged or doesn't exist — leave it

    registry["entries"] = kept
    save_registry(main_repo, registry)

    print(f"REMOVED_COUNT={len(removed)}")
    if removed:
        print(f"REMOVED_PATHS={','.join(removed)}")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _add_agent_id_flag(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--agent-id", dest="agent_id", default=None,
                        help="Agent identifier for parallel disambiguation")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Git worktree lifecycle helper for OpenSpec skills"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # setup
    setup_parser = subparsers.add_parser("setup", help="Create a worktree")
    setup_parser.add_argument("change_id", help="Change ID or identifier")
    _add_agent_id_flag(setup_parser)
    setup_parser.add_argument(
        "--branch",
        help=(
            "Branch name override. Precedence: --branch > OPENSPEC_BRANCH_OVERRIDE "
            "env var > openspec/<change-id> default."
        ),
    )
    setup_parser.add_argument("--prefix", help="Path prefix (e.g., fix-scrub)")
    setup_parser.add_argument(
        "--branch-prefix",
        dest="branch_prefix",
        choices=sorted(_VALID_BRANCH_PREFIXES),
        default=None,
        help=(
            "Alternate branch namespace. Currently 'prototype' is the only "
            "supported value: it produces 'prototype/<change-id>/<agent-id>' "
            "branches (with '/' separator) and auto-pins the worktree so it "
            "survives the 24h GC timer until /cleanup-feature deletes it. "
            "Wins over OPENSPEC_BRANCH_OVERRIDE for the variant branch but "
            "leaves the parent feature branch untouched."
        ),
    )
    setup_parser.add_argument(
        "--no-bootstrap", action="store_true",
        help="Skip environment bootstrap (deps, .env copy, skills sync)",
    )
    setup_parser.add_argument(
        "--sibling", action="store_true",
        help=(
            "Place the agent worktree as a peer of the change-id dir "
            "(.git-worktrees/<change-id>--<agent-id>/) instead of inside "
            "it. Use for sync-point worktrees like cleanup-feature whose "
            "nested layout would otherwise pollute the parent worktree's "
            "git status with an untracked subdirectory. Requires --agent-id."
        ),
    )
    setup_parser.set_defaults(func=cmd_setup)

    # teardown
    teardown_parser = subparsers.add_parser("teardown", help="Remove a worktree")
    teardown_parser.add_argument("change_id", help="Change ID or identifier")
    _add_agent_id_flag(teardown_parser)
    teardown_parser.add_argument("--prefix", help="Path prefix (e.g., fix-scrub)")
    teardown_parser.add_argument(
        "--sibling", action="store_true",
        help=(
            "Match the layout used at setup time. Teardown automatically "
            "falls back to the alternate layout if the primary path is "
            "missing, so this flag is informational unless you have both "
            "layouts coexisting for the same agent-id."
        ),
    )
    teardown_parser.add_argument(
        "--force", action="store_true",
        help=(
            "Remove the registry entry and best-effort git worktree remove "
            "even if the worktree path is dirty, missing, or already deleted. "
            "Used by POST /agents/{id}/kick to clear stale entries."
        ),
    )
    teardown_parser.set_defaults(func=cmd_teardown)

    # status
    status_parser = subparsers.add_parser("status", help="Check worktree status")
    status_parser.add_argument("change_id", nargs="?", help="Change ID to check")
    _add_agent_id_flag(status_parser)
    status_parser.set_defaults(func=cmd_status)

    # detect
    detect_parser = subparsers.add_parser("detect", help="Detect worktree context")
    detect_parser.set_defaults(func=cmd_detect)

    # resolve-branch
    resolve_parser = subparsers.add_parser(
        "resolve-branch",
        help="Print resolved branch for a change-id (honors registry + env override)",
    )
    resolve_parser.add_argument("change_id", help="Change ID or identifier")
    _add_agent_id_flag(resolve_parser)
    resolve_parser.add_argument("--branch", help="Explicit branch name (bypasses resolution)")
    resolve_parser.add_argument("--prefix", help="Path prefix (e.g., fix-scrub)")
    resolve_parser.add_argument(
        "--parent",
        action="store_true",
        help="Resolve the parent (feature/session) branch, stripping any --agent-id suffix",
    )
    resolve_parser.set_defaults(func=cmd_resolve_branch)

    # heartbeat
    hb_parser = subparsers.add_parser("heartbeat", help="Update heartbeat timestamp")
    hb_parser.add_argument("change_id", help="Change ID")
    _add_agent_id_flag(hb_parser)
    hb_parser.set_defaults(func=cmd_heartbeat)

    # list
    list_parser = subparsers.add_parser("list", help="List registered worktrees")
    list_parser.add_argument(
        "--json", action="store_true", dest="json_output",
        help=(
            "Emit a JSON array of registry entries instead of the human-readable "
            "table. Each entry includes change_id, agent_id, branch, "
            "worktree_path, last_heartbeat, pinned, and is_stale."
        ),
    )
    list_parser.set_defaults(func=cmd_list)

    # pin
    pin_parser = subparsers.add_parser("pin", help="Pin worktree (protect from GC)")
    pin_parser.add_argument("change_id", help="Change ID")
    _add_agent_id_flag(pin_parser)
    pin_parser.set_defaults(func=cmd_pin)

    # unpin
    unpin_parser = subparsers.add_parser("unpin", help="Unpin worktree")
    unpin_parser.add_argument("change_id", help="Change ID")
    _add_agent_id_flag(unpin_parser)
    unpin_parser.set_defaults(func=cmd_unpin)

    # gc
    gc_parser = subparsers.add_parser("gc", help="Remove stale worktrees")
    gc_parser.add_argument("--stale-after", default="24h",
                           help="Duration threshold (e.g., 24h, 48h, 7d)")
    gc_parser.add_argument("--force", action="store_true",
                           help="Remove pinned worktrees too")
    gc_parser.set_defaults(func=cmd_gc)

    parsed = parser.parse_args()
    return parsed.func(parsed)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.strip() if exc.stderr else ""
        cmd_str = " ".join(str(a) for a in exc.cmd) if isinstance(exc.cmd, list) else str(exc.cmd)
        print(f"Error: {cmd_str} failed (exit {exc.returncode})", file=sys.stderr)
        if stderr:
            print(f"  {stderr}", file=sys.stderr)
        sys.exit(exc.returncode)
