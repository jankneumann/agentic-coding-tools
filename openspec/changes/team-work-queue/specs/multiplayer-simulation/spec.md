## ADDED Requirements

### Requirement: Shared Queue Scenario

The multiplayer simulation harness SHALL include a `shared-queue-two-principals` scenario and a single-principal control that exercise the real team-queue projector against the simulated world and an in-memory reference of the coordinator's reconcile and claim rules, with no network access and no database. The reference MUST pass the same conformance fixture that the coordinator's reconciliation is tested against. Every pinned expectation MUST carry a comment naming the roadmap item that established or will change it.

#### Scenario: Two principals share one attributed queue

- **WHEN** the scenario runs with two principals each owning one roadmap
- **THEN** the report SHALL show entries from both roadmaps, each with its owner and source item

#### Scenario: Claim order follows the policy and ignores the claimer's principal

- **WHEN** the scenario claims with an agent owned by neither principal, under `item_priority` and then under `principal_order`
- **THEN** the recorded claim sequence SHALL equal the rank order of each policy

#### Scenario: A rebuilt queue is equivalent

- **WHEN** the scenario discards every reference row and reconciles the same projection again
- **THEN** the normalized entry listing SHALL equal the listing before the discard

#### Scenario: A serial group never runs concurrently

- **WHEN** two entries with overlapping declared scopes are ready and two agents claim
- **THEN** the report SHALL record at most one live claim in that group at every tick

#### Scenario: The single-principal control makes no queue call

- **WHEN** the control scenario runs with one principal
- **THEN** the projector SHALL report ownership mode `solo`
- **AND** the scenario SHALL record zero reconcile and zero team-queue claim calls

#### Scenario: Reference and coordinator share one conformance fixture

- **WHEN** the conformance fixture's cases are executed against the in-memory reference
- **THEN** every case's resulting rows SHALL equal the fixture's expected rows
