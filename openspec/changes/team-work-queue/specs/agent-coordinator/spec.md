## ADDED Requirements

### Requirement: Team Queue Reconciliation

The coordinator SHALL provide an operation that atomically converges its `roadmap_item` work-queue rows and their entry records to one published team-queue projection document, serialized by a queue-wide transaction lock. The operation MUST validate the document against the team-queue projection schema, MUST refuse a document with a null source commit, and MUST apply a compare-and-swap on the stored projection head. It SHALL insert missing entries, update changed entries, mark entries terminal when the document says `completed` or `failed`, cancel non-terminal rows absent from the document, remove the entry record of a terminal row absent from the document while leaving that row's status, and reactivate a terminal row whose entry is non-terminal in the document. It MUST NOT itself refuse a document for regressing stored state: that check is the publisher's and runs before the document is reconciled. It MUST NOT return queue fields as authoritative execution state, and a replay of the head's own document SHALL converge rows again.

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

- **WHEN** a document is reconciled with an expected head that is not the stored head, and its source commit equals an earlier head's source commit recorded in head history and is not the current head's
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

`claim_task` SHALL withhold a `roadmap_item` row unless its entry state is `ready` and no other entry of the same serial group is claimed, running, or `in_flight`, and SHALL order claimable `roadmap_item` rows by ascending published rank. Claim eligibility and order MUST NOT depend on whether the claiming agent's principal owns the entry. The claimability predicate (entry state `ready` and no other entry of the serial group claimed, running, or `in_flight`) MUST have one definition in the database, used by `claim_task` and by the claimable listing. For rows without an entry record the selection predicates and order MUST be identical to the order before this change: priority ascending, then creation time ascending.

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

The coordinator SHALL provide a read operation that lists team-queue entries with entry key, roadmap id, item id, change id, state, hold reason, rank, serial group, owner attribution, dependency edges, row status, and claimant, ordered by rank with terminal entries last, and filterable by state, owner principal, and claimant. The listing SHALL also return the stored projection head. The listing SHALL additionally accept a claimable filter. With it the listing MUST return exactly the entries that successive `roadmap_item` claims would return if nothing else changed, in that order: entries whose row is pending and for which the claimability predicate used by `claim_task` holds, at most one entry per serial group (its lowest-ranked such entry), in ascending rank, with the limit applied last. The claimable filter MUST NOT be combinable with the state, owner or claimant filter, and the read MUST NOT claim or lock any row.

#### Scenario: Entries are attributed to owner and source item

- **GIVEN** a reconciled document with entries owned by two principals
- **WHEN** the listing is requested
- **THEN** each row SHALL carry its owner ids and its roadmap id and item id

#### Scenario: An agent lists its own claims

- **WHEN** the listing is requested with the claimant filter set to an agent id
- **THEN** only entries whose row is claimed or running for that agent SHALL be returned

#### Scenario: A serial-group peer of a claimed entry is not listed as claimable

- **GIVEN** two entries with state `ready` in one serial group, one of which is claimed, and one ungrouped entry with state `ready`
- **WHEN** the listing is requested with the claimable filter
- **THEN** it SHALL return only the ungrouped entry
- **AND** a claim for `roadmap_item` made next SHALL return that entry, and the claim after it SHALL return `no_tasks_available`

#### Scenario: A serial-group peer of an in-flight entry is not listed as claimable

- **GIVEN** an entry with state `ready` whose serial group contains an entry with state `in_flight` and a pending row
- **WHEN** the listing is requested with the claimable filter
- **THEN** the `ready` entry SHALL NOT be returned

#### Scenario: The claimable listing equals the claim sequence

- **GIVEN** generated entry sets with mixed states, claims and serial groups
- **WHEN** the claimable listing is read and then `roadmap_item` claims are made until none is available, with no release in between
- **THEN** the entry keys claimed, in order, SHALL equal the entry keys the listing returned
- **AND** the listing SHALL have changed no row

#### Scenario: The claimable filter excludes other filters

- **WHEN** the listing is requested with the claimable filter together with a state, owner or claimant filter
- **THEN** the request SHALL be rejected as a validation failure and no entries SHALL be returned

### Requirement: Team Queue Head Snapshot

The coordinator SHALL provide a read operation that returns the stored projection head, or nothing when no document was reconciled, together with the stored state of every team-queue entry keyed by entry key. Head and states MUST come from one consistent read, so that the states are those the head's document produced. The result MUST be complete: it MUST NOT be limited, paged or filtered, and it MUST include terminal entries. An entry whose record a reconcile removed MUST NOT appear. The operation MUST NOT claim, lock or change any row, and the states it returns MUST NOT be offered as execution state; they exist so that a publisher can check a derived projection against what was last published.

#### Scenario: The snapshot lists every entry state with its head

- **GIVEN** a reconciled document with ready, held, in-flight, completed and failed entries, one of the ready entries claimed
- **WHEN** the head snapshot is read
- **THEN** it SHALL return the stored head and one state per entry key, equal to the state the document gave that entry
- **AND** the claimed entry SHALL read `ready`

#### Scenario: The snapshot is not truncated

- **GIVEN** a reconciled document with more entries than the listing's maximum page
- **WHEN** the head snapshot is read
- **THEN** it SHALL return a state for every entry

#### Scenario: An empty queue has no head and no states

- **GIVEN** no projection head exists
- **WHEN** the head snapshot is read
- **THEN** the head SHALL be null and the entry states SHALL be empty

#### Scenario: A removed entry leaves the snapshot

- **GIVEN** a reconciled document, after which a second document that omits one completed entry and one ready entry is reconciled
- **WHEN** the head snapshot is read
- **THEN** it SHALL return the second document's head and SHALL list neither omitted entry

### Requirement: Team Queue Transport Parity

HTTP, direct MCP, HTTP-proxy MCP, and `coordination-cli` SHALL map team-queue reconcile, release, list and head snapshot to the same service contract. HTTP successes SHALL match the contracted response schemas, and authentication, policy, validation and compare-and-swap failures SHALL be 4xx RFC 7807 Problems. MCP and CLI failures SHALL use the discriminated `{success: false, reason}` envelope without success-only fields.

#### Scenario: Direct and proxy MCP agree

- **WHEN** direct MCP and HTTP-proxy MCP reconcile the same valid document
- **THEN** both SHALL return structurally equal inserted, updated, released, cancelled and suspect-claim lists

#### Scenario: A compare-and-swap failure is a Problem over HTTP

- **WHEN** HTTP reconciliation fails with `stale_projection_base`
- **THEN** the response SHALL be a 409 Problem whose body includes the stored head digest
- **AND** it SHALL NOT use a success schema

#### Scenario: The claimable listing agrees across transports

- **GIVEN** a reconciled queue in which an entry with state `ready` shares a serial group with a claimed entry
- **WHEN** the claimable listing is requested over HTTP, direct MCP, HTTP-proxy MCP and `coordination-cli`
- **THEN** all four SHALL return the same entry keys in the same order
- **AND** none SHALL include the peer of the claimed entry

#### Scenario: The head snapshot agrees across transports

- **GIVEN** a reconciled queue
- **WHEN** the head snapshot is read over HTTP, direct MCP, HTTP-proxy MCP and `coordination-cli`
- **THEN** all four SHALL return the same head digest and the same entry states

#### Scenario: The CLI reconciles from a document file

- **WHEN** an operator runs `coordination-cli work team-queue reconcile` with a document path and an expected head
- **THEN** the CLI SHALL validate and delegate the document without altering it
