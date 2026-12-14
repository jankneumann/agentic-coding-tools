"""Principle pointers: resolve archetype ``principles`` ids to their bars.

A principle is one file, ``docs/principles/<id>.md``, whose YAML frontmatter
holds an ``id`` and a checkable ``bar`` (plus fields this module ignores).
``scripts/principle_files.py check`` is the authority on the file format; this
reader takes only what prompt composition needs, because the root ``scripts/``
directory is not shipped in the coordinator image.

The principles directory is located relative to the coordinator code, not to
the archetypes file (tests load copies of the roster from temporary
directories):

1. ``$COORDINATOR_PRINCIPLES_DIR``
2. ``<coordinator root>/docs/principles`` (``/app/docs/principles`` in the image)
3. ``<coordinator root>/../docs/principles`` (the repository checkout)
"""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml

PRINCIPLES_DIR_ENV = "COORDINATOR_PRINCIPLES_DIR"
PRINCIPLES_BLOCK_BUDGET_CHARS = 1200
PRINCIPLES_BLOCK_HEADER = (
    "Principles (read docs/principles/<id>.md before citing one as "
    "`principle: <id>` in a session-log decision):"
)

_COORDINATOR_ROOT = Path(__file__).resolve().parent.parent
_FRONTMATTER_RE = re.compile(r"\A---\n(?P<body>.*?)\n---[ \t]*(?:\n|\Z)", re.DOTALL)


class PrincipleLookupError(ValueError):
    """A listed principle cannot be resolved to a bar."""


@dataclass(frozen=True)
class PrinciplePointer:
    """What an archetype prompt carries for one principle: its id and its bar."""

    id: str
    bar: str


def principles_dir() -> Path | None:
    """Return the first existing principles directory in lookup order, or None."""
    override = os.environ.get(PRINCIPLES_DIR_ENV)
    if override:
        path = Path(override)
        return path if path.is_dir() else None
    for candidate in (
        _COORDINATOR_ROOT / "docs" / "principles",
        _COORDINATOR_ROOT.parent / "docs" / "principles",
    ):
        if candidate.is_dir():
            return candidate
    return None


def _read_bar(path: Path) -> str | None:
    match = _FRONTMATTER_RE.match(path.read_text(encoding="utf-8"))
    if match is None:
        return None
    try:
        meta = yaml.safe_load(match.group("body"))
    except yaml.YAMLError:
        return None
    if not isinstance(meta, dict) or meta.get("id") != path.stem:
        return None
    bar = meta.get("bar")
    if not isinstance(bar, str) or not bar.strip():
        return None
    return " ".join(bar.split())


def resolve_principles(archetype: str, ids: Sequence[str]) -> tuple[PrinciplePointer, ...]:
    """Resolve *ids* for *archetype*; raise :class:`PrincipleLookupError` naming both."""
    if not ids:
        return ()
    directory = principles_dir()
    if directory is None:
        raise PrincipleLookupError(
            f"archetype {archetype!r} lists principles {list(ids)} but no principles "
            f"directory was found (set {PRINCIPLES_DIR_ENV} or ship docs/principles/)"
        )
    pointers: list[PrinciplePointer] = []
    for pid in ids:
        path = directory / f"{pid}.md"
        if not path.is_file():
            raise PrincipleLookupError(
                f"archetype {archetype!r} lists unknown principle {pid!r}: "
                f"no {path.name} in {directory}"
            )
        bar = _read_bar(path)
        if bar is None:
            raise PrincipleLookupError(
                f"archetype {archetype!r} lists principle {pid!r} whose file has no "
                f"readable id/bar frontmatter ({path}); run "
                "`python scripts/principle_files.py check`"
            )
        pointers.append(PrinciplePointer(id=pid, bar=bar))
    return tuple(pointers)


def principles_block(pointers: Sequence[PrinciplePointer]) -> str:
    """Render the prompt block for *pointers*; empty string when there are none."""
    if not pointers:
        return ""
    lines = [PRINCIPLES_BLOCK_HEADER, *(f"- {p.id}: {p.bar}" for p in pointers)]
    return "\n".join(lines)


def principles_block_violation(archetype: str, pointers: Sequence[PrinciplePointer]) -> str | None:
    """Return an error message when the block exceeds the budget, else None."""
    size = len(principles_block(pointers))
    if size > PRINCIPLES_BLOCK_BUDGET_CHARS:
        return (
            f"archetype {archetype!r} principles block is {size} chars; the budget "
            f"is {PRINCIPLES_BLOCK_BUDGET_CHARS} (PRINCIPLES_BLOCK_BUDGET_CHARS)"
        )
    return None
