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

import enum
import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from pathlib import Path
from typing import Any

__all__ = [
    "KEY_VERSION",
    "MAX_LINE_BYTES",
    "SCHEMA_VERSION",
    "DEFAULT_REGISTRY",
    "EffectKindRegistry",
    "EffectScope",
    "EffectsJournalError",
    "EntryInvalid",
    "ReplayPolicy",
    "UnknownEffectKind",
    "effect_key",
    "operation_digest",
]

SCHEMA_VERSION = 1
KEY_VERSION = 1
MAX_LINE_BYTES = 4096

_CHANGE_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,127}")
_PHASE_RE = re.compile(r"[A-Z][A-Z0-9_]{0,63}|skill:[a-z0-9][a-z0-9-]{0,63}")
_SKILL_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_KEY_RE = re.compile(r"ek1_[0-9a-f]{64}")
_DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
_KIND_RE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_RESULT_KEY_RE = re.compile(r"[a-z][a-z0-9_]{0,31}")
_ERROR_CODE_RE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_AT_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,9})?(Z|[+-]\d{2}:\d{2})")
# URL userinfo (scheme://user[:password]@host) never reaches a tracked file.
_USERINFO_RE = re.compile(r"://[^/\s@]*@")

_EVENTS = ("requested", "started", "completed", "failed", "cancelled", "quarantined")
_POLICY_NAMES = ("replayable", "verify_then_skip", "never_replay")
_QUARANTINE_REASONS = (
    "never_replay_interrupted",
    "probe_unknown",
    "probe_missing",
    "replay_budget_exhausted",
    "unknown_kind",
    "merge_anomaly",
)
_CANCEL_REASONS = ("aborted", "superseded", "operator_cancelled")
_RESOLUTIONS = ("executed", "verified", "operator")
_OUTCOMES = ("not_performed", "unknown")
_IDENTITY_FIELDS = (
    "schema_version",
    "key",
    "event",
    "change_id",
    "phase",
    "transition_sequence",
    "effect_kind",
    "target",
    "operation_digest",
    "at",
)
_OPTIONAL_FIELDS = (
    "policy",
    "attempt",
    "result",
    "resolution",
    "outcome",
    "error",
    "reason_code",
    "decided_by",
)
# Per event: (required optional-fields, allowed optional-fields). Mirrors the
# schema's allOf branches (design D11).
_EVENT_FIELDS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "requested": (frozenset({"policy"}), frozenset({"policy"})),
    "started": (frozenset({"policy", "attempt"}), frozenset({"policy", "attempt"})),
    "completed": (
        frozenset({"result", "resolution"}),
        frozenset({"result", "resolution", "decided_by"}),
    ),
    "failed": (
        frozenset({"outcome", "error"}),
        frozenset({"outcome", "error", "resolution", "decided_by"}),
    ),
    "cancelled": (frozenset({"reason_code"}), frozenset({"reason_code"})),
    "quarantined": (frozenset({"reason_code", "policy"}), frozenset({"reason_code", "policy"})),
}


# ---------------------------------------------------------------- errors


class EffectsJournalError(Exception):
    """Base class for every journal error."""


class EntryInvalid(EffectsJournalError, ValueError):
    """An input or a journal entry violates the entry contract; nothing was appended."""


class UnknownEffectKind(EffectsJournalError, KeyError):
    """The registry has no policy for an effect kind; nothing was appended (fail closed)."""


# ---------------------------------------------------------------- policies


class ReplayPolicy(enum.IntEnum):
    """Ordered from least to most strict; ``max()`` of two policies is the stricter (D5)."""

    REPLAYABLE = 1
    VERIFY_THEN_SKIP = 2
    NEVER_REPLAY = 3

    @property
    def wire(self) -> str:
        """The policy's name in journal lines (``replayable`` ...)."""
        return self.name.lower()

    @classmethod
    def from_wire(cls, name: str) -> ReplayPolicy:
        for policy in cls:
            if policy.wire == name:
                return policy
        raise EntryInvalid(f"unknown replay policy {name!r}")


@dataclass(frozen=True)
class EffectKindRegistry:
    """Immutable effect-kind -> replay-policy mapping passed to a journal (D5).

    ``with_kinds`` returns an extended copy; there is no module-level mutable
    registry. Unknown kinds fail closed.
    """

    kinds: Mapping[str, ReplayPolicy]

    def __post_init__(self) -> None:
        frozen: dict[str, ReplayPolicy] = {}
        for kind, policy in dict(self.kinds).items():
            if not isinstance(kind, str) or not _KIND_RE.fullmatch(kind):
                raise EntryInvalid(f"invalid effect kind {kind!r}")
            if not isinstance(policy, ReplayPolicy):
                raise EntryInvalid(f"policy for {kind!r} must be a ReplayPolicy")
            frozen[kind] = policy
        object.__setattr__(self, "kinds", MappingProxyType(frozen))

    def policy_for(self, effect_kind: str) -> ReplayPolicy:
        try:
            return self.kinds[effect_kind]
        except KeyError:
            raise UnknownEffectKind(effect_kind) from None

    def knows(self, effect_kind: str) -> bool:
        return effect_kind in self.kinds

    def with_kinds(self, kinds: Mapping[str, ReplayPolicy]) -> EffectKindRegistry:
        return EffectKindRegistry({**self.kinds, **kinds})


# Seed catalog (design D5). ri-02 may loosen a policy only together with the
# probe or proof that justifies it.
DEFAULT_REGISTRY = EffectKindRegistry(
    {
        "git_push": ReplayPolicy.VERIFY_THEN_SKIP,
        "pr_create": ReplayPolicy.VERIFY_THEN_SKIP,
        "pr_merge": ReplayPolicy.VERIFY_THEN_SKIP,
        "pr_update": ReplayPolicy.REPLAYABLE,
        "deploy": ReplayPolicy.NEVER_REPLAY,
        "teardown": ReplayPolicy.NEVER_REPLAY,
        "issue_comment": ReplayPolicy.NEVER_REPLAY,
        "coordinator_mutation": ReplayPolicy.NEVER_REPLAY,
        "notification": ReplayPolicy.NEVER_REPLAY,
    }
)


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


# ---------------------------------------------------------------- entries


def _identity_fields(
    scope: EffectScope, effect_kind: str, target: str, digest: str
) -> dict[str, Any]:
    """The identity part of every line for one effect, including its key."""
    return {
        "key": effect_key(scope, effect_kind, target, digest),
        "change_id": scope.change_id,
        "phase": scope.phase,
        "transition_sequence": scope.transition_sequence,
        "effect_kind": effect_kind,
        "target": target,
        "operation_digest": digest,
    }


def _check_single_line(value: str, what: str, max_length: int, min_length: int = 0) -> None:
    if len(value) < min_length or len(value) > max_length:
        raise EntryInvalid(f"{what} must be {min_length}..{max_length} characters")
    if "\n" in value or "\r" in value:
        raise EntryInvalid(f"{what} must be a single line")
    if _USERINFO_RE.search(value):
        raise EntryInvalid(f"{what} contains URL userinfo; credentials are never recorded")


def _check_pattern(entry: Mapping[str, Any], field: str, pattern: re.Pattern[str]) -> None:
    value = entry[field]
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise EntryInvalid(f"{field} {value!r} does not match {pattern.pattern}")


def _check_result(result: Any) -> None:
    if not isinstance(result, Mapping):
        raise EntryInvalid("result must be an object")
    if len(result) > 8:
        raise EntryInvalid("result holds more than 8 entries")
    for key, value in result.items():
        if not isinstance(key, str) or not _RESULT_KEY_RE.fullmatch(key):
            raise EntryInvalid(f"result key {key!r} does not match {_RESULT_KEY_RE.pattern}")
        if isinstance(value, str):
            _check_single_line(value, f"result value {key!r}", 512)
        elif not (value is None or isinstance(value, bool) or _is_int(value)):
            raise EntryInvalid(
                f"result value {key!r} must be a string, integer, boolean or null"
            )


def _check_error(error: Any) -> None:
    if not isinstance(error, Mapping):
        raise EntryInvalid("error must be an object")
    extra = set(error) - {"code", "exit_code"}
    if extra:
        raise EntryInvalid(f"error carries unexpected fields {sorted(extra)}")
    code = error.get("code")
    if not isinstance(code, str) or not _ERROR_CODE_RE.fullmatch(code):
        raise EntryInvalid(f"error code {code!r} does not match {_ERROR_CODE_RE.pattern}")
    exit_code = error.get("exit_code")
    if exit_code is not None and not _is_int(exit_code):
        raise EntryInvalid("error exit_code must be an integer or null")


def _check_enum(entry: Mapping[str, Any], field: str, allowed: tuple[str, ...]) -> None:
    if field in entry and entry[field] not in allowed:
        raise EntryInvalid(f"{field} {entry[field]!r} is not one of {list(allowed)}")


def _validate_entry(entry: Any) -> None:
    """Structural validation of one journal line; mirrors the JSON Schema (D11).

    Key-to-identity consistency and the line byte limit are module-only rules,
    checked by ``_check_key_matches_identity`` and ``_encode_entry``.
    """
    if not isinstance(entry, Mapping):
        raise EntryInvalid("entry must be a JSON object")
    unknown = set(entry) - set(_IDENTITY_FIELDS) - set(_OPTIONAL_FIELDS)
    if unknown:
        raise EntryInvalid(f"entry carries unknown fields {sorted(unknown)}")
    missing = [f for f in _IDENTITY_FIELDS if f not in entry]
    if missing:
        raise EntryInvalid(f"entry is missing fields {missing}")
    if entry["schema_version"] != SCHEMA_VERSION or not _is_int(entry["schema_version"]):
        raise EntryInvalid(f"schema_version must be {SCHEMA_VERSION}")
    event = entry["event"]
    if event not in _EVENTS:
        raise EntryInvalid(f"event {event!r} is not one of {list(_EVENTS)}")
    _check_pattern(entry, "key", _KEY_RE)
    _check_pattern(entry, "change_id", _CHANGE_ID_RE)
    _check_pattern(entry, "phase", _PHASE_RE)
    sequence = entry["transition_sequence"]
    if not _is_int(sequence) or sequence < 0:
        raise EntryInvalid("transition_sequence must be a non-negative integer")
    _check_pattern(entry, "effect_kind", _KIND_RE)
    if not isinstance(entry["target"], str):
        raise EntryInvalid("target must be a string")
    _check_single_line(entry["target"], "target", 256, min_length=1)
    _check_pattern(entry, "operation_digest", _DIGEST_RE)
    _check_pattern(entry, "at", _AT_RE)

    required, allowed = _EVENT_FIELDS[event]
    present = set(entry) & set(_OPTIONAL_FIELDS)
    if required - present:
        raise EntryInvalid(f"{event} entry is missing {sorted(required - present)}")
    if present - allowed:
        raise EntryInvalid(f"{event} entry may not carry {sorted(present - allowed)}")

    _check_enum(entry, "policy", _POLICY_NAMES)
    _check_enum(entry, "resolution", _RESOLUTIONS)
    _check_enum(entry, "outcome", _OUTCOMES)
    if event == "cancelled":
        _check_enum(entry, "reason_code", _CANCEL_REASONS)
    if event == "quarantined":
        _check_enum(entry, "reason_code", _QUARANTINE_REASONS)
    if "attempt" in entry and (not _is_int(entry["attempt"]) or entry["attempt"] < 1):
        raise EntryInvalid("attempt must be an integer >= 1")
    if "result" in entry:
        _check_result(entry["result"])
    if "error" in entry:
        _check_error(entry["error"])

    operator = entry.get("resolution") == "operator"
    if operator and "decided_by" not in entry:
        raise EntryInvalid("an operator resolution requires decided_by")
    if not operator and "decided_by" in entry:
        raise EntryInvalid("decided_by is allowed only with resolution operator")
    if "decided_by" in entry:
        decided_by = entry["decided_by"]
        if not isinstance(decided_by, str):
            raise EntryInvalid("decided_by must be a string")
        _check_single_line(decided_by, "decided_by", 128, min_length=1)
    if event == "failed" and "resolution" in entry:
        if not operator or entry["outcome"] != "not_performed":
            raise EntryInvalid(
                "a failed entry with a resolution must be an operator not_performed release"
            )


def _check_key_matches_identity(entry: Mapping[str, Any]) -> None:
    """Recompute the key from the line's identity fields (detects hand edits)."""
    scope = EffectScope(entry["change_id"], entry["phase"], entry["transition_sequence"])
    expected = effect_key(scope, entry["effect_kind"], entry["target"], entry["operation_digest"])
    if entry["key"] != expected:
        raise EntryInvalid("key does not match the line's identity fields")


def _build_entry(
    event: str, identity: Mapping[str, Any], at: str, **fields: Any
) -> dict[str, Any]:
    """Assemble and validate one line: identity fields first, then event fields."""
    entry: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "key": identity["key"],
        "event": event,
        "change_id": identity["change_id"],
        "phase": identity["phase"],
        "transition_sequence": identity["transition_sequence"],
        "effect_kind": identity["effect_kind"],
        "target": identity["target"],
        "operation_digest": identity["operation_digest"],
        "at": at,
    }
    for name in _OPTIONAL_FIELDS:
        if name in fields:
            value = fields.pop(name)
            entry[name] = dict(value) if isinstance(value, Mapping) else value
    if fields:
        raise EntryInvalid(f"unknown entry fields {sorted(fields)}")
    _validate_entry(entry)
    return entry


def _encode_entry(entry: Mapping[str, Any]) -> bytes:
    """One ASCII JSON line with its newline, at most ``MAX_LINE_BYTES`` bytes."""
    line = (json.dumps(entry, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")
    if len(line) > MAX_LINE_BYTES:
        raise EntryInvalid(
            f"entry serializes to {len(line)} bytes; the limit is {MAX_LINE_BYTES}"
        )
    return line
