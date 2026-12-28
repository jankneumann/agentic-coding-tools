"""Verified-head evidence for a human merge authorization.

When a person approves autopilot's Gate.MERGE they authorize one specific
diff. ``head_evidence`` records that diff as a head SHA plus a stable
patch-id; ``check_evidence`` later decides whether the live PR still carries
the authorized diff, using ri-01's ``verdict_currency`` rule.

The patch-id leaves out autopilot's own bookkeeping for the change
(``loop-state.json`` and ``dispatch-results/``). Answering the gate writes
``loop-state.json``; if that file is committed, the head SHA moves, and a raw
patch-id would move with it, so every autopilot merge would be refused. Any
other change, including to other files in the change directory, still moves
the patch-id.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    # Appended, not inserted: a caller from another skill must not have its
    # own modules shadowed by this directory.
    sys.path.append(_SCRIPTS_DIR)

from verdict_binding import patch_id_from_diff, verdict_currency  # noqa: E402

_DIFF_HEADER = re.compile(r"^diff --git a/(.+?) b/(.+)$")


class EvidenceUnavailable(RuntimeError):
    """The evidence could not be computed (not a repository, unknown ref)."""


def bookkeeping_paths(change_id: str) -> tuple[str, ...]:
    """Path patterns excluded from the evidence patch-id for ``change_id``.

    A pattern ending in ``/`` excludes everything under it.
    """
    root = f"openspec/changes/{change_id}/"
    return (root + "loop-state.json", root + "dispatch-results/")


def _excluded(path: str, patterns: tuple[str, ...]) -> bool:
    return any(
        path.startswith(pattern) if pattern.endswith("/") else path == pattern
        for pattern in patterns
    )


def strip_paths(diff_text: str, patterns: tuple[str, ...]) -> str:
    """Drop every file section of a unified diff whose paths all match ``patterns``."""
    kept: list[str] = []
    keep = True
    for line in diff_text.splitlines(keepends=True):
        header = _DIFF_HEADER.match(line.rstrip("\n"))
        if header:
            # Drop a section only when both sides are bookkeeping: a rename
            # across the boundary removes or adds a real path, so it stays.
            keep = not (
                _excluded(header.group(1), patterns) and _excluded(header.group(2), patterns)
            )
        if keep:
            kept.append(line)
    return "".join(kept)


def diff_patch_id(diff_text: str, change_id: str | None) -> str | None:
    """Stable patch-id of ``diff_text`` without ``change_id``'s bookkeeping."""
    if change_id:
        diff_text = strip_paths(diff_text, bookkeeping_paths(change_id))
    return patch_id_from_diff(diff_text)


def _git(repo: str | Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, check=False,
        )
    except OSError as exc:
        raise EvidenceUnavailable(f"git unavailable: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise EvidenceUnavailable(
            f"git {args[0]} failed: {detail[0] if detail else 'no output'}"
        )
    return result.stdout


def head_evidence(
    repo: str | Path,
    base: str,
    head: str,
    change_id: str,
    *,
    now: str | None = None,
) -> dict[str, Any]:
    """Return ``{head_sha, patch_id, base, bound_at, excluded}`` for ``head``.

    Raises ``EvidenceUnavailable`` when the head or the merge-base cannot be
    resolved. ``patch_id`` is ``None`` when the diff is empty after the
    bookkeeping strip; only an identical head then matches it.
    """
    head_sha = _git(repo, "rev-parse", "--verify", f"{head}^{{commit}}").strip()
    merge_base = _git(repo, "merge-base", base, head_sha).strip()
    diff = _git(repo, "diff", merge_base, head_sha)
    patterns = bookkeeping_paths(change_id)
    return {
        "head_sha": head_sha,
        "patch_id": patch_id_from_diff(strip_paths(diff, patterns)),
        "base": base,
        "bound_at": now or datetime.now(timezone.utc).isoformat(),
        "excluded": list(patterns),
    }


def check_evidence(
    evidence: Any,
    live_head_sha: str | None,
    live_patch_id: str | None,
) -> dict[str, Any]:
    """Classify the live PR against recorded evidence.

    Returns ``{status, currency, reason}``. ``status`` is ``match`` for a
    ``current`` or ``rebased`` head and ``mismatch`` otherwise; ``reason`` is
    set only on a mismatch.
    """
    currency = verdict_currency(evidence, live_head_sha, live_patch_id)
    if currency != "stale":
        return {"status": "match", "currency": currency, "reason": None}
    stored = evidence if isinstance(evidence, Mapping) else {}
    return {
        "status": "mismatch",
        "currency": currency,
        "reason": (
            "verified head mismatch: authorized "
            f"{_short(stored.get('head_sha'))} (patch-id {_short(stored.get('patch_id'))}), "
            f"live {_short(live_head_sha)} (patch-id {_short(live_patch_id)})"
        ),
    }


def _short(value: Any) -> str:
    return value[:7] if isinstance(value, str) and value else "unknown"
