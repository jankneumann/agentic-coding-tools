## ADDED Requirements

### Requirement: Team Queue Reconciliation

The coordinator SHALL provide an operation that atomically converges its `roadmap_item` work-queue rows and their entry records to one published team-queue projection document, serialized by a queue-wide transaction lock. The operation MUST validate the document against the team-queue projection schema, MUST refuse a document with a null source commit, and MUST apply a compare-and-swap on the stored projection head. It SHALL insert missing entries, update changed entries, mark entries terminal when the document says `completed` or `failed`, cancel non-terminal rows absent from the document, and reactivate a terminal row whose entry is non-terminal in the document. It MUST NOT return queue fields as authoritative execution state, and a replay of the head's own document SHALL converge rows again.

#### Scenario: First publication creates attributed entries

- **GIVEN** no projection head exists
- **WHEN** a valid document with a null expected head is reconciled
- **THEN** one `roadmap_item` row SHALL exist per entry
- **AND** each entry record SHALL store the entry's roadmap id, item id, change id, state, rank, serial group, and owner attribution

#### Scenario: Deleting rows and replaying rebuilds the same entries

- **GIVEN** a reconciled document
- **WHEN** every `roadmap_item` row is deleted and the same document is reconciled again
- **THEN** the entry listing, normalized to exclude row ids and timestamps, SHALL equal the listing before deletion

#### Scenario: A stale base is rejected

- **WHEN** a document is reconciled with an expected head that is not the stored head and whose digest is not the stored head's digest
- **THEN** the operation SHALL fail with `stale_projection_base` and report the stored head
- **AND** no row SHALL change

#### Scenario: A regressed source commit is rejected

- **WHEN** a document's source commit equals an earlier head's source commit recorded in head history and is not the current head's
- **THEN** the operation SHALL fail with `stale_source_commit`

#### Scenario: Removed items are cancelled

- **WHEN** a non-terminal entry present in the stored set is absent from the reconciled document
- **THEN** its row SHALL become `cancelled` and its entry record SHALL be removed
- **AND** its entry key SHALL appear in the sorted `cancelled` list of the response

#### Scenario: Terminal state comes from the document

- **WHEN** the document gives an entry state `completed` or `failed`
- **THEN** its row SHALL take that status whatever its previous non-terminal status, and any claim SHALL be cleared

#### Scenario: Reserved surface is rejected outside reconciliation

- **WHEN** an ordinary submission uses task type `roadmap_item`, or any insert or update outside reconciliation sets the label `projection:roadmap-item`
- **THEN** it SHALL be rejected with `reserved_task_type` or a constraint error before persistence

#### Scenario: Publication requires projection authority

- **WHEN** an agent without the `publish_work_projection` operation on the resource `team-queue` requests reconciliation
- **THEN** the request SHALL be denied before any mutation

### Requirement: Team Queue Claim Ordering

`claim_task` SHALL withhold a `roadmap_item` row unless its entry state is `ready` and no other entry of the same serial group is claimed, running, or `in_flight`, and SHALL order claimable `roadmap_item` rows by ascending published rank. Claim eligibility and order MUST NOT depend on whether the claiming agent's principal owns the entry. For rows without an entry record the selection predicates and order MUST be identical to the order before this change: priority ascending, then creation time ascending.

#### Scenario: The lowest-ranked ready entry is claimed first

- **GIVEN** ready entries with ranks 3, 7 and 9
- **WHEN** an agent claims with task type `roadmap_item`
- **THEN** it SHALL receive the entry with rank 3

#### Scenario: Claiming is independent of entry owner

- **GIVEN** every ready entry is owned by principal A
- **WHEN** an agent registered to no principal, or to principal B, claims
- **THEN** it SHALL receive the lowest-ranked ready entry

#### Scenario: Non-ready entries are never returned

- **WHEN** the only entries have state `blocked`, `held`, or `in_flight`
- **THEN** a claim for `roadmap_item` SHALL return `no_tasks_available`

#### Scenario: A serial group admits one live claim

- **GIVEN** two ready entries in one serial group
- **WHEN** twenty agents claim concurrently
- **THEN** at most one entry of that group SHALL be claimed at any time

#### Scenario: Entries are claimed exactly once

- **WHEN** twenty agents claim concurrently over fifty ready entries with no serial group
- **THEN** no entry SHALL be returned to two agents

#### Scenario: Ordinary claim order is unchanged

- **GIVEN** no entry records exist
- **WHEN** the revised and the previous `claim_task` are run against identical generated work-queue contents
- **THEN** both SHALL select the same row for every claim

#### Scenario: The claim result carries locators only

- **WHEN** a `roadmap_item` row is claimed
- **THEN** its `input_data` SHALL contain exactly the entry key, roadmap id, item id and change id

### Requirement: Team Queue Claim Lifecycle

A claim on a `roadmap_item` row SHALL end only through canonical evidence or an explicit authorized release. Reconciliation SHALL release a claimed row when the document gives its entry state `blocked` or `held`, SHALL keep a claimed row whose entry is `ready` or `in_flight`, and SHALL report a kept claim older than the supplied grace period whose entry is still `ready` as a suspect claim without releasing it. `complete_task` MUST refuse a `roadmap_item` row with `projection_owned`. An explicit release operation SHALL return a claimed row to `pending` and MUST require projection authority, except that an agent MAY release its own claim.

#### Scenario: A held entry releases its claim

- **GIVEN** a claimed entry
- **WHEN** a reconciled document gives that entry state `held`
- **THEN** the row SHALL be `pending` with no claimant
- **AND** the entry key SHALL appear in the response's `released` list

#### Scenario: A live claim is not released by time

- **GIVEN** an entry claimed longer ago than the grace period
- **WHEN** a reconciled document still gives that entry state `ready`
- **THEN** the row SHALL remain claimed by the same agent
- **AND** the entry key SHALL appear in the response's `suspect_claims` list

#### Scenario: A claimant cannot complete a queue entry

- **WHEN** an agent calls `complete_work` on a `roadmap_item` row
- **THEN** the call SHALL fail with `projection_owned` and the row SHALL be unchanged

#### Scenario: A claimant releases its own claim

- **WHEN** the claiming agent calls the release operation for its entry
- **THEN** the row SHALL return to `pending`

#### Scenario: Another agent cannot release a claim without authority

- **WHEN** an agent that is neither the claimant nor a projection publisher calls the release operation
- **THEN** the call SHALL be denied and the claim SHALL be unchanged

### Requirement: Team Queue Listing

The coordinator SHALL provide a read operation that lists team-queue entries with entry key, roadmap id, item id, change id, state, hold reason, rank, serial group, owner attribution, dependency edges, row status, and claimant, ordered by rank with terminal entries last, and filterable by state, owner principal, and claimant. The listing SHALL also return the stored projection head.

#### Scenario: Entries are attributed to owner and source item

- **GIVEN** a reconciled document with entries owned by two principals
- **WHEN** the listing is requested
- **THEN** each row SHALL carry its owner ids and its roadmap id and item id

#### Scenario: An agent lists its own claims

- **WHEN** the listing is requested with the claimant filter set to an agent id
- **THEN** only entries whose row is claimed or running for that agent SHALL be returned

### Requirement: Team Queue Transport Parity

HTTP, direct MCP, HTTP-proxy MCP, and `coordination-cli` SHALL map team-queue reconcile, release and list to the same service contract. HTTP successes SHALL match the contracted response schemas, and authentication, policy, validation and compare-and-swap failures SHALL be 4xx RFC 7807 Problems. MCP and CLI failures SHALL use the discriminated `{success: false, reason}` envelope without success-only fields.

#### Scenario: Direct and proxy MCP agree

- **WHEN** direct MCP and HTTP-proxy MCP reconcile the same valid document
- **THEN** both SHALL return structurally equal inserted, updated, released, cancelled and suspect-claim lists

#### Scenario: A compare-and-swap failure is a Problem over HTTP

- **WHEN** HTTP reconciliation fails with `stale_projection_base`
- **THEN** the response SHALL be a 409 Problem whose body includes the stored head digest
- **AND** it SHALL NOT use a success schema

#### Scenario: The CLI reconciles from a document file

- **WHEN** an operator runs `coordination-cli work team-queue reconcile` with a document path and an expected head
- **THEN** the CLI SHALL validate and delegate the document without altering it
