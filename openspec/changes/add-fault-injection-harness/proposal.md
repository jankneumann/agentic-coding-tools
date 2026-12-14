# Add fault-injection harness

> Parent roadmap: `coordinator-property-assurance`
> Change ID: `add-fault-injection-harness`
> Effort: L
> Priority: 5

## Summary

Run the model-based workload under scripted, seeded faults in a container stack created for the run and destroyed after it. Faults are database clock skew, connection drop and delay between coordinator and database, the coordinator process stopped between a claim and its completion, and a database restart during a transaction. The harness checks the catalog's safety properties continuously and its liveness properties once faults stop, and writes one fault report per issue without fixing what it finds.

## Dependencies

- `ri-01`
- `ri-02`
- `ri-04`

## Acceptance Outcomes

- The harness refuses to start unless the database host is one it created for the run, and a test shows it refusing a DSN for coord.rotkohl.ai and for the developer database on port 54322.
- Each of the four fault types has a test showing that the fault took effect, for example that the database's NOW() moved by the configured skew.
- A run with a fixed seed produces the same fault schedule twice.
- With a holder-check mutant applied, a faulted run writes a fault report naming the lock-exclusivity property, with the seed and the fault schedule.
- The harness runs on demand and on a schedule, and is not part of the per-push CI jobs.

## Rationale

No test today skews the clock against a lock TTL, drops the database connection, or stops an agent between claim and complete. The harness reuses the model-based workload and the catalog's liveness properties, and its acceptance uses a mutant from the per-property mutation check.
