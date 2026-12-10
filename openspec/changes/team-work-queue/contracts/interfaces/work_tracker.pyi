"""Work tracker port: contract stub for change team-work-queue (design D14).

The team work queue depends on this interface and on nothing behind it. Everything
that publishes the team-queue projection or draws work from it (`/supervise execute`,
`/autopilot-roadmap`, and later the always-on dispatcher daemon) reaches the tracker
through these five methods.

Implemented in this change by:
    skills/roadmap-runtime/scripts/work_tracker.py          the port (this surface)
    skills/coordination-bridge/scripts/team_queue_tracker.py  CoordinatorQueueTracker,
        tracker id "coordinator-work-queue", over the coordinator's team-queue routes
    skills/roadmap-runtime/scripts/work_tracker_conformance.py  ReferenceTracker, the
        in-memory implementation the conformance cases are written against

Expected later implementers and consumers:
    roadmap-always-on-agent-automation ri-07 (tracker adapter): a WorkTracker
        implementation, added as one module plus one row of the tracker table.
    roadmap-always-on-agent-automation ri-08 (dispatcher daemon): a consumer. It calls
        ready() to decide whether to wake a session; the sessions it wakes claim through
        the same port.

Semantic rules. Every implementation MUST pass the conformance cases, which check them.

    R1  Work enters, changes state and leaves only through publish(). A tracker never
        computes an entry's state, rank or serial group; it stores what was published.
        publish() is all-or-nothing: after an accepted outcome the tracker holds
        exactly the document's entries, and after any other outcome or an error it
        holds what it held before.
    R2  claim() returns the claimable entry with the lowest published rank. An entry is
        claimable when its published state is "ready", it has no live claim, and no
        other entry of its serial group has a live claim or is "in_flight".
    R3  A claim is exclusive. It ends only by release(), or by a publish() whose
        document makes the entry blocked, held, terminal or absent. It never ends
        because of elapsed time.
    R4  ReadyEntry and ClaimedEntry carry locators only. No state, rank, phase, status
        or owner is readable from them.
    R5  claims_of() returns exactly the claimant's live claims.
    R6  ready() is a read in claim order. It claims nothing and promises nothing: the
        answer may be stale by the time claim() runs, and claim() is the authority.
    R7  A tracker that cannot be reached raises TrackerUnavailable from any method. It
        never returns an empty answer in place of the error.
    R8  publish() of a document already published converges to the same entries.

Compatibility. TRACKER_PORT_VERSION changes only when a method listed here changes its
parameters, its result type or one of R1 to R8. A new method is added as optional and
does not change the version.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

TRACKER_PORT_VERSION: int  # 1
DEFAULT_TRACKER: str  # "coordinator-work-queue"

@dataclass(frozen=True)
class ReadyEntry:
    """A claimable entry, as locators (R4)."""

    entry_key: str  # "<roadmap_id>:<item_id>"
    roadmap_id: str
    item_id: str
    change_id: str | None

@dataclass(frozen=True)
class ClaimedEntry:
    """A live claim, as locators plus the tracker's own reference to it (R4)."""

    tracker: str  # the issuing adapter's tracker_id
    claim_ref: str  # opaque and tracker-scoped; 1 to 128 chars of [A-Za-z0-9._:-]
    entry_key: str
    roadmap_id: str
    item_id: str
    change_id: str | None
    claimed_by: str

    def queue_claim(self) -> dict[str, str]:
        """The `queue_claim` property of a delegated dispatch attempt.

        Returns {"task_id": claim_ref, "entry_key": ..., "claimed_by": ...,
        "tracker": ...}, valid against
        schemas/delegated-dispatch-attempt.queue-claim.schema.json.
        """
        ...

@dataclass(frozen=True)
class PublishOutcome:
    """Result of publish().

    accepted  True when the tracker now holds the document's entries.
    reason    None when accepted, else a lower_snake code. One code is reserved by the
              port: "stale_base" means the tracker holds a newer set than the publisher
              derived from; the caller re-derives the projection and publishes once
              more. Any other code stops queue mode and is reported as given.
    report    Advisory, adapter-specific sorted lists of entry keys (for the shipped
              adapter: inserted, updated, released, cancelled, suspect_claims). Queue
              code logs it and never branches on it.
    """

    accepted: bool
    reason: str | None
    report: Mapping[str, Sequence[str]]

class TrackerUnavailable(Exception):
    """The tracker could not be reached or refused the transport (R7)."""

    reason: str  # bounded lower_snake code, for example "coordinator_unreachable"
    def __init__(self, reason: str) -> None: ...

class UnknownWorkTracker(ValueError):
    """resolve() was asked for a tracker id that is not in the tracker table."""

    tracker_id: str
    def __init__(self, tracker_id: str) -> None: ...

@runtime_checkable
class WorkTracker(Protocol):
    """The port. Five methods; implementations hold their own transport state."""

    @property
    def tracker_id(self) -> str:
        """Stable adapter id matching ^[a-z0-9][a-z0-9-]{0,63}$."""
        ...

    def publish(self, document: Mapping[str, Any]) -> PublishOutcome:
        """Converge the tracker to one team-queue projection document (R1, R8).

        `document` validates against team-queue-projection.schema.json and has a
        non-null source commit. Whatever the tracker needs to guard against concurrent
        publishers (for the shipped adapter, the stored head used as the
        compare-and-swap base) is the adapter's business and is not a parameter.
        """
        ...

    def ready(self, *, limit: int) -> Sequence[ReadyEntry]:
        """Up to `limit` claimable entries in claim order, claiming nothing (R6)."""
        ...

    def claim(self, *, claimant: str) -> ClaimedEntry | None:
        """Claim the next entry for `claimant`, or None when nothing is claimable (R2)."""
        ...

    def claims_of(self, *, claimant: str) -> Sequence[ClaimedEntry]:
        """The claimant's live claims, sorted by entry key (R5)."""
        ...

    def release(self, claim: ClaimedEntry, *, reason: str) -> bool:
        """Give a claim back. False when the claim was no longer live (R3)."""
        ...

def resolve(tracker_id: str | None = None) -> WorkTracker:
    """Build the tracker named by `tracker_id`, or DEFAULT_TRACKER when None.

    The tracker table maps an id to a (skill scripts directory, module, factory)
    triple and imports the module only here, so importing the port never imports an
    adapter. Raises UnknownWorkTracker for an id that is not in the table.
    """
    ...
