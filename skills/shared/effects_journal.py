"""Append-only effects journal with replay policies (durable-execution ri-01).

``openspec/changes/<change-id>/effects.jsonl`` records the lifecycle of every
irreversible or externally visible action a change performs (pushes, PR calls,
merges, deploys, notifications). It is authoritative for exactly one question:
*did this effect happen?* It never answers which phase a run is in, which
packages are done, or where a roadmap stands.

This module is the journal's only writer. It is standard library only, because
``skills/shared/`` ships to consumer repositories through ``install.sh``.

Design: ``openspec/changes/add-effects-journal-core-with-replay-policies/design.md``
(D1-D14); guide: ``docs/guides/effects-journal.md``.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = [
    "KEY_VERSION",
    "EffectScope",
    "EffectsJournalError",
    "EntryInvalid",
    "effect_key",
    "operation_digest",
]

KEY_VERSION = 1

_CHANGE_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,127}")
_PHASE_RE = re.compile(r"[A-Z][A-Z0-9_]{0,63}|skill:[a-z0-9][a-z0-9-]{0,63}")
_SKILL_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


# ---------------------------------------------------------------- errors


class EffectsJournalError(Exception):
    """Base class for every journal error."""


class EntryInvalid(EffectsJournalError, ValueError):
    """An input or a journal entry violates the entry contract; nothing was appended."""


# ---------------------------------------------------------------- identity


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_payload_value(value: Any, where: str) -> None:
    """Restrict payload values to types whose canonical JSON text is stable."""
    if value is None or isinstance(value, (str, bool)) or _is_int(value):
        return
    if isinstance(value, float):
        raise EntryInvalid(f"payload value at {where} is a float; floats are not allowed")
    if isinstance(value, list):
        for index, item in enumerate(value):
            _check_payload_value(item, f"{where}[{index}]")
        return
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise EntryInvalid(f"payload key {key!r} at {where} is not a string")
            _check_payload_value(item, f"{where}.{key}")
        return
    raise EntryInvalid(f"payload value at {where} has unsupported type {type(value).__name__}")


def _canonical_json(value: Any) -> str:
    """Sorted keys, compact separators, ASCII-escaped: the identity encoding (D2)."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )


def operation_digest(payload: Mapping[str, Any]) -> str:
    """``sha256:<hex>`` over the canonical JSON of an effect's intended payload.

    The payload itself is never stored. Allowed values are str, int, bool, None,
    lists and str-keyed mappings; a float anywhere raises ``EntryInvalid``. Two
    intended effects that are otherwise identical (two identical comments on
    one issue) must differ in the payload, e.g. ``{"occurrence": 2}``.
    """
    if not isinstance(payload, Mapping):
        raise EntryInvalid("payload must be a mapping")
    _check_payload_value(payload, "payload")
    return "sha256:" + hashlib.sha256(_canonical_json(payload).encode("ascii")).hexdigest()


def effect_key(scope: EffectScope, effect_kind: str, target: str, digest: str) -> str:
    """Deterministic idempotency key for one effect (design D2).

    ``ek1_`` + SHA-256 over the canonical JSON of
    ``[KEY_VERSION, change_id, phase, transition_sequence, effect_kind, target,
    operation_digest]``. Reads no clock, process id, host, directory or random
    source, so a retry of the same effect always reproduces its key.
    """
    identity = [
        KEY_VERSION,
        scope.change_id,
        scope.phase,
        scope.transition_sequence,
        effect_kind,
        target,
        digest,
    ]
    return "ek1_" + hashlib.sha256(_canonical_json(identity).encode("ascii")).hexdigest()


@dataclass(frozen=True)
class EffectScope:
    """Which transition an effect belongs to (design D3).

    ``(change_id, phase, transition_sequence)`` is the work-queue projection's
    transition key; ``transition_sequence`` is the loop state's
    ``total_iterations``.
    """

    change_id: str
    phase: str
    transition_sequence: int

    def __post_init__(self) -> None:
        if not isinstance(self.change_id, str) or not _CHANGE_ID_RE.fullmatch(self.change_id):
            raise EntryInvalid(f"invalid change_id {self.change_id!r}")
        if not isinstance(self.phase, str) or not _PHASE_RE.fullmatch(self.phase):
            raise EntryInvalid(f"invalid phase {self.phase!r}")
        if not _is_int(self.transition_sequence) or self.transition_sequence < 0:
            raise EntryInvalid(
                f"invalid transition_sequence {self.transition_sequence!r}"
            )

    @classmethod
    def from_loop_state(cls, loop_state_path: Path | str) -> EffectScope:
        """Read-only: ``phase = current_phase``, ``transition_sequence = total_iterations``."""
        try:
            raw = json.loads(Path(loop_state_path).read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise EntryInvalid(f"loop state {loop_state_path} is not valid JSON: {exc}") from exc
        if not isinstance(raw, dict):
            raise EntryInvalid(f"loop state {loop_state_path} is not a JSON object")
        return cls(raw.get("change_id"), raw.get("current_phase"), raw.get("total_iterations"))

    @classmethod
    def standalone(cls, change_id: str, skill: str) -> EffectScope:
        """Scope for a skill that runs without a loop state: ``skill:<name>``, sequence 0."""
        if not isinstance(skill, str) or not _SKILL_RE.fullmatch(skill):
            raise EntryInvalid(f"invalid skill name {skill!r}")
        return cls(change_id, f"skill:{skill}", 0)
