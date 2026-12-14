# Add per-property SQL mutation check

> Parent roadmap: `coordinator-property-assurance`
> Change ID: `add-per-property-sql-mutation-check`
> Effort: M
> Priority: 3

## Summary

Add a SQL-mutant backend behind the MutationRunner protocol in packages/test-oracle-audit that applies a hand-written patch to a function in a scratch database, runs the named tests, and restores the original. For each catalogued property one targeted mutant breaks the code its evidence file cites, producing a property-by-mutant table; a property whose mutant survives is reported as vacuous and written up as a fault report.

## Dependencies

- `ri-01`
- `ri-02`

## Acceptance Outcomes

- A SQL-mutant backend satisfies the MutationRunner protocol, and its probe returns false when no scratch database is reachable.
- Every catalog property marked as tested has at least one mutant, and the run fails when one has none.
- Run against the pre-existing model-only suites, the holder-check mutant survives; run against the model-based state-machine tests, it is detected.
- The scratch database is left with the original function definitions after a run, including a run that is interrupted.
- The backend refuses to apply a mutant to any database the run did not create, and a test shows it refusing a DSN for coord.rotkohl.ai and for the developer database on port 54322.

## Rationale

Nothing currently shows that a property can fail, and the existing AST and mutmut backends cannot mutate the SQL the properties rest on. This needs the model-based tests (tests that run real code) and the catalog (which says what each property's evidence is). It is distinct from the replay-suite mutation-score guardrail in the skill-rightsizing roadmap.
