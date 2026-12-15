"""Type stubs for the causal-trace-ids contracts.

Derived by hand from contracts/schemas/trace-context.schema.json and
contracts/openapi/v1.yaml. They fix names and shapes for the packages that
implement them; they are not imported by production code. The coordinator
implementation lives in agent-coordinator/src/trace_context.py and the
git-native one in skills/trace-context/scripts/trace_context.py (design D10:
one shape, two implementations, pinned equal by the shared fixture set).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

PrincipalKind = Literal["agent", "human"]
AttributionSource = Literal["asserted", "key_bound", "process_default", "solo", "sentinel"]
OriginKind = Literal["human_request", "external_event", "schedule", "unknown"]
ChainBreakReason = Literal["unknown_cause", "untraced_ancestor", "depth_limit", "cycle"]


@dataclass(frozen=True)
class Principal:
    id: str
    kind: PrincipalKind


@dataclass(frozen=True)
class Origin:
    kind: OriginKind = "unknown"
    ref: str | None = None


@dataclass(frozen=True)
class TraceContext:
    """The action envelope (#/$defs/ActionTrace)."""

    correlation_id: str
    action_id: str
    causation_id: str | None
    hop: int
    on_behalf_of: tuple[Principal, ...]  # acting agent first, human last
    attribution_source: AttributionSource
    origin: Origin = field(default_factory=Origin)
    schema_version: Literal[1] = 1


@dataclass(frozen=True)
class EventTrace:
    """The subset carried by a CoordinatorEvent (#/$defs/EventTrace)."""

    event_id: str
    correlation_id: str
    causation_id: str | None  # action_id of the causing action
    hop: int
    on_behalf_of: tuple[Principal, ...]
    attribution_source: AttributionSource | None = None


@dataclass(frozen=True)
class CausalOperation:
    entry_id: str
    operation: str
    success: bool | None
    created_at: str | None


@dataclass(frozen=True)
class CausalNode:
    action_id: str
    causation_id: str | None
    hop: int
    on_behalf_of: tuple[Principal, ...]
    agent_id: str | None = None
    attribution_source: AttributionSource | None = None
    origin: Origin | None = None
    first_seen: str | None = None
    operations: tuple[CausalOperation, ...] = ()
    operations_truncated: bool = False


@dataclass(frozen=True)
class CausalChain:
    """Queried action first, root last."""

    correlation_id: str | None
    nodes: tuple[CausalNode, ...]
    complete: bool
    broken_at: str | None = None
    reason: ChainBreakReason | None = None
