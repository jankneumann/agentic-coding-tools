## ADDED Requirements

### Requirement: Team Queue Projection

The roadmap runtime SHALL expose a read-only projector that derives one team-queue projection document from git-tracked state at a single commit: active `roadmap.yaml` files, their sibling `checkpoint.json` files, the ownership map, the principal registry, and the in-force queue priority policy. The document MUST validate against `team-queue-projection.schema.json`, MUST contain one entry for every non-superseded item of an active roadmap that is approved, in progress, completed, or failed in effective state, and MUST NOT contain a timestamp, host name, absolute path, or any value read from the coordinator or from queue rows. Each entry SHALL carry its entry key `<roadmap_id>:<item_id>`, source roadmap id, item id, change id, the owner, decision-right and acceptance-right principal ids resolved by the ownership resolver, the owner source, and its typed dependency edges.

#### Scenario: Two principals' roadmaps project into one attributed set

- **GIVEN** two active roadmaps whose items are assigned to different human principals in the ownership map
- **WHEN** the projector runs
- **THEN** the document SHALL contain entries from both roadmaps in one `entries` list sorted by entry key
- **AND** each entry SHALL name its roadmap id, item id, and the owner ids the ownership resolver returns for that roadmap item
- **AND** an item with no explicit assignment SHALL carry the repository default owner with `owner_source` `default_owner`

#### Scenario: Unchanged git state gives byte-identical output

- **WHEN** the projector runs twice at the same commit with no input change
- **THEN** the two stdout byte streams SHALL be identical
- **AND** their `projection_digest` values SHALL be identical

#### Scenario: Advisory and queue state cannot change the projection

- **WHEN** learnings, handoffs, session logs, or coordinator queue rows change while every projection input is byte-identical
- **THEN** the projector output SHALL remain byte-identical

#### Scenario: Hard-invalid input stops projection

- **WHEN** the readiness resolver reports a hard error for any active workspace, or the ownership resolver raises a configuration error
- **THEN** the projector SHALL exit non-zero with the bounded reason code
- **AND** it SHALL emit no document

#### Scenario: Modified projection inputs are refused

- **WHEN** a projection input differs from the checked-out commit and the projector is not run with the explicit inspection flag
- **THEN** it SHALL fail with `dirty_projection_inputs`
- **AND** a document produced with the inspection flag SHALL carry a null source commit

#### Scenario: A publisher behind the canonical ref is refused

- **GIVEN** the ownership mode is `team`
- **WHEN** the projector is run for publication from a checkout whose `HEAD` does not contain the canonical ref's tip
- **THEN** it SHALL fail with `publisher_behind_canonical_ref`

### Requirement: Team Queue Entry State

The projector SHALL assign every entry exactly one state from `ready`, `blocked`, `held`, `in_flight`, `completed`, `failed`, decided by a single predicate that evaluates, in order: checkpoint-completed, checkpoint-failed, an unresolved delegated dispatch attempt, a missing or fingerprint-mismatched roadmap approval, unmet local or external prerequisites, and otherwise `ready`. Prerequisite admission MUST use the shared `_get_ready_items` rule and MUST NOT be re-implemented. A `held` entry MUST carry a `hold_reason` code, and no other state may carry one.

#### Scenario: A dependency-ready item of an approved roadmap is ready

- **GIVEN** a roadmap with a recorded `roadmap_approval` decision of `proceed` whose fingerprint matches the current DAG
- **WHEN** an approved item has every prerequisite completed and no unresolved attempt
- **THEN** its entry state SHALL be `ready`

#### Scenario: An item with an unmet prerequisite is blocked

- **WHEN** an approved item has a local or external prerequisite that is not completed in effective state
- **THEN** its entry state SHALL be `blocked`
- **AND** its `depends_on` SHALL list each prerequisite as an entry key with `on` equal to `implementation`

#### Scenario: An item of an unapproved roadmap is held

- **WHEN** a roadmap has no matching `roadmap_approval` decision
- **THEN** every otherwise ready or blocked entry of that roadmap SHALL have state `held` with `hold_reason` `roadmap_unapproved`

#### Scenario: An item with an unresolved attempt is in flight

- **WHEN** the roadmap checkpoint holds a delegated dispatch attempt for the item in an unresolved status
- **THEN** its entry state SHALL be `in_flight`
- **AND** when that attempt records a queue claim, the entry SHALL carry the claim's task id

#### Scenario: Checkpoint terminal state wins

- **WHEN** a valid checkpoint records an item completed or failed while the roadmap definition still says approved
- **THEN** the entry state SHALL be `completed` or `failed` respectively

### Requirement: Owned Queue Priority Policy

Cross-principal queue order SHALL be governed by `openspec/queue-policy.yaml`, a git-tracked artifact validated against `queue-policy.schema.json` that declares one human principal as its owner. The in-force policy SHALL be the newest revision of that file on the canonical ref that validates and was accepted by the policy owner declared in the previously in-force revision, or by its own declared owner when no earlier revision is in force. A revision that is not accepted by that owner MUST NOT affect queue order. When no revision is in force, the built-in order (item priority, roadmap id, roadmap list position) SHALL apply. The policy MUST be read from the canonical ref and MUST NOT be read from the working tree.

#### Scenario: The owner's revision takes effect

- **GIVEN** an in-force policy owned by principal A with strategy `item_priority`
- **WHEN** a commit on the canonical ref accepted by A changes the strategy to `principal_order`
- **THEN** the next projection SHALL report policy status `accepted` with that commit as its revision
- **AND** entry ranks SHALL follow `principal_order`

#### Scenario: A non-owner's revision is not accepted

- **GIVEN** an in-force policy owned by principal A
- **WHEN** a commit on the canonical ref that is not accepted by A changes the ordering
- **THEN** the projection's ranks SHALL be identical to the ranks before that commit
- **AND** the projection SHALL carry a `queue_policy_revision_rejected` diagnostic naming the commit

#### Scenario: A non-owner cannot take over ownership

- **GIVEN** an in-force policy owned by principal A
- **WHEN** a commit accepted only by principal B sets `owner` to B
- **THEN** that revision SHALL be rejected
- **AND** A SHALL remain the policy owner in the projection

#### Scenario: An unmerged edit has no effect

- **WHEN** the policy file is edited in the working tree or on a branch that is not the canonical ref
- **THEN** the projection's policy revision and ranks SHALL be unchanged

#### Scenario: No policy means the built-in order

- **WHEN** the policy file is absent on the canonical ref, or no revision is in force
- **THEN** the projection SHALL report policy status `builtin`
- **AND** ranks SHALL follow item priority, then roadmap id, then roadmap list position

#### Scenario: Owner and review routing disagree

- **GIVEN** the ownership mode is `team`
- **WHEN** the ownership resolver's decision rights for the policy file's path are not exactly the policy owner
- **THEN** the policy check SHALL report `queue_policy_owner_mismatch` and exit non-zero under strict mode

### Requirement: Policy Rank Computation

The projector SHALL assign every non-terminal entry a dense integer `rank` starting at 0 that is a pure function of the entries and the in-force policy, and SHALL assign no rank to `completed` or `failed` entries. Rank MUST be computed over all non-terminal entries regardless of state, MUST NOT depend on the claiming agent or its principal, and MUST support the strategies `item_priority`, `principal_order`, and `weighted_round_robin`, where an entry's principal is the first id of its owner set.

#### Scenario: Principal order ranks one principal's entries first

- **GIVEN** strategy `principal_order` listing principal A before principal B
- **WHEN** B owns a priority-1 item and A owns a priority-3 item
- **THEN** A's entry SHALL have the lower rank

#### Scenario: Weighted round robin interleaves by weight

- **GIVEN** strategy `weighted_round_robin` with weight 2 for A and 1 for B, and three entries owned by each
- **WHEN** ranks are computed
- **THEN** the owner sequence by ascending rank SHALL be A, B, A, A, B, B

#### Scenario: Rank is stable when another entry changes state

- **WHEN** one entry moves from `blocked` to `ready` and no entry becomes terminal
- **THEN** every entry's rank SHALL be unchanged

### Requirement: Queue Claim Binding

`prepare_delegated_batch` SHALL accept an optional item restriction and an optional queue claim. When an item restriction is supplied it MUST admit only the named items and MUST apply every existing admission, scope and isolation rule to them. When a queue claim is supplied it SHALL record `queue_claim` with the tracker's claim reference as `task_id`, the entry key, the claimant and, when supplied, the issuing tracker's id on each prepared attempt, and that property MUST validate against the delegated dispatch attempt schema. The claim reference MUST be treated as opaque and MUST NOT be required to be a UUID. With neither argument its behavior and persisted attempt records SHALL be identical to the behavior before this change.

#### Scenario: A claimed entry prepares exactly its item

- **GIVEN** three ready items in a roadmap
- **WHEN** `prepare_delegated_batch` is called with an item restriction naming one of them and a queue claim
- **THEN** exactly one attempt SHALL be persisted, for that item
- **AND** it SHALL carry the supplied `queue_claim`

#### Scenario: A restricted item that is not ready is not dispatched

- **WHEN** the item restriction names an item that is not in the ready list
- **THEN** no attempt SHALL be persisted and the result SHALL contain no request

#### Scenario: A claim from another tracker is recorded

- **WHEN** `prepare_delegated_batch` is called with a queue claim whose claim reference is not a UUID and whose tracker id is not `coordinator-work-queue`
- **THEN** the persisted attempt SHALL carry that claim reference as `queue_claim.task_id` and that tracker id as `queue_claim.tracker`
- **AND** the attempt SHALL validate against the delegated dispatch attempt schema

#### Scenario: Unrestricted preparation is unchanged

- **WHEN** `prepare_delegated_batch` is called without an item restriction or queue claim
- **THEN** the persisted attempts SHALL contain no `queue_claim` property
- **AND** the existing delegated-batch tests SHALL pass unmodified

### Requirement: Work Tracker Port

The roadmap runtime SHALL define a work tracker port, `WorkTracker`, with exactly six operations: `head` (read what was last published, as an opaque base token and the source commit of that document, or nothing when nothing was published), `publish` (converge the tracker to one team-queue projection document, conditional on a base the caller read with `head` before deriving the document), `ready` (list, without claiming, the entries successive claims would return, in that order), `claim` (claim the next entry for a claimant), `claims_of` (list a claimant's live claims), and `release` (give a claim back). Code that publishes the team-queue projection or draws work from it MUST reach a tracker only through this port and MUST receive the tracker as an injected value or from the port's `resolve` function; it MUST NOT call a coordinator team-queue route or bridge helper directly. A tracker MUST accept a `publish` only when its head is still the base the caller passed or the document is a replay of the head, MUST report any other case as `stale_base` without changing an entry, and MUST NOT substitute a head it reads while publishing. `ready` MUST return only entries that `claim` would return at the moment of the read and MUST NOT return more than one entry of a serial group. The port's entry and claim values MUST carry locators only (entry key, roadmap id, item id, change id, and for a claim the tracker id, an opaque claim reference and the claimant) and MUST NOT expose state, rank, phase, status or owner. The port module MUST import no adapter and nothing from the coordination bridge at import time; `resolve` SHALL build the tracker named by a tracker id from a closed tracker table, defaulting to `coordinator-work-queue`, and MUST fail with `unknown_work_tracker` for any other id. A tracker that cannot be reached MUST raise the port's single `TrackerUnavailable` error and MUST NOT return an empty result in its place. The runtime SHALL ship the port's conformance cases as importable code together with an in-memory reference implementation, and every tracker in the tracker table MUST pass those cases. The runtime module's names and signatures MUST match the promoted contract stub `work_tracker.pyi`.

#### Scenario: Queue code reaches the tracker only through the port

- **WHEN** the supervise execution module and the roadmap orchestrator are inspected
- **THEN** neither SHALL reference a coordination-bridge team-queue helper or a team-queue route
- **AND** every publish, claim, own-claim listing and release in queue mode SHALL be a call on a `WorkTracker` value

#### Scenario: A second implementation is substituted without changing queue code

- **GIVEN** a second `WorkTracker` implementation that is not the coordinator adapter and that issues claim references that are not UUIDs
- **WHEN** it is passed to the queue-mode claim cycle in place of the default tracker, over the same git state
- **THEN** the cycle SHALL prepare the same items in the same order as it does with the coordinator adapter
- **AND** each prepared attempt SHALL record the second tracker's id and claim reference
- **AND** no file of the projector, the claim cycle, the orchestrator or the coordinator SHALL differ between the two runs

#### Scenario: Adding a tracker touches only the adapter and the tracker table

- **WHEN** a new tracker id is added to the tracker table with its adapter module
- **THEN** `resolve` SHALL return that adapter for that id
- **AND** the only changed files SHALL be the adapter module, its tests and the tracker table

#### Scenario: A claim carries locators only

- **WHEN** `claim`, `claims_of` or `ready` returns
- **THEN** each returned value SHALL expose only the locator fields the contract stub declares
- **AND** an attempt to read `state`, `rank`, `status` or `owners` from it SHALL fail

#### Scenario: An unknown tracker fails closed

- **WHEN** `resolve` is called with a tracker id that is not in the tracker table
- **THEN** it SHALL fail with `unknown_work_tracker` naming the id
- **AND** it SHALL NOT fall back to the default tracker

#### Scenario: Tracker unavailability is one bounded error

- **WHEN** a tracker cannot be reached during `head`, `publish`, `ready`, `claim`, `claims_of` or `release`
- **THEN** the operation SHALL raise `TrackerUnavailable` with a bounded reason code
- **AND** it SHALL NOT return `None`, an empty list or an accepted outcome

#### Scenario: Readiness lookahead claims nothing

- **GIVEN** a tracker holding two claimable entries
- **WHEN** `ready` is called with limit 5
- **THEN** it SHALL return both entries in claim order
- **AND** a following `claim` SHALL return the first of them, and `claims_of` for any claimant SHALL have been empty before that claim

#### Scenario: Publication is conditional on the base read before derivation

- **GIVEN** a caller that read the tracker's head as H0, after which another publisher's document was accepted and the head became H1
- **WHEN** the caller publishes a document with base H0
- **THEN** the outcome SHALL NOT be accepted and its reason SHALL be `stale_base`
- **AND** the tracker SHALL hold exactly the entries of the document that produced H1

#### Scenario: The published head names its source commit

- **GIVEN** a tracker to which nothing was published
- **WHEN** `head` is called, then a document is published with no base and accepted, then `head` is called again
- **THEN** the first call SHALL return nothing
- **AND** the second SHALL return a head whose source commit equals the document's source commit
- **AND** publishing a later document with that head as base SHALL be accepted

#### Scenario: Readiness lookahead omits a serial-group peer of live work

- **GIVEN** two entries with published state `ready` in one serial group, one of which has a live claim, and a third entry with state `ready` in a group that has an `in_flight` member
- **WHEN** `ready` is called
- **THEN** it SHALL return neither the unclaimed peer of the claimed entry nor the peer of the `in_flight` entry
- **AND** a following `claim` SHALL return none of them either

#### Scenario: Readiness lookahead equals the claim sequence

- **GIVEN** a tracker holding claimable entries, two of which share a serial group and are both unclaimed
- **WHEN** `ready` is called with limit n and then `claim` is called n times with no other change
- **THEN** the entry keys returned by the claims, in order and without the empty results, SHALL equal the entry keys `ready` returned
- **AND** `ready` SHALL have returned only the lower-ranked of the two entries that share a serial group

#### Scenario: Every tracker passes one conformance suite

- **WHEN** the conformance cases are run against the in-memory reference implementation and against each tracker in the tracker table
- **THEN** every case SHALL pass for each of them

#### Scenario: A tracker that orders work itself fails conformance

- **GIVEN** an implementation whose `claim` returns entries in an order other than ascending published rank, or returns an entry whose published state is not `ready`
- **WHEN** the conformance cases are run against it
- **THEN** the suite SHALL report a failure naming rule R1 or R2

#### Scenario: A tracker that ignores the caller's base fails conformance

- **GIVEN** an implementation whose `publish` compares a head it reads itself in place of the base it was passed, or whose `ready` returns every entry with state `ready`
- **WHEN** the conformance cases are run against it
- **THEN** the suite SHALL report a failure naming rule R9 or R6 respectively

#### Scenario: Importing the port loads no adapter

- **WHEN** the port module is imported in a fresh interpreter
- **THEN** no coordination-bridge module and no adapter module SHALL be loaded until `resolve` is called

### Requirement: Publication Source Ordering

A projection SHALL be derived for publication only against an explicitly declared publication base: the source commit of the head the publisher read from the work tracker before deriving, or an explicit declaration that the tracker has no head. When a base commit is declared, the projector MUST require that the checked-out commit is that commit or a descendant of it, and MUST refuse otherwise, with `queue_head_commit_unknown` when the repository does not have the base commit and with `publisher_behind_queue_head` when it has the commit and the checked-out commit does not descend from it. The check MUST apply in both ownership modes and in addition to the canonical-ref check. The declared base MUST NOT change the emitted document. The ancestry check SHALL be skipped only for a base commit that the operator names with an explicit supersede option, and no skill may pass that option.

#### Scenario: A publisher that contains the published head may publish

- **GIVEN** a published head whose source commit is an ancestor of the checked-out commit
- **WHEN** the projector is run for publication with that commit as the declared base
- **THEN** it SHALL emit the document

#### Scenario: A publisher that diverged from the published head is refused

- **GIVEN** two branches that both contain the canonical ref's tip, a head published from a commit on the first branch that records an item completed, and that commit present in the repository
- **WHEN** the projector is run for publication on the second branch, where the item is still ready, with the head's source commit as the declared base
- **THEN** it SHALL fail with `publisher_behind_queue_head`
- **AND** it SHALL emit no document

#### Scenario: A published commit the publisher does not have is refused

- **WHEN** the projector is run for publication with a declared base commit that is not in the repository's object database
- **THEN** it SHALL fail with `queue_head_commit_unknown`
- **AND** it SHALL emit no document

#### Scenario: Publication without a declared base is refused

- **WHEN** the projector is run for publication with neither a base commit nor the explicit no-head declaration
- **THEN** it SHALL fail with `publication_base_required`

#### Scenario: The publication base does not change the document

- **WHEN** the projector is run for publication at one commit, once with the no-head declaration and once with an ancestor commit as the declared base
- **THEN** the two documents SHALL be byte-identical

#### Scenario: An operator supersedes a rewritten head explicitly

- **GIVEN** a published head whose source commit was rewritten and is no longer an ancestor of any branch
- **WHEN** the operator runs the projector for publication with that commit as the declared base and names the same commit in the supersede option
- **THEN** the projector SHALL emit the document
- **AND** naming a different commit in the supersede option SHALL leave the refusal in place
