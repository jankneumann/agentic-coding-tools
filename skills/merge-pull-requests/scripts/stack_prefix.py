"""Plan which prefix of a PR stack may land on its stored, SHA-bound verdicts.

A stack is a top node plus every transitive ``depends_on`` ancestor in a merge
plan, ordered dependencies first. ``plan_stack_prefix`` walks it in that order
and keeps the longest contiguous run of nodes that are landable *now*:

* the node is still ``pending`` or ``in_progress``;
* its live head is a full SHA;
* it is a cheap-path automation node (review waived by policy, exactly as
  ``execute_plan.execute_node`` waives it), or its stored ``vendor_verdict``
  passes the total review predicate against the live head and its pinned
  revision and is independent of the live author.

The first node that fails is ``blocked`` with its reason and every later node
is ``unreached``. Stored waivers are not consulted for reviewed nodes:
``execute_node`` honours a stored operator waiver only on a replay of the same
claim, so counting one here would promise a landing that execution would not
deliver.

This module is pure. Callers gather live data and pass it in.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from execution_safety import vendor_review_block_reason
from verdict_binding import PinnedRevision, author_identities, independence_violation

LANDABLE_OUTCOMES = frozenset({"pending", "in_progress"})
CHEAP_PATH_LANDING = "policy waiver: automation cheap path"

_SHA_CHARS = frozenset("0123456789abcdef")


def _is_full_sha(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 40 and set(value) <= _SHA_CHARS


def is_cheap_path(definition: Mapping[str, Any]) -> bool:
    """Mirror of ``execute_node``'s cheap path: review is waived by policy."""
    return (
        definition.get("kind") == "automation"
        or definition.get("remediation_skill") == "none"
    )


def stack_order(plan: Mapping[str, Any], top_pr: int) -> list[dict[str, Any]]:
    """Return the top node and its transitive ancestors, dependencies first.

    Ties are broken by plan node order so the result is deterministic. Raises
    ``ValueError`` for an unknown node or a dependency cycle.
    """
    nodes = {node["pr"]: node for node in plan["nodes"]}
    position = {node["pr"]: index for index, node in enumerate(plan["nodes"])}
    if top_pr not in nodes:
        raise ValueError(f"PR #{top_pr} is not in the merge plan")

    members: set[int] = set()
    pending = [top_pr]
    while pending:
        pr = pending.pop()
        if pr in members:
            continue
        if pr not in nodes:
            raise ValueError(f"stack depends on PR #{pr}, which is not in the merge plan")
        members.add(pr)
        pending.extend(nodes[pr]["definition"].get("depends_on") or [])

    remaining = {
        pr: {dep for dep in nodes[pr]["definition"].get("depends_on") or [] if dep in members}
        for pr in members
    }
    ordered: list[dict[str, Any]] = []
    while remaining:
        ready = [pr for pr, deps in remaining.items() if not deps]
        if not ready:
            raise ValueError("merge plan stack has a dependency cycle: " + ", ".join(
                f"#{pr}" for pr in sorted(remaining)
            ))
        chosen = min(ready, key=position.__getitem__)
        ordered.append(nodes[chosen])
        del remaining[chosen]
        for deps in remaining.values():
            deps.discard(chosen)
    return ordered


def node_block_reason(
    node: Mapping[str, Any],
    live: Mapping[str, Any] | None,
    revision_for: Callable[[], PinnedRevision | None],
) -> tuple[str | None, str]:
    """Return ``(block_reason, landing_basis)`` for one node.

    ``block_reason`` is ``None`` when the node is landable; ``landing_basis``
    then says why. ``revision_for`` pins the live head and is called only when
    the head moved since the verdict was bound.
    """
    state = node["state"]
    outcome = state.get("outcome")
    if outcome not in LANDABLE_OUTCOMES:
        return f"node outcome is {outcome}", ""
    live = live or {}
    live_head = live.get("head_sha")
    if not _is_full_sha(live_head):
        return "live head sha unavailable", ""
    if is_cheap_path(node["definition"]):
        return None, CHEAP_PATH_LANDING

    stored = state.get("vendor_verdict")
    binding = stored.get("binding") if isinstance(stored, Mapping) else None
    live_revision: PinnedRevision | None = None
    if isinstance(binding, Mapping) and binding.get("head_sha") != live_head:
        live_revision = live["revision"] if "revision" in live else revision_for()
    reason = vendor_review_block_reason(
        stored, live_head_sha=live_head, live_revision=live_revision,
    )
    if reason:
        return reason, ""

    author = live.get("author")
    if not isinstance(author, Mapping):
        return "PR author could not be determined", ""
    violation = independence_violation({
        **binding,
        "author": author,
        "authors": author_identities(author),
    })
    if violation:
        return violation, ""
    basis = "current" if binding.get("head_sha") == live_head else "rebased"
    return None, f"verified verdict ({basis})"


def plan_stack_prefix(
    plan: Mapping[str, Any],
    top_pr: int,
    live: Mapping[int, Mapping[str, Any]],
    *,
    revision_for: Callable[[int], PinnedRevision | None] | None = None,
) -> dict[str, Any]:
    """Return ``{top, stack, merged, land, blocked, unreached}`` for a stack.

    ``live`` maps a PR number to ``{head_sha, revision?, author}``. A missing
    ``revision`` is pinned through ``revision_for(pr)`` only when needed; it
    must describe that live ``head_sha``.
    """
    stack = stack_order(plan, top_pr)
    merged: list[int] = []
    land: list[dict[str, Any]] = []
    blocked: dict[str, Any] | None = None
    unreached: list[dict[str, Any]] = []

    for node in stack:
        pr = node["pr"]
        if node["state"].get("outcome") == "merged":
            merged.append(pr)
            continue
        if blocked is not None:
            unreached.append({"pr": pr, "reason": f"blocked below by #{blocked['pr']}"})
            continue
        reason, basis = node_block_reason(
            node,
            live.get(pr),
            lambda pr=pr: revision_for(pr) if revision_for else None,
        )
        if reason:
            blocked = {"pr": pr, "reason": reason}
        else:
            land.append({"pr": pr, "basis": basis})

    return {
        "top": top_pr,
        "stack": [node["pr"] for node in stack],
        "merged": merged,
        "land": land,
        "blocked": blocked,
        "unreached": unreached,
    }
