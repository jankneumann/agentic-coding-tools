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

`prepare_delegated_batch` SHALL accept an optional item restriction and an optional queue claim. When an item restriction is supplied it MUST admit only the named items and MUST apply every existing admission, scope and isolation rule to them. When a queue claim is supplied it SHALL record `queue_claim` with the claimed task id, entry key and claimant on each prepared attempt, and that property MUST validate against the delegated dispatch attempt schema. With neither argument its behavior and persisted attempt records SHALL be identical to the behavior before this change.

#### Scenario: A claimed entry prepares exactly its item

- **GIVEN** three ready items in a roadmap
- **WHEN** `prepare_delegated_batch` is called with an item restriction naming one of them and a queue claim
- **THEN** exactly one attempt SHALL be persisted, for that item
- **AND** it SHALL carry the supplied `queue_claim`

#### Scenario: A restricted item that is not ready is not dispatched

- **WHEN** the item restriction names an item that is not in the ready list
- **THEN** no attempt SHALL be persisted and the result SHALL contain no request

#### Scenario: Unrestricted preparation is unchanged

- **WHEN** `prepare_delegated_batch` is called without an item restriction or queue claim
- **THEN** the persisted attempts SHALL contain no `queue_claim` property
- **AND** the existing delegated-batch tests SHALL pass unmodified
