# Add coordinator property catalog

> Parent roadmap: `coordinator-property-assurance`
> Change ID: `add-coordinator-property-catalog`
> Effort: M
> Priority: 2

## Summary

Write a catalog of lock and work-queue properties, each with an identifier, a type (safety, liveness or reachability), the code and SQL it rests on, a test status, and its own evidence file, together with an open-questions list, regression properties from closed coordinator bugs, and a coverage-balance evaluation. A validator enforces the catalog's shape and its links to tests.

## Dependencies

- `ri-01`

## Acceptance Outcomes

- The catalog holds at least fifteen properties for locks and the work queue, with at least three liveness and three reachability properties.
- Every property has an evidence file that cites the specific file and line, or SQL function, that enforces it.
- A validator fails when a property lacks a type, an evidence file, or a test status, and when a test names a property identifier that is not in the catalog.
- Each property covered by the model-based state-machine tests names the test that covers it, and uncovered properties are listed as gaps.
- An open-questions list and a coverage evaluation across the seven discovery focuses (data integrity, concurrency, failure recovery, lifecycle transitions, idempotency, security boundaries, resource boundaries) are checked in alongside the catalog.

## Rationale

Today six properties sit in a docstring and three invariants in the TLA+ file, all safety, with no recorded evidence. The catalog states what should hold, including liveness and reachability, and is the index the mutation check and fault harness read from; its coverage column is filled in from the model-based tests.
