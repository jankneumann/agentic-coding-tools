## ADDED Requirements

### Requirement: Coordinator Work Tracker Adapter

The coordination bridge SHALL provide `CoordinatorQueueTracker`, an implementation of the work tracker port with tracker id `coordinator-work-queue`, built only on the bridge's team-queue helpers for the coordinator's reconcile, claim, listing and release operations. It SHALL be the tracker the port's `resolve` function returns by default. `publish` MUST supply the coordinator's stored projection head as the compare-and-swap base without the caller passing it, MUST report a refused base as the port's reserved reason `stale_base`, and MUST report any other refusal with the coordinator's own reason code. `claim` and `claims_of` MUST return the coordinator's work-queue row id as the opaque claim reference and MUST build their results from locator fields only. `ready` MUST return entries whose state is `ready` and whose row is unclaimed, in ascending rank. A helper result that reports a transport failure or an unavailable coordinator MUST be raised as `TrackerUnavailable` carrying the helper's bounded reason. The adapter MUST hold no queue rule of its own: readiness, order and serial-group exclusion remain the coordinator's.

#### Scenario: The coordinator adapter is the default tracker

- **WHEN** the work tracker port's `resolve` is called with no tracker id
- **THEN** it SHALL return a `CoordinatorQueueTracker` whose tracker id is `coordinator-work-queue`

#### Scenario: Publication supplies the stored head

- **GIVEN** the coordinator holds a projection head
- **WHEN** `publish` is called with a newer document and no head argument
- **THEN** the adapter SHALL send that stored head as the expected head of the reconcile call
- **AND** the outcome SHALL be accepted with the coordinator's sorted entry-key lists in its report

#### Scenario: A refused base is reported for one retry

- **WHEN** the coordinator refuses a reconcile with `stale_projection_base`
- **THEN** `publish` SHALL return an outcome that is not accepted with reason `stale_base`
- **AND** it SHALL NOT retry by itself

#### Scenario: A transport failure is raised as tracker unavailable

- **WHEN** a bridge helper reports that the coordinator is unreachable during any of the five operations
- **THEN** the adapter SHALL raise `TrackerUnavailable` with the helper's reason code
- **AND** `claim` SHALL NOT return `None` for that failure

#### Scenario: The adapter passes conformance against the coordinator

- **WHEN** the work tracker port's conformance cases are run against `CoordinatorQueueTracker` bound to a PostgreSQL-backed coordinator
- **THEN** every case SHALL pass
