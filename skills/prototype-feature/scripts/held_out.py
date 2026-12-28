"""Held-out check set for /prototype-feature (arena discipline D2).

The orchestrator writes a small set of acceptance checks before dispatch,
seals it outside every variant worktree, proves no variant prompt reveals
it, and scores it only after every variant has reached a terminal state.

Guarantee (and its limit): the set is never in a prompt, never in a
variant tree, never revealed before scoring, and detectably unchanged.
It is not OS-sandboxed; a variant that searched the filesystem outside
its worktree could read it.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

CHECKS_FILENAME: Final[str] = "checks.json"
TERMINAL_STATUSES: Final[frozenset[str]] = frozenset({"finished", "failed"})
DEFAULT_TIMEOUT_SECONDS: Final[int] = 600

Runner = Callable[[Sequence[str], Path], int]


class HeldOutError(ValueError):
    """Base class for held-out check-set errors."""


class HeldOutLeak(HeldOutError):
    """A variant could see the check set before scoring."""


class HeldOutOrderError(HeldOutError):
    """Scoring was requested before every variant reached a terminal state."""


class HeldOutTampered(HeldOutError):
    """The sealed file no longer matches its recorded digest."""


@dataclass(frozen=True)
class HeldOutCheck:
    """One check: an id, a description, and an argv run without a shell."""

    id: str
    description: str
    command: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.id or not self.id.strip():
            raise HeldOutError("held-out check id must be non-blank")
        if not self.command or not all(isinstance(a, str) and a for a in self.command):
            raise HeldOutError(f"held-out check {self.id!r}: command must be a non-empty argv list")
        object.__setattr__(self, "command", tuple(self.command))

    def to_dict(self) -> dict:
        return {"id": self.id, "description": self.description, "command": list(self.command)}

    @classmethod
    def from_dict(cls, data: Mapping) -> HeldOutCheck:
        command = data.get("command")
        if isinstance(command, str):
            raise HeldOutError(
                f"held-out check {data.get('id')!r}: command must be an argv list, not a shell string"
            )
        return cls(id=str(data.get("id", "")), description=str(data.get("description", "")),
                   command=tuple(command or ()))


@dataclass(frozen=True)
class SealedCheckSet:
    """Seal metadata. ``path`` is the sealed checks.json."""

    path: Path
    sha256: str
    sealed_at: str
    check_ids: tuple[str, ...]

    @property
    def count(self) -> int:
        return len(self.check_ids)

    @property
    def holdout_dir(self) -> Path:
        return self.path.parent


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_checks(path: Path) -> list[HeldOutCheck]:
    """Load a ``--held-out-checks`` file: a JSON list of check objects."""
    data = json.loads(Path(path).read_text())
    if isinstance(data, dict):
        data = data.get("checks", [])
    if not isinstance(data, list):
        raise HeldOutError("held-out checks file must hold a JSON list of checks")
    return [HeldOutCheck.from_dict(item) for item in data]


def seal_check_set(checks: Iterable[HeldOutCheck], holdout_dir: Path) -> SealedCheckSet:
    """Write ``checks.json`` under ``holdout_dir`` and record its digest.

    Refuses an empty set and duplicate ids.
    """
    checks = list(checks)
    if not checks:
        raise HeldOutError("held-out check set is empty")
    ids = [c.id for c in checks]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise HeldOutError(f"duplicate held-out check ids: {dupes}")
    holdout_dir = Path(holdout_dir)
    holdout_dir.mkdir(parents=True, exist_ok=True)
    path = holdout_dir / CHECKS_FILENAME
    path.write_text(json.dumps([c.to_dict() for c in checks], indent=2, sort_keys=True) + "\n")
    return SealedCheckSet(path=path, sha256=_digest(path), sealed_at=_now(), check_ids=tuple(ids))


def _read_sealed(sealed: SealedCheckSet) -> list[HeldOutCheck]:
    if not sealed.path.is_file() or _digest(sealed.path) != sealed.sha256:
        raise HeldOutTampered(
            f"held-out check set at {sealed.path} no longer matches its sealed digest"
        )
    return [HeldOutCheck.from_dict(item) for item in json.loads(sealed.path.read_text())]


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


def _git(cwd: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(  # noqa: S603 - argv list, no shell
            ["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False
        )
    except OSError:
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _common_dir(cwd: Path) -> Path | None:
    raw = _git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(raw).resolve() if raw else None


def assert_source_outside_repo(source: Path, repo: Path) -> None:
    """Raise :class:`HeldOutLeak` if ``source`` sits in a working tree of ``repo``.

    Run on a ``--held-out-checks`` file before sealing. A file inside any
    working tree of the repository (the shared checkout or any worktree) is,
    once tracked, checked out into every variant worktree, so sealing a copy
    would not hide the original. The operator must keep the file outside the
    repository. Both the path as given and its symlink target are checked.
    """
    ours = _common_dir(Path(repo))
    if ours is None:
        raise HeldOutError(f"{repo} is not inside a git repository")
    for candidate in dict.fromkeys((Path(source).absolute(), Path(source).resolve())):
        parent = candidate.parent
        toplevel = _git(parent, "rev-parse", "--show-toplevel") if parent.is_dir() else None
        if toplevel and _common_dir(parent) == ours:
            raise HeldOutLeak(
                f"held-out checks file {candidate} is inside working tree {toplevel} of this "
                "repository, so variant worktrees can see it; "
                "keep held-out checks outside the repository"
            )


def verify_unseen(
    sealed: SealedCheckSet,
    prompts: Mapping[str, str] | Iterable[str],
    worktree_paths: Iterable[Path],
) -> None:
    """Raise :class:`HeldOutLeak` if any variant could see the set.

    Checked before dispatch: no prompt may contain a check id, description,
    command string, or the holdout path, and the holdout directory must sit
    inside no variant worktree.
    """
    for wt in worktree_paths:
        if _is_within(sealed.holdout_dir, Path(wt)):
            raise HeldOutLeak(f"holdout directory {sealed.holdout_dir} is inside worktree {wt}")

    checks = _read_sealed(sealed)
    needles: list[tuple[str, str]] = [
        ("holdout path", str(sealed.holdout_dir)),
        ("holdout path", str(sealed.path)),
    ]
    for c in checks:
        needles.append((f"check id {c.id!r}", c.id))
        if c.description.strip():
            needles.append((f"description of {c.id!r}", c.description.strip()))
        needles.append((f"command of {c.id!r}", " ".join(c.command)))

    items = prompts.items() if isinstance(prompts, Mapping) else enumerate(prompts)
    for key, text in items:
        for label, needle in needles:
            if needle and needle in text:
                raise HeldOutLeak(f"prompt for {key} reveals the held-out {label}")


def default_runner(argv: Sequence[str], cwd: Path) -> int:
    """Run ``argv`` in ``cwd`` without a shell; a timeout counts as failure."""
    try:
        return subprocess.run(  # noqa: S603 - argv list, no shell
            list(argv), cwd=cwd, capture_output=True, timeout=DEFAULT_TIMEOUT_SECONDS, check=False
        ).returncode
    except (subprocess.TimeoutExpired, OSError):
        return 1


def score_held_out(
    sealed: SealedCheckSet,
    variant_status: Mapping[str, str],
    worktrees: Mapping[str, Path],
    runner: Runner | None = None,
) -> dict:
    """Score the sealed set once every variant is ``finished`` or ``failed``.

    Returns ``{"results": {vid: {"passed", "total", "failed"}}, "scored_at"}``.
    A failed variant scores 0 of ``total`` without running anything.
    """
    pending = sorted(v for v, s in variant_status.items() if s not in TERMINAL_STATUSES)
    if pending:
        raise HeldOutOrderError(f"variants not finished yet: {pending}; held-out scoring waits")
    if not variant_status:
        raise HeldOutOrderError("no variants to score")
    checks = _read_sealed(sealed)
    run = runner or default_runner
    total = len(checks)
    results: dict[str, dict] = {}
    for vid in sorted(variant_status):
        if variant_status[vid] == "failed":
            results[vid] = {"passed": 0, "total": total, "failed": [c.id for c in checks]}
            continue
        if vid not in worktrees:
            raise HeldOutError(f"no worktree recorded for finished variant {vid}")
        failed = [c.id for c in checks if run(c.command, Path(worktrees[vid])) != 0]
        results[vid] = {"passed": total - len(failed), "total": total, "failed": failed}
    return {"results": results, "scored_at": _now()}


def held_out_record(sealed: SealedCheckSet, scored: Mapping) -> dict:
    """The arena record's ``held_out`` block (seal metadata plus results)."""
    return {
        "sha256": sealed.sha256,
        "sealed_at": sealed.sealed_at,
        "scored_at": scored["scored_at"],
        "check_ids": list(sealed.check_ids),
        "results": dict(scored["results"]),
    }


__all__ = [
    "CHECKS_FILENAME",
    "HeldOutCheck",
    "HeldOutError",
    "HeldOutLeak",
    "HeldOutOrderError",
    "HeldOutTampered",
    "SealedCheckSet",
    "assert_source_outside_repo",
    "default_runner",
    "held_out_record",
    "load_checks",
    "score_held_out",
    "seal_check_set",
    "verify_unseen",
]
