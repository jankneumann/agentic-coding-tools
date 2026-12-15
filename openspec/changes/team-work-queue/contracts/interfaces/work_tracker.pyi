"""Work tracker port: contract stub for change team-work-queue (design D14).

The team work queue depends on this interface and on nothing behind it. Everything
that publishes the team-queue projection or draws work from it (`/supervise execute`,
`/autopilot-roadmap`, and later the always-on dispatcher daemon) reaches the tracker
through these six methods.

Plan revision 3 (design D15, D16) added head(), the `base` parameter of publish() and
rule R9, and tightened R6. Plan revision 4 (design D15, Jan's choice) replaced
TrackerHead.source_commit with TrackerHead.entry_states: the projector no longer checks
git ancestry against the head, it refuses a projection that would undo a state the head
records. No implementation existed, so TRACKER_PORT_VERSION is still 1.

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
    R6  ready(limit=n) returns, in order, the entries that n successive claim() calls
        would return if nothing else changed. So every entry it returns is claimable
        by R2 at the moment of the read, and at most one of them belongs to any one
        serial group (the lowest-ranked claimable one: claiming it makes its peers
        unclaimable). An entry whose serial group has a live claim or an "in_flight"
        member is never returned. ready() claims nothing. It is advisory in time only:
        the answer may be stale by the time claim() runs, and claim() is the authority.
    R7  A tracker that cannot be reached raises TrackerUnavailable from any method. It
        never returns an empty answer in place of the error.
    R8  publish() of a document already published converges to the same entries,
        whatever `base` is.
    R9  publish() is conditional on its base. head() returns what the last accepted
        publish() stored (None before the first): a token, and the published state of
        every entry the tracker holds, exactly as the accepted document gave them (R1),
        complete and never truncated. Token and states are read as one snapshot.
        publish(document, base=b) is accepted only when the tracker's head
        is still b at the moment it converges, or the call is a replay (R8); otherwise
        the outcome is not accepted with reason "stale_base" and nothing changes (R1).
        A tracker MUST compare the base the caller passed. It MUST NOT substitute a
        head it reads while publishing: the caller reads head() before it derives the
        document, and a head read later cannot show that the document is stale.
        A tracker does not judge whether a document regresses its head. That check is
        the projector's (design D15) and runs before publish() is called; publish()
        converges to whatever document passes the base comparison (R1).

Compatibility. TRACKER_PORT_VERSION changes only when a method listed here changes its
parameters, its result type or one of R1 to R9. A new method is added as optional and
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
class TrackerHead:
    """What a tracker last accepted, as read by head() (R9).

    token         Opaque and tracker-scoped; 1 to 128 chars of [A-Za-z0-9._:-]. Passed
                  back unchanged as publish(base=...). For the shipped adapter it is
                  the stored projection digest.
    entry_states  Entry key to published state ("ready", "blocked", "held",
                  "in_flight", "completed", "failed") for every entry the tracker
                  holds at this head. Its one consumer is the projector's regression
                  check (design D15): a projection that would reactivate a terminal
                  entry, turn a completion into a failure, or drop an entry its commit
                  does not account for is refused before publish() is called. It is not
                  execution state, and it is the only place the port exposes a state
                  (R4 is unchanged for ReadyEntry and ClaimedEntry). Equality of two
                  heads is equality of their tokens.
    """

    token: str
    entry_states: Mapping[str, str]

@dataclass(frozen=True)
class PublishOutcome:
    """Result of publish().

    accepted  True when the tracker now holds the document's entries.
    reason    None when accepted, else a lower_snake code. One code is reserved by the
              port: "stale_base" means the tracker's head is no longer the `base` the
              caller passed; the caller reads head() again, re-derives the projection
              against it and publishes once more. Any other code stops queue mode and is reported as given.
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
    """The port. Six methods; implementations hold their own transport state."""

    @property
    def tracker_id(self) -> str:
        """Stable adapter id matching ^[a-z0-9][a-z0-9-]{0,63}$."""
        ...

    def head(self) -> TrackerHead | None:
        """What was last published, or None when nothing was (R9).

        Called before the projection is derived. The caller gives `entry_states` to
        the projector and passes the whole value back as publish(base=...).
        """
        ...

    def publish(
        self, document: Mapping[str, Any], *, base: TrackerHead | None
    ) -> PublishOutcome:
        """Converge the tracker to one projection document if its head is still `base`.

        `document` validates against team-queue-projection.schema.json and has a
        non-null source commit. `base` is the value head() returned before the document
        was derived; None means the caller saw no head. How the tracker compares it
        (for the shipped adapter, `base.token` as the expected head digest of the
        coordinator's compare-and-swap) is the adapter's business. Reading the head
        inside this method in place of `base` is forbidden (R1, R8, R9).
        """
        ...

    def ready(self, *, limit: int) -> Sequence[ReadyEntry]:
        """The next up to `limit` entries successive claims would return (R6)."""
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
