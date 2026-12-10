## ADDED Requirements

### Requirement: Coordinator Work Tracker Adapter

The coordination bridge SHALL provide `CoordinatorQueueTracker`, an implementation of the work tracker port with tracker id `coordinator-work-queue`, built only on the bridge's team-queue helpers for the coordinator's reconcile, claim, listing, head-snapshot and release operations. It SHALL be the tracker the port's `resolve` function returns by default. `head` SHALL read the coordinator's head snapshot and return the stored projection digest as the base token together with the snapshot's entry states, unchanged and unfiltered, or nothing when the coordinator has no head. `publish` MUST send the token of the base the caller passed as the expected head of the reconcile call, a null expected head when the caller passed no base, and MUST NOT read the stored head itself; it MUST report a refused base as the port's reserved reason `stale_base`, and MUST report any other refusal with the coordinator's own reason code. `claim` and `claims_of` MUST return the coordinator's work-queue row id as the opaque claim reference and MUST build their results from locator fields only. `ready` MUST return the entries of the coordinator's claimable listing in the coordinator's order and MUST NOT filter or order entries itself. A helper result that reports a transport failure or an unavailable coordinator MUST be raised as `TrackerUnavailable` carrying the helper's bounded reason. The adapter MUST hold no queue rule of its own: readiness, order and serial-group exclusion remain the coordinator's.

#### Scenario: The coordinator adapter is the default tracker

- **WHEN** the work tracker port's `resolve` is called with no tracker id
- **THEN** it SHALL return a `CoordinatorQueueTracker` whose tracker id is `coordinator-work-queue`

#### Scenario: The head carries the coordinator's entry states

- **GIVEN** a coordinator whose head snapshot reports a head and the states of its entries
- **WHEN** `head` is called
- **THEN** the adapter SHALL make one head-snapshot call and no listing call
- **AND** it SHALL return the stored digest as the token and the snapshot's entry states exactly as received
- **AND** when the snapshot reports no head it SHALL return nothing

#### Scenario: Publication sends the caller's base

- **GIVEN** the coordinator holds a projection head that the caller read with `head`
- **WHEN** `publish` is called with a newer document and that head as the base
- **THEN** the adapter SHALL send the base's token as the expected head of the reconcile call
- **AND** it SHALL make no listing or head-snapshot call during `publish`
- **AND** the outcome SHALL be accepted with the coordinator's sorted entry-key lists in its report

#### Scenario: A base that is no longer the head is not replaced

- **GIVEN** a caller that read head H0, after which the coordinator's head became H1
- **WHEN** `publish` is called with base H0
- **THEN** the reconcile call SHALL carry H0's token as its expected head
- **AND** the outcome SHALL be not accepted with reason `stale_base`

#### Scenario: Readiness lookahead uses the coordinator's claimable listing

- **WHEN** `ready` is called with limit n
- **THEN** the adapter SHALL request the listing with the claimable filter and that limit and no other filter
- **AND** it SHALL return the listed entries as locators in the order received

#### Scenario: A refused base is reported for one retry

- **WHEN** the coordinator refuses a reconcile with `stale_projection_base`
- **THEN** `publish` SHALL return an outcome that is not accepted with reason `stale_base`
- **AND** it SHALL NOT retry by itself

#### Scenario: A transport failure is raised as tracker unavailable

- **WHEN** a bridge helper reports that the coordinator is unreachable during any of the six operations
- **THEN** the adapter SHALL raise `TrackerUnavailable` with the helper's reason code
- **AND** `claim` SHALL NOT return `None` for that failure

#### Scenario: The adapter passes conformance against the coordinator

- **WHEN** the work tracker port's conformance cases are run against `CoordinatorQueueTracker` bound to a PostgreSQL-backed coordinator
- **THEN** every case SHALL pass
