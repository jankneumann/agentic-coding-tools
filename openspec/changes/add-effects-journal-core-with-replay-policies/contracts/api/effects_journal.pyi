"""Signature-level contract for skills/shared/effects_journal.py.

Planning artifact for add-effects-journal-core-with-replay-policies (durable-execution
ri-01). Roadmap items ri-02, ri-05, ri-06 and ri-08 plan against these names. The
conformance test (tasks.md 7.1) fails if the module's public names or parameter names
drift from this file. After the change lands, this surface is additive-only.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Literal, Mapping, Sequence

SCHEMA_VERSION: int  # 1
KEY_VERSION: int  # 1
MAX_LINE_BYTES: int  # 4096
MAX_JOURNAL_LINES: int  # 2000
DEFAULT_REPLAY_BUDGET: int  # 3
JOURNAL_FILENAME: str  # "effects.jsonl"

# ---------------------------------------------------------------- policies


class ReplayPolicy(enum.IntEnum):
    """Ordered from least to most strict; max() of two policies is the stricter."""

    REPLAYABLE = 1
    VERIFY_THEN_SKIP = 2
    NEVER_REPLAY = 3


@dataclass(frozen=True)
class EffectKindRegistry:
    kinds: Mapping[str, ReplayPolicy]

    def policy_for(self, effect_kind: str) -> ReplayPolicy: ...  # raises UnknownEffectKind
    def knows(self, effect_kind: str) -> bool: ...
    def with_kinds(self, kinds: Mapping[str, ReplayPolicy]) -> "EffectKindRegistry": ...


DEFAULT_REGISTRY: EffectKindRegistry

# ---------------------------------------------------------------- identity


@dataclass(frozen=True)
class EffectScope:
    change_id: str
    phase: str
    transition_sequence: int

    @classmethod
    def from_loop_state(cls, loop_state_path: Path | str) -> "EffectScope": ...
    @classmethod
    def standalone(cls, change_id: str, skill: str) -> "EffectScope": ...


def operation_digest(payload: Mapping[str, Any]) -> str: ...
def effect_key(scope: EffectScope, effect_kind: str, target: str, digest: str) -> str: ...

# ---------------------------------------------------------------- records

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


@dataclass(frozen=True)
class EffectRecord:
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
    history_digest: str  # names the lines the record was read from


@dataclass(frozen=True)
class Escalation:
    name: Literal["effect_quarantined"]
    key: str
    effect_kind: str
    target: str
    policy: ReplayPolicy
    reason_code: ReasonCode
    text: str  # "effect_quarantined: <kind> on <target> (key <12 chars>): <reason_code>"


@dataclass(frozen=True)
class BeginDecision:
    action: Literal["execute", "skip", "resolve_first", "in_flight", "blocked"]
    key: str
    attempt: int | None
    result: Mapping[str, Any] | None  # set when action == "skip"
    escalation: Escalation | None  # set when action == "blocked"
    warnings: Sequence[str]


@dataclass(frozen=True)
class Resolution:
    action: Literal["rerun", "completed", "quarantined", "in_flight"]
    record: EffectRecord
    escalation: Escalation | None
    warnings: Sequence[str]


@dataclass(frozen=True)
class ProbeResult:
    status: Literal["present", "absent", "unknown"]
    result: Mapping[str, Any] | None = None


Probe = Callable[[EffectRecord], ProbeResult]
# Called until a `parked` line records its success; must tolerate a repeat (D9).
ParkHook = Callable[[Escalation], None]
AppendObserver = Callable[[Mapping[str, Any]], None]

# ---------------------------------------------------------------- errors


class EffectsJournalError(Exception): ...
class JournalCorrupt(EffectsJournalError):
    line_number: int
class JournalFull(EffectsJournalError): ...
class EntryInvalid(EffectsJournalError, ValueError): ...
class IllegalTransition(EffectsJournalError): ...
class UnknownEffectKind(EffectsJournalError, KeyError): ...
class EffectInFlight(EffectsJournalError): ...
class EffectQuarantined(EffectsJournalError):
    escalation: Escalation
    warnings: tuple[str, ...]  # e.g. park_hook_failed, park_not_recorded
class EffectNotPerformed(Exception):
    """Raised by an execute callable to assert the effect definitively did not happen."""

    code: str
    exit_code: int | None
    def __init__(self, code: str, exit_code: int | None = None) -> None: ...

# ---------------------------------------------------------------- journal


class EffectsJournal:
    path: Path

    def __init__(
        self,
        path: Path | str,
        *,
        registry: EffectKindRegistry = ...,
        on_append: AppendObserver | None = None,
        lock_dir: Path | str | None = None,
        clock: Callable[[], str] | None = None,
        replay_budget: int = ...,
    ) -> None: ...

    @classmethod
    def for_change(
        cls, change_dir: Path | str, **kwargs: Any
    ) -> "EffectsJournal": ...  # <change_dir>/effects.jsonl

    # --- writes (each appends at most one line, fsynced before return)
    def request(
        self, scope: EffectScope, effect_kind: str, target: str, payload: Mapping[str, Any]
    ) -> str: ...  # returns key
    def begin(
        self, scope: EffectScope, effect_kind: str, target: str, payload: Mapping[str, Any]
    ) -> BeginDecision: ...
    def complete(self, key: str, result: Mapping[str, Any]) -> None: ...
    def fail(
        self,
        key: str,
        *,
        code: str,
        outcome: Literal["not_performed", "unknown"],
        exit_code: int | None = None,
    ) -> None: ...
    def cancel(self, key: str, *, reason_code: CancelReason) -> None: ...
    def resolve_interrupted(
        self,
        *,
        probes: Mapping[str, Probe] | None = None,  # keyed by effect_kind
        keys: Iterable[str] | None = None,
        scope: EffectScope | None = None,
        park: ParkHook | None = None,  # also called for earlier quarantines not parked yet
    ) -> list[Resolution]: ...
    def release_quarantine(
        self,
        key: str,
        *,
        verdict: Literal["happened", "not_performed"],
        decided_by: str,
        history_digest: str,  # EffectRecord.history_digest of the record decided on
        result: Mapping[str, Any] | None = None,
    ) -> None: ...

    # --- reads (never create or modify the file)
    def lookup(self, key: str) -> EffectRecord | None: ...
    def effects(self) -> list[EffectRecord]: ...
    def effects_for_scope(self, scope: EffectScope) -> list[EffectRecord]: ...
    def unresolved(self) -> list[EffectRecord]: ...  # started or indeterminate
    def blocking_escalations(self) -> list[Escalation]: ...  # quarantined
    def warnings(self) -> list[str]: ...  # torn_tail, merge_anomaly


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
    """begin -> resolve if needed -> execute at most once -> complete/fail.

    Returns the effect's result (recorded or fresh). Raises EffectQuarantined,
    EffectInFlight, or re-raises the execute callable's exception after recording it.
    """
    ...


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: status [--json] | release --key --verdict --decided-by
    --history-digest [--result k=v ...].

    Journal selection: --change-id <id> (resolved under openspec/changes/) or --journal <path>.
    status exit codes: 0 clean, 3 unresolved, 4 quarantined, 2 usage error or corrupt journal.
    """
    ...
