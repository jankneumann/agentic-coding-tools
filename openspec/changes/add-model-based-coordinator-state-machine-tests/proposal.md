# Add model-based coordinator state-machine tests

> Parent roadmap: `coordinator-property-assurance`
> Change ID: `add-model-based-coordinator-state-machine-tests`
> Effort: L
> Priority: 1

## Summary

Add Hypothesis RuleBasedStateMachine tests that drive the real LockService and WorkQueueService against Postgres and compare every result and the database rows with a reference model, plus multi-connection concurrency tests and a checked-in mapping to formal/coordination.tla. The existing model-only files are relabelled, the shared model moves to one test-support module, and the roadmap's single fault-report format and location is defined here (reusing the evidence-ledger skill where it fits) because this is the first item that can surface a defect.

## Dependencies

- None

## Acceptance Outcomes

- A state-machine test imports LockService and WorkQueueService from src and fails when the holder check in the acquire_lock SQL function is removed in a scratch database.
- After every rule, an invariant asserts that the file_locks and work_queue rows equal the reference model's state, comparing values and not only types.
- Concurrent tests show that N simultaneous acquires of one path yield exactly one holder, and N simultaneous claims of one task yield exactly one claimant.
- A checked-in table maps each state-machine rule and invariant (acquire, release, claim, complete, cancel, lock expiry) to its counterpart in formal/coordination.tla, and a test fails when a TLA+ invariant has no counterpart.
- The unit job (pytest -m "not e2e and not integration") still runs without a database, and the new tests run in the existing test-integration job under a default profile.

## Rationale

The current property suites import nothing from src, so a defect in the acquire_lock or claim_task SQL cannot fail them. This closes the largest gap named in the proposal and gives the catalog, the mutation check and the fault harness a real workload to point at.
