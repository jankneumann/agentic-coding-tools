# Coordinator Property Assurance

## Motivation

The coordinator's safety claims (one holder per lock, one claimant per task, results owned by the claimant) are enforced inside Postgres functions that `src/locks.py` and `src/work_queue.py` call through `db.rpc`. The property-based tests that are supposed to check those claims do not run that code. `tests/test_lock_invariants.py` and `tests/test_work_queue_invariants.py` import nothing from `src`; they exercise `EnforcedLockModel` and `EnforcedWorkQueueModel`, dataclasses defined in the test files themselves. Most of `tests/test_property_based.py` does the same with an in-file `AbstractCoordinator`. Only `tests/test_differential_policy.py` runs Hypothesis against production code. A defect in the `acquire_lock` or `claim_task` SQL cannot fail the property suites as they stand.

A review against Geoffrey Huntley's "loops of agony" article (https://ghuntley.com/agony/) and the skill packs it relies on (`antithesis-research`, `hegel`, `hegel-review`, Bombadil) found five further gaps:

- **No property catalog.** Six properties sit in a docstring and three invariants in `formal/coordination.tla`. All nine are safety properties. Nothing states liveness (an expired lock becomes acquirable again) or reachability (a run actually produced contention), and no property records the evidence it rests on.
- **No fault injection.** No test skews the clock against a lock TTL, drops the database connection during a call, or stops an agent between claim and complete.
- **Weak property discipline.** Generators draw from three keys, three agents and at most five operations. Tests run 50 to 200 examples. One oracle is `assert isinstance(holder, str)`. No property tests the reject direction, and nobody other than the author reviews the properties.
- **No check that a property can fail.** `packages/test-oracle-audit` has a `MutationRunner`, but it mutates Python and is not pointed at these properties, whose subject is SQL.
- **No property testing of the UI.** `apps/kanban-viz` has component tests only.

Success is a coordinator whose stated properties are catalogued, run against the real service and database, are each shown able to fail, and are exercised under injected faults, with every failure written up as a fault report instead of being patched in place.

## Capabilities

### Capability: Model-based stateful tests against the real coordinator

Add Hypothesis `RuleBasedStateMachine` tests that drive the real `LockService` and `WorkQueueService` against Postgres and compare every result with a reference model. The existing in-test models are kept and become the oracle: each rule applies one operation to both the service and the model, and invariants compare the database rows with the model state after every step. The tests reuse the fixtures in `tests/integration/postgres/conftest.py` and run in the existing `test-integration` CI job, which already starts ParadeDB and applies the migrations.

Rules cover the operations the TLA+ specification names: acquire, release, claim, complete, cancel, and lock expiry. A mapping table records which state-machine rule and invariant corresponds to which action and invariant in `formal/coordination.tla`, so the specification is tied to the implementation for the first time. A second set of tests issues the same operation from several connections at once, since the single-connection state machine cannot expose a race in the SQL.

The existing model-only files are relabelled so their titles no longer claim to test the coordinator, and the shared model moves to one test-support module.

**Acceptance Outcomes:**
- A state-machine test imports `LockService` and `WorkQueueService` from `src` and fails when the holder check in the `acquire_lock` SQL function is removed in a scratch database.
- After every rule, an invariant asserts that `file_locks` and `work_queue` rows equal the model's state, comparing values and not only types.
- Concurrent tests show that N simultaneous acquires of one path yield exactly one holder, and N simultaneous claims of one task yield exactly one claimant.
- A checked-in table maps each state-machine rule and invariant to its counterpart in `formal/coordination.tla`, and a test fails when a TLA+ invariant has no counterpart.
- The unit job (`pytest -m "not e2e and not integration"`) still runs without a database.

### Capability: Coordinator property catalog

Write a catalog of the coordinator's properties, following the discovery, catalog and evaluation references of the `antithesis-research` skill and leaving out its topology and SDK-assertion parts, which need the Antithesis platform. Each property has an identifier, a type (safety, liveness or reachability), the code and SQL it rests on, and a status saying whether a test exercises it. Each has its own evidence file. An open-questions list holds anything the code does not settle; for example, whether a task claimed by an agent that then dies is ever requeued is recorded as a question until the mechanism is found or confirmed absent.

Closed coordinator bugs are added as regression properties. The catalog is evaluated for coverage balance across the discovery focuses (data integrity, concurrency, failure recovery, lifecycle transitions, idempotency, security boundaries, resource boundaries) and the evaluation findings are kept with it.

**Acceptance Outcomes:**
- The catalog holds at least fifteen properties for locks and the work queue, with at least three liveness and three reachability properties.
- Every property has an evidence file that cites the specific file and line, or SQL function, that enforces it.
- A validator fails when a property lacks a type, an evidence file, or a test status, and when a test names a property identifier that is not in the catalog.
- Each property already covered by the model-based tests names the test that covers it; uncovered properties are listed as gaps.

### Capability: Property-test review discipline in the skills

Adapt the method of the `hegel` and `hegel-review` skills into this repository's own skills, without changing test engine. Hypothesis stays: `hegel-core` is built on Hypothesis and Hegel has no Python binding.

The guidance covers what the current tests lack: list every public surface before writing properties; test both the accept and the reject direction; assert the value, not only its validity; generate from the full input domain including hostile input, and bound resources where values are materialised; run thousands of cases for a deep check; record every failing property in a triage ledger with a verdict of bug or wrong property, never a weakened assertion. A review checklist covers narrowed generators, fixed inputs dressed as properties, missing directions, properties with no evidence, tolerance hacks and weakened oracles.

Add an adversarial derivation step: a reviewer agent receives the implementation and its contract but not the tests, derives the properties it would expect, and the difference from the tested set becomes review findings.

**Acceptance Outcomes:**
- `test-driven-development` links to a property-testing reference file, and its `SKILL.md` does not grow in line count.
- `parallel-review-implementation` applies the checklist when a diff adds or changes Hypothesis tests, and its findings validate against `review-findings.schema.json`.
- A fixture test using a three-value `sampled_from` generator and a type-only assertion yields a narrowed-generator finding and a weak-oracle finding.
- The adversarial reviewer's prompt, as built by the dispatcher, contains the implementation and contract and none of the test files.
- Adapted third-party text carries its MIT attribution.

### Capability: Per-property mutation check

Show that each catalogued property can fail. For each property, one targeted mutant breaks the code the property's evidence file cites, and the run records whether the property's test detects it. Most of the cited code is SQL, which the existing AST and mutmut backends cannot mutate, so this adds a SQL-mutant backend behind the `MutationRunner` protocol in `packages/test-oracle-audit`. It applies a hand-written patch to a function in a scratch database, runs the named tests, and restores the original.

The result is a property-by-mutant table. A property whose mutant survives is reported as vacuous and written up as a fault report. This is not the mutation-score guardrail planned under the `skill-rightsizing` roadmap, which scores suites produced during a replay.

**Acceptance Outcomes:**
- A SQL-mutant backend satisfies the `MutationRunner` protocol, and its `probe` returns false when no scratch database is reachable.
- Every catalogue property marked as tested has at least one mutant, and the run fails when one has none.
- Run against the model-only suites that exist today, the holder-check mutant survives; run against the model-based tests, it is detected.
- The scratch database is left with the original function definitions after a run, including a run that is interrupted.

### Capability: Fault-injection harness

Run the model-based workload while faults are injected, in a container stack that is created for the run and destroyed after it. Faults are scripted and seeded so a failure replays: clock skew applied to the database clock (lock expiry is computed with `NOW()` inside Postgres), connection drop and delay between coordinator and database, the coordinator process stopped between a claim and its completion, and a database restart during a transaction.

During and after faults the harness checks the catalogue's safety properties continuously and its liveness properties once faults stop. A failure is written as one fault report per issue, with the seed, the fault schedule and the property violated. The harness does not fix what it finds.

**Acceptance Outcomes:**
- The harness refuses to start unless the database host is one it created for the run, and a test shows it refusing a DSN for `coord.rotkohl.ai` and for the developer database on port 54322.
- Each of the four fault types has a test showing that the fault took effect, for example that the database's `NOW()` moved by the configured skew.
- A run with a fixed seed produces the same fault schedule twice.
- With a holder-check mutant applied, a faulted run writes a fault report naming the lock-exclusivity property.
- The harness runs on demand and on a schedule, and is not part of the per-push CI jobs.

### Capability: UI property tests for kanban-viz

Add Bombadil property tests for `apps/kanban-viz`, the only user interface in the repository. Bombadil drives the page with generated actions and checks properties written as TypeScript specifications. Starting properties: no uncaught exception or console error under any action sequence; every task shown appears in exactly one column; the counts shown equal the cards shown; a filter never shows a card that does not match it.

Bombadil is installed as a pinned dev dependency of the app. Its guides ship inside the binary (`bombadil skill show fuzzing`, `writing-specifications`, `investigating-failures`), so a thin repository skill points to those commands instead of copying text that would go stale.

**Acceptance Outcomes:**
- `apps/kanban-viz` has a Bombadil specification with at least four properties and a script that runs it against the app served with fixture data.
- A deliberately introduced defect, a card rendered in two columns, is caught by the run.
- A failing run writes a fault report containing the action sequence that reproduces it.
- The run is on demand and scheduled, and does not block per-push CI.

## Constraints

- Property tests must stay on Hypothesis. No item may introduce a second property-testing engine for Python.
- Fault injection and SQL mutation must never run against `coord.rotkohl.ai`, the developer database, or any database the run did not create. This must be enforced in code and covered by a test, not left to documentation.
- A failing property must be recorded before anything else happens to it. The roadmap's items shall not fix the defects they surface; each defect becomes a fault report and a separate change. No item may weaken an assertion or narrow a generator to make a property pass.
- All items shall use one fault-report format and location, defined by the first item that needs it and reusing the `evidence-ledger` skill where it fits.
- Per-push CI time must not grow by more than a few minutes. A default profile runs in the existing `test-integration` job; a deep profile with thousands of examples runs on a schedule or on demand.
- The unit job must stay free of any database dependency.
- No item may depend on the Antithesis platform, its SDK, or any paid service.
- Text adapted from `hegeldev/hegel-skill` or `antithesishq/bombadil` (MIT) or `antithesishq/antithesis-skills` (Apache-2.0) must carry attribution and the licence notice.
- Skill changes must follow the repository conventions: canonical source under `skills/`, tests under `skills/tests/<skill-name>/`, new guidance in reference files so that `SKILL.md` files do not grow, and no literal `openspec/changes/<change-id>/` path in any test.
- Every item must run with scripted, deterministic steps. No item may require a multi-agent swarm; the single adversarial reviewer in the review-discipline capability is the only agent dispatch this roadmap adds.

## Phases

### Phase 1: Test the real thing and say what should hold

- Model-based stateful tests against the real coordinator
- Coordinator property catalog

The model-based tests come first because they close the largest gap and give the catalogue something to point at. The catalogue can be written in parallel, but its coverage column is filled in from the tests.

### Phase 2: Make the properties trustworthy

- Property-test review discipline in the skills
- Per-property mutation check

The mutation check needs both Phase 1 items: tests that run real code, and a catalogue that says what each property's evidence is. The review discipline has no hard prerequisite, and uses the Phase 1 tests as its worked example.

### Phase 3: Stress and extend

- Fault-injection harness
- UI property tests for kanban-viz

The fault harness reuses the Phase 1 workload and the catalogue's liveness properties, and its acceptance uses a mutant from Phase 2. The kanban-viz item is independent of the others and has the lowest priority.

## Out of Scope

- Running workloads on the Antithesis platform, adopting its SDK assertions, or using Rewind VM.
- Replacing Hypothesis with Hegel, or adding Hegel bindings for another language.
- The article's agent-swarm chaos prompt (unrestricted `sudo`, open-ended agent count and token spend). Fault injection here is a scripted harness.
- Fixing defects found by any item. Those are separate changes.
- The mutation-score guardrail for replay suites (`add-mutation-score-guardrail`, `skill-rightsizing` roadmap) and eliminative adversarial review for debugging (`add-eliminative-adversarial-review-mode`, `evidence-grounded-debugging` roadmap). Both are related and neither is a prerequisite.
- Property tests for coordinator services other than locks and the work queue: memory, guardrails, policy engine (already covered by differential tests), merge train, review queue.
- The Supabase database backend.
- Making the TLA+ model check blocking in CI.
