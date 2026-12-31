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

import argparse
import contextlib
import enum
import fcntl
import hashlib
import json
import os
import re
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, NoReturn

__all__ = [
    "DEFAULT_REPLAY_BUDGET",
    "JOURNAL_FILENAME",
    "KEY_VERSION",
    "MAX_JOURNAL_LINES",
    "MAX_LINE_BYTES",
    "SCHEMA_VERSION",
    "BeginDecision",
    "CancelReason",
    "DEFAULT_REGISTRY",
    "EffectKindRegistry",
    "EffectRecord",
    "EffectScope",
    "EffectInFlight",
    "EffectNotPerformed",
    "EffectQuarantined",
    "EffectState",
    "EffectsJournal",
    "EffectsJournalError",
    "EntryInvalid",
    "Escalation",
    "IllegalTransition",
    "JournalCorrupt",
    "JournalFull",
    "ParkHook",
    "Probe",
    "ProbeResult",
    "ReasonCode",
    "ReplayPolicy",
    "Resolution",
    "UnknownEffectKind",
    "AppendObserver",
    "main",
    "run_effect",
    "effect_key",
    "operation_digest",
]

SCHEMA_VERSION = 1
KEY_VERSION = 1
MAX_LINE_BYTES = 4096
MAX_JOURNAL_LINES = 2000
DEFAULT_REPLAY_BUDGET = 3
JOURNAL_FILENAME = "effects.jsonl"
# The lock directory can be a shared temporary directory: never follow a link there.
_LOCK_FLAGS = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW

EffectState = Literal[
    "requested",
    "started",
    "indeterminate",
    "completed",
    "failed",
    "cancelled",
    "quarantined",
]
ReasonCode = Literal[
    "never_replay_interrupted",
    "probe_unknown",
    "probe_missing",
    "replay_budget_exhausted",
    "unknown_kind",
    "merge_anomaly",
    "journal_full",
]
CancelReason = Literal["aborted", "superseded", "operator_cancelled"]

_CHANGE_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,127}")
_PHASE_RE = re.compile(r"[A-Z][A-Z0-9_]{0,63}|skill:[a-z0-9][a-z0-9-]{0,63}")
_SKILL_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_KEY_RE = re.compile(r"ek1_[0-9a-f]{64}")
_DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
_KIND_RE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_RESULT_KEY_RE = re.compile(r"[a-z][a-z0-9_]{0,31}")
_ERROR_CODE_RE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_AT_RE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,9})?(Z|[+-][0-9]{2}:[0-9]{2})"
)
# URL userinfo (scheme://user[:password]@host) never reaches a tracked file.
_USERINFO_RE = re.compile(r"://[^/\s@]*@")
# Line breaks, and escape sequences that could change what an operator's terminal shows.
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")

_EVENTS = (
    "requested",
    "started",
    "completed",
    "failed",
    "cancelled",
    "quarantined",
    "parked",
)
_POLICY_NAMES = ("replayable", "verify_then_skip", "never_replay")
_QUARANTINE_REASONS = (
    "never_replay_interrupted",
    "probe_unknown",
    "probe_missing",
    "replay_budget_exhausted",
    "unknown_kind",
    "merge_anomaly",
    "journal_full",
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
    "history_digest",
)
# Per event: (required optional-fields, allowed optional-fields). Mirrors the
# schema's allOf branches (design D11).
_EVENT_FIELDS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "requested": (frozenset({"policy"}), frozenset({"policy"})),
    "started": (frozenset({"policy", "attempt"}), frozenset({"policy", "attempt"})),
    "completed": (
        frozenset({"attempt", "result", "resolution"}),
        frozenset({"attempt", "result", "resolution", "decided_by", "history_digest"}),
    ),
    "failed": (
        frozenset({"attempt", "outcome", "error"}),
        frozenset(
            {"attempt", "outcome", "error", "resolution", "decided_by", "history_digest"}
        ),
    ),
    "cancelled": (frozenset({"reason_code"}), frozenset({"reason_code"})),
    "quarantined": (
        frozenset({"attempt", "reason_code", "policy"}),
        frozenset({"attempt", "reason_code", "policy"}),
    ),
    "parked": (frozenset({"history_digest"}), frozenset({"history_digest"})),
}


# ---------------------------------------------------------------- errors


class EffectsJournalError(Exception):
    """Base class for every journal error."""


class EntryInvalid(EffectsJournalError, ValueError):
    """An input or a journal entry violates the entry contract; nothing was appended."""


class JournalCorrupt(EffectsJournalError):
    """A line other than a torn tail is invalid. Reads and writes refuse; nothing is repaired."""

    def __init__(self, line_number: int, detail: str) -> None:
        super().__init__(f"effects journal is corrupt at line {line_number}: {detail}")
        self.line_number = line_number


class JournalFull(EffectsJournalError):
    """The journal already holds ``MAX_JOURNAL_LINES`` lines; nothing was appended."""


class IllegalTransition(EffectsJournalError):
    """The requested event is not legal from the effect's current state; nothing was appended."""


class UnknownEffectKind(EffectsJournalError, KeyError):
    """The registry has no policy for an effect kind; nothing was appended (fail closed)."""


class EffectInFlight(EffectsJournalError):
    """A live process holds the effect lock; nothing was executed or appended."""


class EffectQuarantined(EffectsJournalError):
    """The effect is quarantined; nothing was executed. Carries the named escalation."""

    def __init__(self, escalation: Escalation, warnings: tuple[str, ...] = ()) -> None:
        super().__init__(escalation.text)
        self.escalation = escalation
        self.warnings = tuple(warnings)


class EffectNotPerformed(Exception):
    """Raised by an execute callable to assert the effect definitively did not happen."""

    def __init__(self, code: str, exit_code: int | None = None) -> None:
        if not isinstance(code, str) or not _ERROR_CODE_RE.fullmatch(code):
            raise EntryInvalid(f"error code {code!r} does not match {_ERROR_CODE_RE.pattern}")
        if exit_code is not None and not _is_int(exit_code):
            raise EntryInvalid("exit_code must be an integer or None")
        super().__init__(code if exit_code is None else f"{code} (exit {exit_code})")
        self.code = code
        self.exit_code = exit_code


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
    """Sorted keys, compact separators, ASCII-escaped: the identity encoding (D2).

    Callers check the value first, so ``default`` only ever sees a ``Mapping``
    that is not a ``dict``.
    """
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
        default=dict,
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
        # Untyped on purpose: __post_init__ validates each value and raises EntryInvalid.
        change_id: Any = raw.get("change_id")
        phase: Any = raw.get("current_phase")
        sequence: Any = raw.get("total_iterations")
        return cls(change_id, phase, sequence)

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
    if _CONTROL_RE.search(value):
        raise EntryInvalid(f"{what} must be a single line without control characters")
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
    if "attempt" in entry:
        # A merge anomaly can quarantine an effect that never started; its
        # quarantine and release lines then name attempt 0.
        may_be_zero = event == "quarantined" or entry.get("resolution") == "operator"
        minimum = 0 if may_be_zero else 1
        if not _is_int(entry["attempt"]) or entry["attempt"] < minimum:
            raise EntryInvalid(f"attempt must be an integer >= {minimum}")
    if "result" in entry:
        _check_result(entry["result"])
    if "error" in entry:
        _check_error(entry["error"])

    operator = entry.get("resolution") == "operator"
    for name in ("decided_by", "history_digest"):
        if operator and name not in entry:
            raise EntryInvalid(f"an operator resolution requires {name}")
        if not operator and name in entry and event != "parked":
            raise EntryInvalid(f"{name} is allowed only with resolution operator")
    if "history_digest" in entry:
        _check_pattern(entry, "history_digest", _DIGEST_RE)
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


# ---------------------------------------------------------------- fold


_UNRESOLVED = ("started", "indeterminate")
_KEY_FIELDS = (
    "key",
    "change_id",
    "phase",
    "transition_sequence",
    "effect_kind",
    "target",
    "operation_digest",
)


@dataclass(frozen=True)
class EffectRecord:
    """The folded state of one effect key (design D1)."""

    key: str
    scope: EffectScope
    effect_kind: str
    target: str
    operation_digest: str
    state: EffectState
    policy: ReplayPolicy | None
    attempts: int
    result: Mapping[str, Any] | None
    reason_code: str | None
    # Names the lines this record was read from. A decision made on the record
    # counts only while the journal still holds exactly those lines (D8).
    history_digest: str


@dataclass(frozen=True)
class Escalation:
    """The named escalation a quarantined effect carries (design D9)."""

    name: Literal["effect_quarantined"]
    key: str
    effect_kind: str
    target: str
    policy: ReplayPolicy
    reason_code: ReasonCode
    text: str


def _escalation(
    identity: Mapping[str, Any], policy: ReplayPolicy | None, reason_code: str
) -> Escalation:
    kind, target, key = identity["effect_kind"], identity["target"], identity["key"]
    return Escalation(
        name="effect_quarantined",
        key=key,
        effect_kind=kind,
        target=target,
        policy=policy or ReplayPolicy.NEVER_REPLAY,
        reason_code=reason_code,  # type: ignore[arg-type]
        text=f"effect_quarantined: {kind} on {target} (key {key[:12]}): {reason_code}",
    )


@dataclass(frozen=True)
class BeginDecision:
    """What ``begin`` decided; only ``execute`` appended a ``started`` line."""

    action: Literal["execute", "skip", "resolve_first", "in_flight", "blocked"]
    key: str
    attempt: int | None
    result: Mapping[str, Any] | None
    escalation: Escalation | None
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class Resolution:
    """The outcome of resolving one interrupted effect; ``rerun`` appends nothing."""

    action: Literal["rerun", "completed", "quarantined", "in_flight"]
    record: EffectRecord
    escalation: Escalation | None
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class ProbeResult:
    """A probe's answer about the world: ``present`` (with its result), ``absent``, ``unknown``."""

    status: Literal["present", "absent", "unknown"]
    result: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.status not in ("present", "absent", "unknown"):
            raise EntryInvalid(f"probe status {self.status!r} is not present/absent/unknown")

    @classmethod
    def present(cls, result: Mapping[str, Any] | None = None) -> ProbeResult:
        return cls("present", result if result is not None else {})

    @classmethod
    def absent(cls) -> ProbeResult:
        return cls("absent")

    @classmethod
    def unknown(cls) -> ProbeResult:
        return cls("unknown")


Probe = Callable[[EffectRecord], ProbeResult]
# Called until a ``parked`` line records its success; must tolerate a repeat (D9).
ParkHook = Callable[[Escalation], None]
# Called with a copy of each line after it is durable; never alters the journal (D12).
AppendObserver = Callable[[Mapping[str, Any]], None]


@dataclass
class _Rec:
    identity: dict[str, Any]
    state: str | None = None
    policy: ReplayPolicy | None = None
    started_policy: ReplayPolicy | None = None
    attempts: int = 0
    result: dict[str, Any] | None = None
    reason_code: str | None = None
    # False while a quarantine exists only in the fold (a merge anomaly with no
    # ``quarantined`` line of its own yet).
    quarantine_recorded: bool = False
    # Whether a ``parked`` line acknowledges the current quarantine.
    parked: bool = False
    # This key's distinct lines so far, without their newline. ``parked`` lines
    # are left out: they change nothing an operator decides on.
    lines: set[bytes] = field(default_factory=set)

    def history_digest(self) -> str:
        """Names the lines a decision was made on; merge order does not matter."""
        return "sha256:" + hashlib.sha256(b"\n".join(sorted(self.lines))).hexdigest()

    @property
    def anomaly_unrecorded(self) -> bool:
        return self.state == "quarantined" and not self.quarantine_recorded

    @property
    def awaits_park(self) -> bool:
        return self.state == "quarantined" and self.quarantine_recorded and not self.parked

    def freeze(self) -> EffectRecord:
        ident = self.identity
        return EffectRecord(
            key=ident["key"],
            scope=EffectScope(ident["change_id"], ident["phase"], ident["transition_sequence"]),
            effect_kind=ident["effect_kind"],
            target=ident["target"],
            operation_digest=ident["operation_digest"],
            state=self.state,  # type: ignore[arg-type]
            policy=self.policy,
            attempts=self.attempts,
            result=MappingProxyType(dict(self.result)) if self.result is not None else None,
            reason_code=self.reason_code,
            history_digest=self.history_digest(),
        )


@dataclass
class _Fold:
    records: dict[str, _Rec] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    line_count: int = 0
    good_end: int = 0
    torn: bool = False
    # The last line is complete except for its newline.
    unterminated: bool = False
    # The distinct complete lines, without their newline.
    raw_lines: set[bytes] = field(default_factory=set)


def _next_state(rec: _Rec, entry: Mapping[str, Any]) -> str | None:
    """The state ``entry`` moves a key to, or None when the move is illegal (D1).

    Every line that closes an attempt names it. A line merged in from an older
    attempt therefore never decides the outcome of a newer one (D8). An operator
    release also names the history it was decided on: a line merged in before it
    is one the operator never saw.
    """
    event = entry["event"]
    state = rec.state
    if event == "parked":
        return None  # moves no effect; ``_advance`` handles it
    if event == "requested":
        return "requested" if state in (None, "cancelled") else None
    if event == "cancelled":
        return "cancelled" if state == "requested" else None
    if event == "started":
        allowed = (None, "requested", "cancelled", "failed", *_UNRESOLVED)
        return "started" if state in allowed and entry["attempt"] == rec.attempts + 1 else None
    if entry["attempt"] != rec.attempts:
        return None
    if event == "quarantined":
        records_anomaly = rec.anomaly_unrecorded and entry["reason_code"] == "merge_anomaly"
        return "quarantined" if state in _UNRESOLVED or records_anomaly else None
    if entry.get("resolution") == "operator":
        decided_here = entry["history_digest"] == rec.history_digest()
        return event if state == "quarantined" and decided_here else None
    if state not in _UNRESOLVED:
        return None
    if event == "failed":
        if entry["outcome"] == "unknown":
            return "indeterminate"
        # The writer records one outcome per attempt, so a second one was merged
        # in. Two hosts that disagree are no proof that nothing happened.
        return "failed" if state == "started" else None
    return event


def _apply(rec: _Rec, entry: Mapping[str, Any], new_state: str) -> None:
    event = entry["event"]
    rec.state = new_state
    rec.parked = False
    if "policy" in entry:
        rec.policy = ReplayPolicy.from_wire(entry["policy"])
    if event == "started":
        rec.attempts += 1
        rec.started_policy = rec.policy
        rec.result = None
        rec.reason_code = None
    elif event == "completed":
        rec.result = dict(entry["result"])
        rec.reason_code = None
    elif event in ("cancelled", "quarantined"):
        rec.reason_code = entry["reason_code"]
        rec.quarantine_recorded = event == "quarantined"
    else:
        rec.reason_code = None


def _advance(rec: _Rec, entry: Mapping[str, Any], raw: bytes) -> bool:
    """Make ``raw`` the key's next line; False when it is illegal, which quarantines (D8).

    A ``parked`` line counts only for the quarantine it names. Any other one is
    stale after a merge and ignored, unless the lines before it are missing.
    """
    if entry["event"] == "parked" and rec.state is not None:
        if rec.awaits_park and entry["history_digest"] == rec.history_digest():
            rec.parked = True
        return True
    new_state = _next_state(rec, entry)
    rec.lines.add(raw)
    if new_state is not None:
        _apply(rec, entry, new_state)
        return True
    if entry["event"] == "started":
        # Its number is taken: a late outcome of it must not close a new attempt.
        rec.attempts = max(rec.attempts, entry["attempt"])
    if rec.state != "quarantined" or entry.get("resolution") == "operator":
        # A refused verdict reopens the quarantine, so it is recorded again.
        rec.quarantine_recorded = False
    # Whoever was told about the quarantine did not know this line.
    rec.parked = False
    rec.state = "quarantined"
    rec.reason_code = "merge_anomaly"
    return False


def _appended(rec: _Rec, entry: Mapping[str, Any]) -> EffectRecord:
    """The record with the just written ``entry``, exactly as a fold would show it.

    Reading the journal again instead could already show another checkout.
    """
    _advance(rec, entry, _encode_entry(entry)[:-1])
    return rec.freeze()


def _is_torn(tail: bytes) -> bool:
    """Whether a last line without a newline is a partial append (D7).

    A cut-off JSON object never parses, and the writer never starts a line over
    the byte limit. Anything else is a whole line and is checked like one:
    skipping it could forget that an effect was started.
    """
    if len(tail) >= MAX_LINE_BYTES:
        return False
    try:
        json.loads(tail)
    except ValueError:
        return True
    except RecursionError:
        return False
    return False


def _fold_bytes(data: bytes) -> _Fold:
    """Fold a journal's bytes into per-key records (D1, D7, D8)."""
    fold = _Fold()
    lines = data.split(b"\n")
    tail = lines.pop()
    fold.good_end = len(data) - len(tail)
    if tail:
        if _is_torn(tail):
            fold.torn = True
        else:
            fold.unterminated = True
            lines.append(tail)
    fold.line_count = len(lines)
    for number, raw in enumerate(lines, start=1):
        if len(raw) + 1 > MAX_LINE_BYTES:
            raise JournalCorrupt(
                number, f"{len(raw) + 1} bytes long; the limit is {MAX_LINE_BYTES}"
            )
        try:
            entry = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise JournalCorrupt(number, f"not valid JSON ({exc})") from None
        try:
            _validate_entry(entry)
            _check_key_matches_identity(entry)
        except EntryInvalid as exc:
            raise JournalCorrupt(number, str(exc)) from None
        if raw in fold.raw_lines:
            continue  # identical duplicate, e.g. from a union merge
        fold.raw_lines.add(raw)
        key = entry["key"]
        rec = fold.records.get(key)
        if rec is None:
            rec = fold.records[key] = _Rec(identity={name: entry[name] for name in _KEY_FIELDS})
        if rec.state == "completed":
            if entry["event"] != "parked":
                fold.warnings.append(
                    f"merge_anomaly: line {number}: {entry['event']} after completed for "
                    f"{key[:12]}; completed is kept"
                )
            continue
        before = f"{rec.state or 'nothing'} (attempt {rec.attempts})"
        # A run records one outcome. A probe or an operator may settle an unknown
        # one, but a second one from the run itself was merged in.
        second_outcome = rec.state == "indeterminate" and entry.get("resolution") == "executed"
        if _advance(rec, entry, raw):
            if second_outcome:
                fold.warnings.append(
                    f"merge_anomaly: line {number}: completed after an unknown outcome of the "
                    f"same attempt for {key[:12]}; completed is kept"
                )
        else:
            fold.warnings.append(
                f"merge_anomaly: line {number}: {entry['event']} is illegal after "
                f"{before} for {key[:12]}; quarantined"
            )
    if fold.torn:
        fold.warnings.append(
            f"torn_tail: line {fold.line_count + 1} is incomplete and was skipped"
        )
    return fold


def _is_open(fold: _Fold, started: Mapping[str, Any]) -> bool:
    """Whether exactly this ``started`` entry is its effect's open attempt.

    The attempt number alone is not enough: another branch can hold its own
    attempt with the same number.
    """
    rec = fold.records.get(started["key"])
    return (
        rec is not None
        and rec.state in _UNRESOLVED
        and rec.attempts == started["attempt"]
        and _encode_entry(started)[:-1] in rec.lines
    )


# The most lines each state may still need until its effect is closed (D10):
# failed(unknown), quarantined, release.
_CLOSING_LINES = {"requested": 1, "started": 3, "indeterminate": 2}


def _closing_lines(rec: _Rec) -> int:
    if rec.state == "quarantined":
        return 1 if rec.quarantine_recorded else 2
    return _CLOSING_LINES.get(rec.state or "", 0)


def _lines_needed(fold: _Fold, entry: Mapping[str, Any]) -> int:
    """Free lines ``entry`` requires: itself, plus room to close every open effect.

    An opening line pays for that room and a closing line uses it up, so an
    effect that was allowed to start can always have its outcome recorded. A
    ``parked`` line closes nothing and may not take that room either. Recording
    a merge anomaly changes nothing in the fold, so it must leave that room and a
    line for its own release.
    """
    event = entry["event"]
    if event == "quarantined":
        rec = fold.records.get(entry["key"])
        if rec is None or not rec.anomaly_unrecorded:
            return 1
        return sum(_closing_lines(r) for r in fold.records.values())
    if event == "parked":
        return 1 + sum(_closing_lines(r) for r in fold.records.values())
    if event not in ("requested", "started"):
        return 1
    return _opening_lines_needed(fold, event, entry["key"])


def _opening_lines_needed(fold: _Fold, event: str, key: str) -> int:
    others = sum(_closing_lines(r) for other, r in fold.records.items() if other != key)
    return 1 + _CLOSING_LINES[event] + others


# ---------------------------------------------------------------- locks


def _git_dir_for(start: Path) -> Path | None:
    """The per-worktree git directory above ``start``, or None outside a repository."""
    for directory in (start, *start.parents):
        dot_git = directory / ".git"
        if dot_git.is_dir():
            return dot_git
        if dot_git.is_file():
            try:
                text = dot_git.read_text(encoding="utf-8").strip()
            except OSError:
                return None
            if text.startswith("gitdir:"):
                git_dir = Path(text[len("gitdir:"):].strip())
                return git_dir if git_dir.is_absolute() else (directory / git_dir).resolve()
            return None
    return None


def _default_lock_dir(journal_path: Path) -> Path:
    """``<git-dir>/effects-journal``; outside git ``.effects-journal`` beside the journal (D4).

    Never the temp directory: processes with another ``TMPDIR`` would not share the lock.
    """
    git_dir = _git_dir_for(journal_path.parent)
    if git_dir is not None and git_dir.is_dir():
        return git_dir / "effects-journal"
    return journal_path.parent / ".effects-journal"


# ---------------------------------------------------------------- journal


_AT_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime(_AT_FORMAT)


def _next_microsecond(at: str) -> str:
    moment = datetime.fromisoformat(at).astimezone(timezone.utc)
    return (moment + timedelta(microseconds=1)).strftime(_AT_FORMAT)


class _NotCurrent(IllegalTransition):
    """The attempt this instance executes is not the journal's open attempt any more."""


class _StateChanged(Exception):
    """Internal: the state moved between the unlocked fold and the locked append."""


_STARTABLE = (None, "requested", "cancelled", "failed")


class EffectsJournal:
    """Reader and single writer of one ``effects.jsonl`` (design D1, D4, D7).

    Every write appends at most one line under a short append lock, fsyncs it,
    and refuses when the journal is corrupt or full. Reads fold the whole file
    and never create or modify it.
    """

    def __init__(
        self,
        path: Path | str,
        *,
        registry: EffectKindRegistry = DEFAULT_REGISTRY,
        on_append: AppendObserver | None = None,
        lock_dir: Path | str | None = None,
        clock: Callable[[], str] | None = None,
        replay_budget: int = DEFAULT_REPLAY_BUDGET,
    ) -> None:
        if not _is_int(replay_budget) or replay_budget < 1:
            raise EntryInvalid("replay_budget must be an integer >= 1")
        # ``lock_dir`` is for tests: everything that writes one journal must use the
        # same directory, and the command line always uses the default one.
        # Absolute, so a later chdir cannot separate the journal from its lock.
        self.path = Path(os.path.abspath(path))
        self.replay_budget = replay_budget
        self.registry = registry
        self._clock = clock or _utc_now
        real = os.path.realpath(self.path)
        self._lock_dir = Path(
            os.path.abspath(lock_dir if lock_dir is not None else _default_lock_dir(Path(real)))
        )
        digest = hashlib.sha256(real.encode("utf-8")).hexdigest()[:16]
        self._lock_stem = f"{Path(real).parent.name or 'journal'}-{digest}"
        # (fd, key, ``started`` entry) of the effect lock this instance holds
        # between begin and the effect's terminal event (design D4).
        self._held: tuple[int, str, Mapping[str, Any]] | None = None
        self._on_append = on_append
        self._notifying = False
        # ``observer_failed`` warnings of this instance's writes (design D12).
        self._op_warnings: list[str] = []

    @classmethod
    def for_change(cls, change_dir: Path | str, **kwargs: Any) -> EffectsJournal:
        """The journal of one change: ``<change_dir>/effects.jsonl``."""
        return cls(Path(change_dir) / JOURNAL_FILENAME, **kwargs)

    # --- internals

    def _fold(self) -> _Fold:
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return _Fold()
        with open(fd, "rb") as journal:
            return _fold_bytes(journal.read())

    def _lock_path(self, suffix: str) -> Path:
        self._lock_dir.mkdir(parents=True, exist_ok=True)
        return self._lock_dir / f"{self._lock_stem}{suffix}"

    @contextlib.contextmanager
    def _append_lock(self) -> Iterator[None]:
        fd = os.open(self._lock_path(".append.lock"), _LOCK_FLAGS, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def _write(
        self, decide: Callable[[_Fold], Mapping[str, Any] | None]
    ) -> Mapping[str, Any] | None:
        """Fold under the append lock, let ``decide`` pick the line, append it durably.

        ``decide`` raises to refuse (nothing is appended) or returns None for a
        no-op. A torn tail is cut back to the last complete line before the
        append, and a missing last newline is added, so the new line starts on a
        fresh line. The cut removes the evidence, so its warning is kept on this
        instance. The observer may read the journal but not write to it.
        """
        if self._notifying:
            raise IllegalTransition("an on_append observer may not write to the journal")
        with self._append_lock():
            fold = self._fold()
            entry = decide(fold)
            if entry is None:
                return None
            line = _encode_entry(entry)
            while line[:-1] in fold.raw_lines:
                # The fold would drop an identical line as a merge duplicate.
                entry = {**entry, "at": _next_microsecond(entry["at"])}
                line = _encode_entry(entry)
            needed = _lines_needed(fold, entry)
            if fold.line_count + needed > MAX_JOURNAL_LINES:
                raise JournalFull(
                    f"{self.path} holds {fold.line_count} lines and a {entry['event']} line "
                    f"needs {needed} free; the limit is {MAX_JOURNAL_LINES}"
                )
            creating = not self.path.exists()
            flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW
            fd = os.open(self.path, flags, 0o644)
            try:
                if fold.torn:
                    os.ftruncate(fd, fold.good_end)
                view = memoryview(b"\n" + line if fold.unterminated else line)
                while view:
                    written = os.write(fd, view)
                    view = view[written:]
                os.fsync(fd)
            finally:
                os.close(fd)
            if creating:
                dir_fd = os.open(self.path.parent, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
        if fold.torn:
            self._op_warnings += [w for w in fold.warnings if w.startswith("torn_tail")]
        self._notify(line)
        return entry

    def _notify(self, line: bytes) -> None:
        """Hand the observer a fresh copy of a line that is already durable (D12).

        Runs after the append lock is released. The observer's return value is
        ignored and its exceptions become ``observer_failed`` warnings: nothing
        it does can change or fail the journal operation.
        """
        if self._on_append is None:
            return
        self._notifying = True
        try:
            self._on_append(json.loads(line))
        except Exception as exc:
            self._op_warnings.append(f"observer_failed: {type(exc).__name__}: {exc}")
        finally:
            self._notifying = False

    def _try_effect_lock(self) -> int | None:
        """Take the journal-wide effect lock without blocking; None when it is held."""
        fd = os.open(self._lock_path(".lock"), _LOCK_FLAGS, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return None
        return fd

    def _effect_lock_is_free(self) -> bool:
        """Positive evidence that no live process in this worktree runs an effect (D4)."""
        if self._held is not None:
            return False
        fd = self._try_effect_lock()
        if fd is None:
            return False
        os.close(fd)
        return True

    def _effect_is_running(self) -> bool:
        """Whether a live process holds the effect lock; creates no file."""
        lock = self._lock_dir / f"{self._lock_stem}.lock"
        return lock.exists() and not self._effect_lock_is_free()

    def _confirm_running(self, key: str) -> bool:
        """Whether the attempt this instance started may still execute; else unlock.

        A checkout or merge can replace it, or give it an unknown outcome, while
        the ``on_append`` observer runs.
        """
        assert self._held is not None
        confirmed = False
        try:
            fold = self._fold()
            confirmed = _is_open(fold, self._held[2]) and fold.records[key].state == "started"
        finally:
            if not confirmed:
                self._release_effect_lock(key)
        return confirmed

    def _release_effect_lock(self, key: str) -> None:
        if self._held is not None and self._held[1] == key:
            os.close(self._held[0])
            self._held = None

    def _entry(self, event: str, identity: Mapping[str, Any], **fields: Any) -> dict[str, Any]:
        return _build_entry(event, identity, self._clock(), **fields)

    def _identity(
        self, scope: EffectScope, effect_kind: str, target: str, payload: Mapping[str, Any]
    ) -> tuple[dict[str, Any], ReplayPolicy]:
        policy = self.registry.policy_for(effect_kind)
        if not isinstance(scope, EffectScope):
            raise EntryInvalid("scope must be an EffectScope")
        if not isinstance(target, str):
            raise EntryInvalid("target must be a string")
        _check_single_line(target, "target", 256, min_length=1)
        return _identity_fields(scope, effect_kind, target, operation_digest(payload)), policy

    def _record_for_write(self, fold: _Fold, key: str) -> _Rec:
        rec = fold.records.get(key)
        if rec is None:
            raise IllegalTransition(f"no effect with key {key[:12]} is recorded")
        return rec

    def _append_event(
        self,
        key: str,
        event: str,
        allowed_states: tuple[str | None, ...],
        *,
        running: Mapping[str, Any] | None = None,
        expected_history: str | None = None,
        **fields: Any,
    ) -> EffectRecord:
        """Append ``event`` and return the record it leaves.

        With ``running``, only while that ``started`` entry is open; with
        ``expected_history``, only on the history the caller decided on.
        """
        rec: _Rec

        def decide(fold: _Fold) -> Mapping[str, Any]:
            nonlocal rec
            if expected_history is not None:
                current = fold.records.get(key)
                if current is None or current.history_digest() != expected_history:
                    raise _StateChanged
            if running is not None and not _is_open(fold, running):
                raise _NotCurrent(
                    f"{event} is not recorded for {key[:12]}: the journal changed and attempt "
                    f"{running['attempt']} of this instance is not its open attempt any more"
                )
            rec = self._record_for_write(fold, key)
            if rec.state not in allowed_states:
                raise IllegalTransition(
                    f"{event} is not legal for {key[:12]} in state {rec.state}"
                )
            if event != "cancelled":  # every other closing line names its attempt
                fields["attempt"] = rec.attempts
            if fields.get("history_digest", rec.history_digest()) != rec.history_digest():
                raise IllegalTransition(
                    f"{event} is not recorded for {key[:12]}: its history changed since the "
                    "verdict was decided; read its status again and decide on that"
                )
            return self._entry(event, rec.identity, **fields)

        entry = self._write(decide)
        assert entry is not None
        return _appended(rec, entry)

    # --- writes (each appends at most one line, fsynced before return)

    def request(
        self, scope: EffectScope, effect_kind: str, target: str, payload: Mapping[str, Any]
    ) -> str:
        """Record a ``requested`` effect without starting it; idempotent while requested."""
        identity, policy = self._identity(scope, effect_kind, target, payload)

        def decide(fold: _Fold) -> Mapping[str, Any] | None:
            rec = fold.records.get(identity["key"])
            state = rec.state if rec is not None else None
            if state == "requested":
                return None
            if state not in (None, "cancelled"):
                raise IllegalTransition(
                    f"request is not legal for {identity['key'][:12]} in state {state}"
                )
            return self._entry("requested", identity, policy=policy.wire)

        self._write(decide)
        return identity["key"]

    def begin(
        self, scope: EffectScope, effect_kind: str, target: str, payload: Mapping[str, Any]
    ) -> BeginDecision:
        """Decide whether the caller may execute the effect now (design D1, D4).

        ``execute`` means a ``started`` line is durable and this instance holds
        the effect lock until ``complete`` or ``fail``. ``skip`` carries the
        recorded result; ``resolve_first`` means an interrupted attempt must be
        resolved by policy; ``in_flight`` means a live process holds the effect
        lock; ``blocked`` carries the quarantine escalation. Only ``execute``
        appends.
        """
        identity, policy = self._identity(scope, effect_kind, target, payload)
        key = identity["key"]
        for _ in range(3):
            fold = self._fold()
            rec = fold.records.get(key)
            state = rec.state if rec is not None else None
            warnings = tuple(fold.warnings)
            if rec is not None and state == "completed":
                return BeginDecision("skip", key, None, rec.freeze().result, None, warnings)
            if rec is not None and state == "quarantined":
                escalation = _escalation(rec.identity, rec.policy, rec.reason_code or "")
                return BeginDecision("blocked", key, None, None, escalation, warnings)
            if state in _UNRESOLVED:
                action: Literal["resolve_first", "in_flight"] = (
                    "resolve_first" if self._effect_lock_is_free() else "in_flight"
                )
                return BeginDecision(action, key, None, None, None, warnings)
            if self._held is not None:
                return BeginDecision("in_flight", key, None, None, None, warnings)
            fd = self._try_effect_lock()
            if fd is None:
                return BeginDecision("in_flight", key, None, None, None, warnings)
            seen = len(self._op_warnings)
            try:
                entry = self._write(lambda locked: self._start_entry(locked, identity, policy))
            except _StateChanged:
                os.close(fd)
                continue
            except BaseException:
                os.close(fd)
                raise
            assert entry is not None
            self._held = (fd, key, entry)
            warnings += tuple(w for w in self._op_warnings[seen:] if w not in warnings)
            return BeginDecision("execute", key, entry["attempt"], None, None, warnings)
        return BeginDecision("in_flight", key, None, None, None, ())

    def _start_entry(
        self, fold: _Fold, identity: Mapping[str, Any], policy: ReplayPolicy
    ) -> Mapping[str, Any]:
        rec = fold.records.get(identity["key"])
        if rec is not None and rec.state not in _STARTABLE:
            raise _StateChanged
        attempts = rec.attempts if rec is not None else 0
        return self._entry("started", identity, policy=policy.wire, attempt=attempts + 1)

    def complete(self, key: str, result: Mapping[str, Any]) -> None:
        """Record the effect's observable result (PR URL, commit SHA); never transcripts.

        Only the instance whose ``begin`` returned ``execute`` may call this.
        """
        self._close_running(key, "completed", result=result, resolution="executed")

    def fail(
        self,
        key: str,
        *,
        code: str,
        outcome: Literal["not_performed", "unknown"],
        exit_code: int | None = None,
    ) -> None:
        """``not_performed`` allows a retry; ``unknown`` leaves the effect unresolved.

        Only the instance whose ``begin`` returned ``execute`` may call this.
        """
        if outcome not in _OUTCOMES:
            raise EntryInvalid(f"outcome {outcome!r} is not one of {list(_OUTCOMES)}")
        error = {"code": code, "exit_code": exit_code}
        self._close_running(key, "failed", outcome=outcome, error=error)

    def _close_running(self, key: str, event: str, **fields: Any) -> None:
        """Append the outcome of the effect this instance is executing, then unlock (D4).

        Without the lock the caller has no evidence about the running attempt:
        another process may be executing it, or it was interrupted and only
        ``resolve_interrupted`` may close it. A merge or checkout during the
        execution can put another attempt in its place; this outcome says
        nothing about that one, so it is refused and the lock is given up.
        """
        if self._held is None or self._held[1] != key:
            raise IllegalTransition(
                f"{event} is not legal for {key[:12]}: this journal instance is not executing it"
            )
        try:
            self._append_event(key, event, _UNRESOLVED, running=self._held[2], **fields)
        except _NotCurrent:
            self._release_effect_lock(key)
            raise
        self._release_effect_lock(key)

    def cancel(self, key: str, *, reason_code: CancelReason) -> None:
        """Cancel an effect that is ``requested`` and was never started."""
        if reason_code not in _CANCEL_REASONS:
            raise EntryInvalid(f"cancel reason {reason_code!r} is not one of {list(_CANCEL_REASONS)}")
        self._append_event(key, "cancelled", ("requested",), reason_code=reason_code)

    def resolve_interrupted(
        self,
        *,
        probes: Mapping[str, Probe] | None = None,
        keys: Iterable[str] | None = None,
        scope: EffectScope | None = None,
        park: ParkHook | None = None,
    ) -> list[Resolution]:
        """Resolve every ``started``/``indeterminate`` effect by policy (design D5, D6, D9).

        Never executes an effect. Appends only ``completed`` (a probe answered
        ``present``), ``quarantined`` or ``parked``. Considers every unresolved effect in
        the journal unless ``keys`` or ``scope`` filter explicitly; an
        escalation moves the loop to a new transition, so the interrupted
        effect usually belongs to an older scope. ``probes`` are keyed by
        effect kind. A merge anomaly that has no ``quarantined`` line yet is
        given one here. ``park`` is called for each effect whose quarantine no
        ``parked`` line acknowledges yet, also one quarantined by an earlier call,
        after the ``quarantined`` line is durable. Its success is recorded as
        ``parked``; its failure is a warning, and the next call tries again. A
        process that dies in between, or two at once, can call it twice for one
        quarantine, so a hook must tolerate a repeat. An effect that another
        checkout closed or removed meanwhile is left out.
        """
        wanted = set(keys) if keys is not None else None
        resolutions: list[Resolution] = []
        for rec in self._fold().records.values():
            to_park = park is not None and rec.awaits_park
            if rec.state not in _UNRESOLVED and not rec.anomaly_unrecorded and not to_park:
                continue
            if wanted is not None and rec.identity["key"] not in wanted:
                continue
            if scope is not None and rec.freeze().scope != scope:
                continue
            key = rec.identity["key"]
            if to_park:
                resolution = self._awaiting_park(key)
            elif rec.anomaly_unrecorded:
                resolution = self._record_anomaly(key)
            else:
                resolution = self._resolve_one(key, probes or {})
            if resolution is None and park is not None:
                # Another call without a hook may have quarantined it meanwhile.
                resolution = self._awaiting_park(key)
            if resolution is None:
                continue
            if park is not None and resolution.action == "quarantined":
                resolution = self._park(resolution, park)
            resolutions.append(resolution)
        return resolutions

    def _record_anomaly(self, key: str) -> Resolution | None:
        """Make a merge anomaly's quarantine durable; None when already done.

        Needs only the append lock: the line states what the fold already says.
        Without room for it the effect is still quarantined, so that is reported
        with a ``quarantine_not_recorded`` warning.
        """
        rec: _Rec | None = None

        def decide(fold: _Fold) -> Mapping[str, Any] | None:
            nonlocal rec
            rec = fold.records.get(key)
            if rec is None or not rec.anomaly_unrecorded:
                return None
            policy = rec.policy or ReplayPolicy.NEVER_REPLAY
            return self._entry(
                "quarantined",
                rec.identity,
                reason_code="merge_anomaly",
                policy=policy.wire,
                attempt=rec.attempts,
            )

        seen = len(self._op_warnings)
        try:
            entry = self._write(decide)
        except JournalFull as exc:
            assert rec is not None
            self._op_warnings.append(f"quarantine_not_recorded: {exc}")
            return self._quarantined(rec.identity, rec.freeze(), seen)
        if entry is None:
            return None
        assert rec is not None
        return self._quarantined(rec.identity, _appended(rec, entry), seen)

    def _quarantined(
        self, identity: Mapping[str, Any], record: EffectRecord, seen: int
    ) -> Resolution:
        escalation = _escalation(identity, record.policy, record.reason_code or "")
        return Resolution("quarantined", record, escalation, tuple(self._op_warnings[seen:]))

    def _awaiting_park(self, key: str) -> Resolution | None:
        """The effect's quarantine, unless it was released or parked meanwhile."""
        rec = self._fold().records.get(key)
        if rec is None or not rec.awaits_park:
            return None
        return self._quarantined(rec.identity, rec.freeze(), len(self._op_warnings))

    def _park(self, resolution: Resolution, park: ParkHook) -> Resolution:
        """Park for a durable ``quarantined`` line and acknowledge it, no lock held (D9).

        The line may be another process's, visible but not synced yet, or left
        unsynced by a crash. The append lock waits for the first and the sync
        covers the second, so the hook never runs for a line that a power loss
        removes. A checkout can have removed the line since. A human is still
        told, but there is then nothing to acknowledge.
        """
        assert resolution.escalation is not None
        key, history = resolution.record.key, resolution.record.history_digest
        with self._append_lock():
            current = self._fold().records.get(key)
            if current is not None:
                fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        if current is not None and (current.state != "quarantined" or current.parked):
            return resolution  # released, or parked by another process
        seen = len(self._op_warnings)
        try:
            park(resolution.escalation)
        except Exception as exc:  # a hook failure never undoes the quarantine
            warning = f"park_hook_failed: {type(exc).__name__}: {exc}"
            return replace(resolution, warnings=(*resolution.warnings, warning))

        def decide(fold: _Fold) -> Mapping[str, Any] | None:
            rec = fold.records.get(key)
            if rec is None or not rec.awaits_park or rec.history_digest() != history:
                return None
            return self._entry("parked", rec.identity, history_digest=history)

        try:
            self._write(decide)
        except JournalFull as exc:
            self._op_warnings.append(f"park_not_recorded: {exc}")
        return replace(
            resolution, warnings=(*resolution.warnings, *self._op_warnings[seen:])
        )

    def _resolve_one(self, key: str, probes: Mapping[str, Probe]) -> Resolution | None:
        """Resolve one effect on one history; None when it is not interrupted any more.

        A checkout can replace the effect's lines while a probe runs. What was
        decided is then about another attempt, so nothing is appended and the
        effect is decided again as it is now (D8).
        """
        fd = None if self._held is not None else self._try_effect_lock()
        try:
            for _ in range(3 if fd is not None else 0):
                rec = self._fold().records.get(key)
                if rec is None or rec.state in _STARTABLE:
                    return None
                if rec.state == "completed":
                    return Resolution("completed", rec.freeze(), None, ())
                if rec.anomaly_unrecorded:
                    recorded = self._record_anomaly(key)
                    if recorded is not None:
                        return recorded
                    continue
                if rec.state == "quarantined":
                    escalation = _escalation(rec.identity, rec.policy, rec.reason_code or "")
                    return Resolution("quarantined", rec.freeze(), escalation, ())
                try:
                    return self._resolve_on(rec, probes)
                except _StateChanged:
                    continue
        finally:
            if fd is not None:
                os.close(fd)
        rec = self._fold().records.get(key)
        if rec is None:
            return None
        return Resolution("in_flight", rec.freeze(), None, ())

    def _resolve_on(self, rec: _Rec, probes: Mapping[str, Probe]) -> Resolution:
        """Decide on ``rec`` and append only while the journal still holds it."""
        decided_on = rec.freeze()
        key, history = decided_on.key, decided_on.history_digest
        action, policy, reason, result = self._decide(rec, probes)
        seen = len(self._op_warnings)
        if action == "completed":
            try:
                record = self._append_event(
                    key,
                    "completed",
                    _UNRESOLVED,
                    expected_history=history,
                    result=result,
                    resolution="verified",
                )
            except EntryInvalid:
                action, reason = "quarantined", "probe_unknown"
            else:
                return Resolution("completed", record, None, tuple(self._op_warnings[seen:]))
        if action == "rerun":
            fold = self._fold()
            current = fold.records.get(key)
            if current is None or current.history_digest() != history:
                raise _StateChanged(f"effect {key} changed while it was probed")
            needed = _opening_lines_needed(fold, "started", key)
            if fold.line_count + needed <= MAX_JOURNAL_LINES:
                return Resolution("rerun", decided_on, None, ())
            # Left ``started`` it could never be closed: no line may start it
            # again, and only a quarantine can be released.
            reason = "journal_full"
        assert reason is not None
        record = self._append_event(
            key,
            "quarantined",
            _UNRESOLVED,
            expected_history=history,
            reason_code=reason,
            policy=policy.wire,
        )
        return self._quarantined(rec.identity, record, seen)

    def release_quarantine(
        self,
        key: str,
        *,
        verdict: Literal["happened", "not_performed"],
        decided_by: str,
        history_digest: str,
        result: Mapping[str, Any] | None = None,
    ) -> None:
        """The only exit from a quarantine: a recorded human verdict (design D9).

        ``happened`` appends ``completed`` (resolution ``operator``) so a later
        ``begin`` skips; ``not_performed`` appends ``failed`` (outcome
        ``not_performed``, resolution ``operator``) so the effect may be begun
        again. ``decided_by`` names the human and is required. ``history_digest``
        is the one of the record (or ``status`` report) the human looked at: the
        verdict covers those lines only. It is refused when a merge changed them
        before the release, and it does not clear a quarantine that a later merge
        causes. Raises ``EffectInFlight`` while a live process holds the effect
        lock: a merge can quarantine an effect that is still running, and its
        outcome is not known before it ends. For the same reason, look at the
        target only after it ended: the journal does not show a refused outcome,
        so an earlier verdict would still match. ``status`` gives no digest while
        an effect runs.
        """
        if not isinstance(decided_by, str) or not decided_by.strip():
            raise EntryInvalid("decided_by must name the person who decided the release")
        _check_pattern({"history_digest": history_digest}, "history_digest", _DIGEST_RE)
        fields: dict[str, Any]
        if verdict == "happened":
            event = "completed"
            fields = {"result": result if result is not None else {}}
        elif verdict == "not_performed":
            if result is not None:
                raise EntryInvalid("a not_performed release carries no result")
            event = "failed"
            fields = {"outcome": "not_performed", "error": {"code": "released_not_performed"}}
        else:
            raise EntryInvalid(f"verdict {verdict!r} is not happened or not_performed")
        fd = self._try_effect_lock()  # refused as well while this instance holds it
        if fd is None:
            raise EffectInFlight(
                f"effect {key[:12]} is not released: an effect is running in this worktree; "
                "wait until it ends, then read the status again"
            )
        try:
            self._append_event(
                key,
                event,
                ("quarantined",),
                resolution="operator",
                decided_by=decided_by,
                history_digest=history_digest,
                **fields,
            )
        finally:
            os.close(fd)

    def _decide(
        self, rec: _Rec, probes: Mapping[str, Probe]
    ) -> tuple[str, ReplayPolicy, str | None, Mapping[str, Any] | None]:
        """``(action, effective policy, reason code, verified result)`` for one effect."""
        kind = rec.identity["effect_kind"]
        if not self.registry.knows(kind):
            return "quarantined", ReplayPolicy.NEVER_REPLAY, "unknown_kind", None
        recorded = rec.started_policy or ReplayPolicy.NEVER_REPLAY
        policy = max(recorded, self.registry.policy_for(kind))
        if policy is ReplayPolicy.NEVER_REPLAY:
            return "quarantined", policy, "never_replay_interrupted", None
        if policy is ReplayPolicy.VERIFY_THEN_SKIP:
            probe = probes.get(kind)
            if probe is None:
                return "quarantined", policy, "probe_missing", None
            try:
                answer = probe(rec.freeze())
            except Exception:  # a raising probe is an inconclusive probe
                return "quarantined", policy, "probe_unknown", None
            if not isinstance(answer, ProbeResult) or answer.status == "unknown":
                return "quarantined", policy, "probe_unknown", None
            if answer.status == "present":
                result = {} if answer.result is None else answer.result
                return "completed", policy, None, result
        if rec.attempts >= self.replay_budget:
            return "quarantined", policy, "replay_budget_exhausted", None
        return "rerun", policy, None, None

    def _restart(self, key: str, *, expected_history: str) -> bool:
        """Append ``started`` attempt n+1 for an effect resolved as ``rerun``.

        Takes and keeps the effect lock. Returns False, appending nothing, when
        the lock is held or the effect's history is not ``expected_history``, the
        one ``rerun`` was decided on: a checkout can bring in an attempt with the
        same number that must not be repeated. The same goes for a journal that
        filled up since: deciding again then quarantines as ``journal_full``.
        """
        if self._held is not None:
            return False
        fd = self._try_effect_lock()
        if fd is None:
            return False

        def decide(fold: _Fold) -> Mapping[str, Any]:
            rec = fold.records.get(key)
            if (
                rec is None
                or rec.state not in _UNRESOLVED
                or rec.history_digest() != expected_history
            ):
                raise _StateChanged
            policy = max(rec.started_policy or ReplayPolicy.NEVER_REPLAY,
                         self.registry.policy_for(rec.identity["effect_kind"]))
            return self._entry(
                "started", rec.identity, policy=policy.wire, attempt=rec.attempts + 1
            )

        try:
            entry = self._write(decide)
        except (_StateChanged, JournalFull):
            os.close(fd)
            return False
        except BaseException:
            os.close(fd)
            raise
        assert entry is not None
        self._held = (fd, key, entry)
        return True

    # --- reads (never create or modify the file)

    def lookup(self, key: str) -> EffectRecord | None:
        rec = self._fold().records.get(key)
        return rec.freeze() if rec is not None else None

    def effects(self) -> list[EffectRecord]:
        return [rec.freeze() for rec in self._fold().records.values()]

    def effects_for_scope(self, scope: EffectScope) -> list[EffectRecord]:
        return [record for record in self.effects() if record.scope == scope]

    def unresolved(self) -> list[EffectRecord]:
        """Effects whose state is ``started`` or ``indeterminate``."""
        return [record for record in self.effects() if record.state in _UNRESOLVED]

    def blocking_escalations(self) -> list[Escalation]:
        """One escalation per quarantined effect, including fold-detected merge anomalies."""
        return [
            _escalation(rec.identity, rec.policy, rec.reason_code or "merge_anomaly")
            for rec in self._fold().records.values()
            if rec.state == "quarantined"
        ]

    def warnings(self) -> list[str]:
        """``torn_tail`` and ``merge_anomaly`` warnings of the current fold, then this
        instance's own: a torn tail it cut off, a failed observer, a ``quarantined`` or
        ``parked`` line that did not fit."""
        return list(self._fold().warnings) + list(self._op_warnings)


# ---------------------------------------------------------------- wrapper


def _exception_code(exc: BaseException) -> str:
    """A closed, credential-free error token from an exception's type (never its message)."""
    snake = re.sub(r"(?<!^)(?=[A-Z])", "_", type(exc).__name__).lower()
    snake = re.sub(r"[^a-z0-9_]", "", snake).lstrip("_0123456789")[:64]
    return snake or "execute_raised"


def _exception_exit_code(exc: BaseException) -> int | None:
    code = getattr(exc, "returncode", None)
    return code if _is_int(code) else None


def _record_failure(
    journal: EffectsJournal, key: str, original: BaseException, **outcome: Any
) -> None:
    """Record why ``original`` ended the run, without ever replacing it.

    An outcome that cannot be recorded leaves the effect unresolved, which policy
    decides later. The caller still gets ``original``, with a note about that.
    """
    try:
        journal.fail(key, **outcome)
    except (EffectsJournalError, OSError) as exc:
        original.add_note(f"effect_outcome_not_recorded: {type(exc).__name__}: {exc}")


def _execute(
    journal: EffectsJournal, key: str, execute: Callable[[], Mapping[str, Any]]
) -> Mapping[str, Any]:
    try:
        try:
            result = execute()
        except EffectNotPerformed as exc:
            _record_failure(
                journal, key, exc, code=exc.code, outcome="not_performed", exit_code=exc.exit_code
            )
            raise
        except BaseException as exc:
            _record_failure(
                journal,
                key,
                exc,
                code=_exception_code(exc),
                outcome="unknown",
                exit_code=_exception_exit_code(exc),
            )
            raise
        try:
            journal.complete(key, result)
        except EntryInvalid as exc:
            _record_failure(journal, key, exc, code="result_invalid", outcome="unknown")
            raise
        return MappingProxyType(dict(result))
    finally:
        journal._release_effect_lock(key)


def run_effect(
    journal: EffectsJournal,
    scope: EffectScope,
    effect_kind: str,
    target: str,
    payload: Mapping[str, Any],
    *,
    execute: Callable[[], Mapping[str, Any]],
    probe: Probe | None = None,
    park: ParkHook | None = None,
) -> Mapping[str, Any]:
    """begin -> resolve if needed -> execute at most once -> complete/fail (design D6).

    The sanctioned way to perform an effect. Returns the effect's result,
    recorded or fresh. Holds the effect lock from ``started`` until the
    terminal event. An exception from ``execute`` is recorded as ``failed``
    with outcome ``unknown`` (code from the exception type, never its message)
    unless it is ``EffectNotPerformed``, recorded as ``not_performed``; the
    exception propagates either way, with a note if its outcome could not be
    recorded. Raises ``EffectQuarantined`` (after the
    ``quarantined`` line is durable and ``park`` was tried, unless an earlier
    call already parked it) or ``EffectInFlight``.
    """
    for _ in range(3):
        decision = journal.begin(scope, effect_kind, target, payload)
        if decision.action == "skip":
            return decision.result or MappingProxyType({})
        if decision.action == "blocked":
            assert decision.escalation is not None
            # Empty unless this quarantine still has to be recorded or parked.
            recorded = journal.resolve_interrupted(keys=[decision.key], park=park)
            record = journal.lookup(decision.key)
            if record is not None and record.state != "quarantined":
                continue  # released since begin looked at it
            warnings = recorded[0].warnings if recorded else ()
            raise EffectQuarantined(decision.escalation, warnings)
        if decision.action == "in_flight":
            raise EffectInFlight(f"effect {decision.key[:12]} is held by a live process")
        if decision.action == "resolve_first":
            probes = {effect_kind: probe} if probe is not None else {}
            resolutions = journal.resolve_interrupted(
                probes=probes, keys=[decision.key], park=park
            )
            if not resolutions:
                continue  # the effect moved since begin looked at it
            [resolution] = resolutions
            if resolution.action == "completed":
                return resolution.record.result or MappingProxyType({})
            if resolution.action == "quarantined":
                assert resolution.escalation is not None
                raise EffectQuarantined(resolution.escalation, resolution.warnings)
            if resolution.action == "in_flight":
                raise EffectInFlight(f"effect {decision.key[:12]} is held by a live process")
            if not journal._restart(
                decision.key, expected_history=resolution.record.history_digest
            ):
                continue
        if not journal._confirm_running(decision.key):
            continue
        return _execute(journal, decision.key, execute)
    raise EffectInFlight(f"effect {decision.key[:12]} kept changing state; try again")


# ---------------------------------------------------------------- operator CLI


class _UsageError(Exception):
    """A command-line mistake: reported on stderr with exit 2."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise _UsageError(f"{self.prog}: {message}")


def _cli_journal_path(args: argparse.Namespace) -> Path:
    if args.journal is not None:
        return Path(args.journal)
    change_id = args.change_id
    if not _CHANGE_ID_RE.fullmatch(change_id):
        raise _UsageError(f"--change-id {change_id!r} is not a change id")
    changes = Path("openspec") / "changes"
    active = changes / change_id
    if active.is_dir():
        return active / JOURNAL_FILENAME
    archived = sorted(changes.glob(f"archive/????-??-??-{change_id}"))
    if archived:
        return archived[-1] / JOURNAL_FILENAME
    raise _UsageError(f"no change directory for {change_id!r} under {changes}/ (active or archived)")


def _cli_item(record: EffectRecord) -> dict[str, Any]:
    return {
        "key": record.key,
        "effect_kind": record.effect_kind,
        "target": record.target,
        "state": record.state,
        "policy": record.policy.wire if record.policy is not None else None,
        "attempts": record.attempts,
        "reason_code": record.reason_code,
        "history_digest": record.history_digest,
    }


def _cli_status(journal: EffectsJournal, as_json: bool) -> int:
    fold = journal._fold()  # one read, so the report is one consistent snapshot
    records = [rec.freeze() for rec in fold.records.values()]
    unresolved = [_cli_item(r) for r in records if r.state in _UNRESOLVED]
    quarantined = [_cli_item(r) for r in records if r.state == "quarantined"]
    warnings = list(fold.warnings)
    # Checked after the read: a digest is only given when the run that it might
    # describe has ended, so the operator looks at the target after that (D9).
    running = journal._effect_is_running()
    if running:
        for item in quarantined + unresolved:
            item["history_digest"] = None
    if as_json:
        report = {
            "effects": len(records),
            "effect_running": running,
            "unresolved": unresolved,
            "quarantined": quarantined,
            "warnings": warnings,
        }
        print(json.dumps(report, indent=2, sort_keys=False))
    else:
        noun = "effect" if len(records) == 1 else "effects"
        print(
            f"{journal.path}: {len(records)} {noun}, {len(unresolved)} unresolved, "
            f"{len(quarantined)} quarantined"
        )
        for label, items in (("quarantined", quarantined), ("unresolved", unresolved)):
            for item in items:
                reason = f"  reason={item['reason_code']}" if item["reason_code"] else ""
                print(
                    f"  {label:<11} {item['effect_kind']} on {item['target']}  "
                    f"key={item['key']}  attempts={item['attempts']}{reason}"
                )
                if label == "quarantined" and not running:
                    print(f"              history-digest={item['history_digest']}")
        if running:
            print("  an effect is still running; read the status again when it has ended")
        for warning in warnings:
            print(f"  warning: {warning}")
    if quarantined:
        return 4
    if unresolved:
        return 3
    return 0


def _cli_result(pairs: list[str] | None) -> dict[str, Any] | None:
    if pairs is None:
        return None
    result: dict[str, Any] = {}
    for pair in pairs:
        name, sep, value = pair.partition("=")
        if not sep or not _RESULT_KEY_RE.fullmatch(name):
            raise _UsageError(f"--result {pair!r} is not key=value with a lower_snake_case key")
        # A leading zero is part of an identifier, not of a number.
        result[name] = int(value) if re.fullmatch(r"0|-?[1-9][0-9]{0,14}", value) else value
    return result


def _cli_resolve_key(journal: EffectsJournal, key: str) -> str | None:
    """A full key, or the unique key starting with an escalation's 12-character prefix."""
    if _KEY_RE.fullmatch(key):
        return key
    if not key.startswith("ek1_") or len(key) < 12:
        raise _UsageError(f"--key {key!r} is not a key or a key prefix of at least 12 characters")
    matches = [k for k in journal._fold().records if k.startswith(key)]
    if len(matches) > 1:
        raise _UsageError(f"--key {key!r} matches {len(matches)} effects; give more of the key")
    return matches[0] if matches else None


def _cli_release(journal: EffectsJournal, args: argparse.Namespace) -> int:
    result = _cli_result(args.result)
    key = _cli_resolve_key(journal, args.key)
    if key is None:
        print(f"no effect with key {args.key} is recorded, so it is not quarantined",
              file=sys.stderr)
        return 1
    record = journal.lookup(key)
    if record is None or record.state != "quarantined":
        state = record.state if record is not None else "absent"
        print(f"effect {key[:12]} is not quarantined (state {state})", file=sys.stderr)
        return 1
    try:
        journal.release_quarantine(
            key,
            verdict=args.verdict,
            decided_by=args.decided_by,
            history_digest=args.history_digest,
            result=result,
        )
    except (IllegalTransition, EffectInFlight) as exc:  # another history, or still running
        print(str(exc), file=sys.stderr)
        return 1
    state = "completed" if args.verdict == "happened" else "failed"
    print(
        f"released {record.effect_kind} on {record.target} (key {key[:12]}) as "
        f"{args.verdict}; state is now {state}"
    )
    return 0


def _cli_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="effects_journal.py",
        description="Inspect an effects journal or release a quarantined effect.",
    )
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)

    def journal_args(sub: argparse.ArgumentParser) -> None:
        where = sub.add_mutually_exclusive_group(required=True)
        where.add_argument("--change-id", help="resolved under openspec/changes/ (active or archived)")
        where.add_argument("--journal", help="path of an effects.jsonl file")

    status = commands.add_parser(
        "status",
        help="read-only summary; exit 0 clean, 3 unresolved, 4 quarantined, 2 usage/corrupt",
    )
    status.add_argument("--json", action="store_true", help="print a JSON report")
    journal_args(status)

    release = commands.add_parser(
        "release",
        help="record a human verdict on a quarantined effect; exit 0 released, "
        "1 not quarantined or changed since status",
    )
    release.add_argument("--key", required=True, help="full key, or the 12-character prefix")
    release.add_argument("--verdict", required=True, choices=("happened", "not_performed"))
    release.add_argument("--decided-by", required=True, help="the person who decided")
    release.add_argument(
        "--history-digest", required=True, help="the effect's digest in the status you decided on"
    )
    release.add_argument(
        "--result",
        action="append",
        metavar="KEY=VALUE",
        help="observable result for a happened verdict (repeatable; integers stay integers)",
    )
    journal_args(release)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``status [--json]`` |
    ``release --key --verdict --decided-by --history-digest [--result k=v ...]``.

    Journal selection: ``--change-id <id>`` (resolved under ``openspec/changes/``,
    relative to the working directory) or ``--journal <path>``. ``status`` exits
    0 clean, 3 unresolved, 4 quarantined, 2 on a usage error or corrupt journal;
    ``release`` exits 0 released, 1 not quarantined, changed since the status it was
    decided on or an effect still running, 2 usage error or corrupt journal.
    """
    try:
        args = _cli_parser().parse_args(argv)
        journal = EffectsJournal(_cli_journal_path(args))
        if args.command == "status":
            return _cli_status(journal, args.json)
        return _cli_release(journal, args)
    except SystemExit as exc:  # --help
        return exc.code if isinstance(exc.code, int) else 0
    except (_UsageError, EntryInvalid, JournalCorrupt, JournalFull) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
