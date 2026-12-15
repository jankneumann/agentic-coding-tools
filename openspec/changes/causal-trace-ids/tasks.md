# Tasks — causal-trace-ids

> Change ID: `causal-trace-ids` · Roadmap item `multiplayer-collaboration/ri-03`

Sizes follow the plan-feature sizing table (XS / S / M / L). TDD ordering: every test task
precedes the implementation task it verifies, which depends on it. Spec scenario references
name `causal-trace / "<scenario>"` in `specs/causal-trace/spec.md`; design decisions reference
`design.md`; contract references are relative to this change's `contracts/`. No task is XL and
none is L (see design D16). Tests locate this change directory with `change_dir()`, never by a
literal path. Phase numbers match the work packages in `work-packages.yaml`.

## Status

- [x] Planning
- [ ] Implementation
- [ ] Testing
- [ ] Review
- [ ] Done

## Phase 1 — Contracts (wp-contracts)

- [ ] 1.1 Write `skills/tests/trace-context/test_schema_copies.py` pinning the envelope schema (S)
      Asserts `openspec/schemas/trace-context.schema.json` is byte-identical to the copy under
      `skills/trace-context/install_assets/openspec/schemas/` and to the draft in this change
      (via `change_dir()`), parses as Draft 2020-12, and that the `trace` property inlined in
      the two phase-record schemas equals `$defs/ActionTrace`.
      **Spec scenarios**: causal-trace / "Schema copies pinned"
      **Contracts**: schemas/trace-context.schema.json
      **Design decisions**: D1, D11, D14
      **Dependencies**: none
- [ ] 1.2 Promote `trace-context.schema.json` to its two stable homes (S)
      Copy the draft to `openspec/schemas/` and to
      `skills/trace-context/install_assets/openspec/schemas/`.
      **Contracts**: schemas/trace-context.schema.json
      **Design decisions**: D1
      **Dependencies**: 1.1
- [ ] 1.3 Add the shared chain fixtures under `skills/tests/trace-context/fixtures/chains/` (S)
      Valid and invalid envelopes: root, child, self-caused, empty chain, chain not ending in
      a human, agent after the human, three-entry delegated chain, root with non-zero hop.
      Each fixture file states the expected verdict so both implementations assert the same
      thing.
      **Spec scenarios**: causal-trace / "Root envelope validates", "Self-caused envelope
      rejected", "Chain ends in a human"
      **Design decisions**: D1, D14
      **Dependencies**: 1.2
- [ ] 1.4 Extend `phase-record.schema.json` with an optional `trace` property (S)
      Also `handoff-local-fallback.schema.json` (through its `payload`). Inline the
      `ActionTrace` definition; existing fixtures under
      `skills/tests/phase-record-compaction/fixtures/` must still validate unmodified.
      **Spec scenarios**: causal-trace / "Trace written with the coordinator unavailable"
      (schema half)
      **Design decisions**: D11
      **Dependencies**: 1.1
- [ ] 1.5 Create the test package skeleton `skills/tests/trace-context/` (S)
      `__init__.py` and `conftest.py` with `make_repo(tmp_path, humans=..., git_email=...)`
      and a `block_network` fixture, so later packages only add modules.
      **Design decisions**: D14
      **Dependencies**: none
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 2 — Git-native library (wp-skill-trace)

- [ ] 2.1 Write `skills/tests/trace-context/test_trace_context.py` for the envelope (M)
      `new_root`, `child`, `to_dict`/`from_dict`, `validate_chain`, the fixture set from 1.3,
      `CausalLoopError` at `TRACE_MAX_HOPS`, `from_event`.
      **Spec scenarios**: causal-trace / "Root envelope validates", "Child envelope keeps the
      correlation", "Self-caused envelope rejected", "Local derivation guarded"
      **Contracts**: schemas/trace-context.schema.json
      **Design decisions**: D1, D8, D10
      **Dependencies**: 1.3, 1.5
- [ ] 2.2 Create `skills/trace-context/scripts/trace_context.py` with the `TraceContext` core (M)
      Dataclasses, ID minting, `child()`, validation, the local loop guard.
      **Dependencies**: 2.1
- [ ] 2.3 Write `test_carriers.py` for the env, header, text codecs (S)
      `to_env`/`from_env` round trip through a subprocess, `to_headers`/`from_headers`,
      `format_on_behalf_of`/`parse_on_behalf_of`, `is_echo`.
      **Spec scenarios**: causal-trace / "Environment round trip", "Chain text codec round
      trip", "Own action's event is an echo", "Another agent's event is not an echo"
      **Design decisions**: D5, D8, D10
      **Dependencies**: 2.1
- [ ] 2.4 Implement the carriers in `trace_context.py` (S)
      **Dependencies**: 2.3
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 2.5 Write `test_resolution.py` for `resolve_on_behalf_of` (S)
      Solo with one declared human, solo with none (`git:<email>` and `repository-default`),
      team via `TRACE_ON_BEHALF_OF`, team via git email match, team unresolved raising
      `PrincipalUnresolvedError`; asserts no read from standard input.
      **Spec scenarios**: causal-trace / "Chain ends in a human", "Delegated chain preserved",
      "Team mode without a resolvable human", "No new prompts in solo mode"
      **Design decisions**: D6, D10
      **Dependencies**: 2.1
- [ ] 2.6 Implement `resolve_on_behalf_of` on top of `ownership-runtime` (S)
      **Dependencies**: 2.5
- [ ] 2.7 Write `test_current_trace.py` for `current_trace` plus the `chain` command (M)
      Env wins; else latest phase record of the change (session-log `**Trace**` line or local
      handoff file, active or archived change); else a new root; `chain_for_change` returns
      latest-to-root nodes with `complete`; CLI exit codes and `--json`.
      **Spec scenarios**: causal-trace / "Current trace for a change", "Local chain
      reconstruction"
      **Design decisions**: D9, D10, D11
      **Dependencies**: 2.1
- [ ] 2.8 Implement `current_trace`, `chain_for_change`, the CLI entry point (M)
      **Dependencies**: 2.7
- [ ] 2.9 Write `test_coordinator_independence.py` (S)
      Runs the library with `COORDINATION_API_URL` unset and socket creation blocked; asserts
      no module under `agent-coordinator/` is imported.
      **Spec scenarios**: causal-trace / "Works with no coordinator"
      **Design decisions**: D10
      **Dependencies**: 2.8
- [ ] 2.10 Write `skills/trace-context/SKILL.md` (S)
      Import surface, carriers, mode contract, the stability promise for `ri-04`; register the
      skill in `docs/skills-catalogue.md` is left to 8.4.
      **Design decisions**: D10, D15
      **Dependencies**: 2.8
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 3 — Coordinator trace core (wp-coordinator-core)

- [ ] 3.1 Write `agent-coordinator/tests/test_trace_context.py` for the envelope plus ambient context (M)
      Same fixture set as 2.1 (read by repository-relative path), `use_trace` set/reset,
      isolation between concurrent tasks, survival across `asyncio.create_task`.
      **Spec scenarios**: causal-trace / "Root envelope validates", "Child envelope keeps the
      correlation", "Records of one operation share an action"
      **Contracts**: schemas/trace-context.schema.json
      **Design decisions**: D1, D2, D4, D14
      **Dependencies**: 1.3
- [ ] 3.2 Create `agent-coordinator/src/trace_context.py` with `TraceContext` plus the ambient API (M)
      **Dependencies**: 3.1
- [ ] 3.3 Write `test_trace_resolution.py` for principal resolution (M)
      Precedence asserted > key-bound > process default > solo > sentinel; 403 on a
      contradicting assertion; `unknown_principal`; `principal_required` for a mutating request
      in team mode; read-only requests never rejected; startup failure without an operator
      principal in team mode; `TRACE_ENFORCEMENT=off`.
      **Spec scenarios**: causal-trace / "Asserted registered human accepted", "Assertion
      contradicting the key-bound human rejected", "Unregistered asserted human rejected in
      team mode", "Delegated chain preserved", "Solo chain resolves to the sole principal",
      "No declared human uses the sentinel", "Team-mode start without an operator principal
      fails", "Unresolvable principal rejected in team mode"
      **Design decisions**: D6
      **Dependencies**: 3.1
- [ ] 3.4 Add `TraceConfig` to `config.py` (S)
      `max_hops` (`TRACE_MAX_HOPS`, default 32), `enforcement` (`TRACE_ENFORCEMENT`), operator
      principal (`COORDINATOR_OPERATOR_PRINCIPAL`), optional `principal` in API key identities.
      **Dependencies**: 3.3
- [ ] 3.5 Implement `resolve_chain` with the team-mode startup check (M)
      **Dependencies**: 3.3, 3.4
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 3.6 Write `test_trace_audit.py` for audit entries (M)
      Ambient inheritance, explicit `trace=` override, root when no context, sentinel row when
      resolution raises (fault injection), `correlation_id` filter, `causal_chain()` result
      shapes against a stub database, the 250 µs hot-path budget.
      **Spec scenarios**: causal-trace / "Entry inherits the ambient trace", "Entry without a
      context becomes a root", "Resolution failure does not drop the entry", "Complete chain to
      a human request", "Chain broken at an unknown cause", "Entry written before the change",
      "Cyclic data terminates"
      **Contracts**: db/schema.sql
      **Design decisions**: D3, D4, D9
      **Dependencies**: 3.2
- [ ] 3.7 Extend `audit.py` with trace capture (M)
      `AuditEntry` fields, `log_operation(trace=...)`, triage-buffer entry, `query(correlation_id=...)`.
      **Dependencies**: 3.6, 3.5
- [ ] 3.8 Add `AuditService.causal_chain()` with the `CausalChain` result types (S)
      **Dependencies**: 3.6, 3.7
- [ ] 3.9 Write `test_trace_guard.py` for `establish_trace` (S)
      Known cause authoritative, unknown cause from client hop, `trace_mismatch`, limit
      boundary, understated hop, rejection audited, enforcement off.
      **Spec scenarios**: causal-trace / "Known cause is authoritative", "Unknown cause accepted
      from the client", "Conflicting correlation rejected", "Chain at the limit accepted",
      "Chain over the limit rejected", "Understated hop cannot evade the guard"
      **Design decisions**: D8
      **Dependencies**: 3.2
- [ ] 3.10 Implement `establish_trace` with the cached cause lookup (M)
      **Dependencies**: 3.9, 3.8
- [ ] 3.11 Add the `reparent_current` cases to `test_trace_guard.py` (S)
      Fields kept (`action_id`, `on_behalf_of`, `attribution_source`) versus taken from the
      cause (`correlation_id`, `origin`, `causation_id`, `hop + 1`); the context stays
      re-parented after the calling coroutine returns; later `log_operation()` rows carry the
      new fields; limit boundary, 409 over the limit, enforcement off; `TraceReparentError`
      once an audit entry captured the old context.
      **Spec scenarios**: causal-trace / "Re-parented operation has one set of causal fields",
      "Re-parenting after a write is refused"
      **Design decisions**: D4, D8, D17
      **Dependencies**: 3.9
- [ ] 3.12 Implement `reparent_current` with its capture check (S)
      Publishes the effective envelope for the response headers.
      **Dependencies**: 3.11, 3.10
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 4 — Coordinator records (wp-coordinator-records)

- [ ] 4.1 Write `test_trace_approval.py` (S)
      Includes the decision consistency cases: with a recording stub database, a decision
      made under a header-less root and one made under foreign trace headers each yield a
      `decision_trace`, an `app.trace` setting on the decision update and a following
      `log_operation()` row with identical correlation, cause and hop; a null submission
      `trace` is not re-parented; a submission at the hop limit is rejected with the row
      untouched.
      **Spec scenarios**: causal-trace / "Submission records its trace", "Decision chains to
      the submission", "Expired request attributed to the operator", "Old row reads cleanly",
      "Header-less decision is recorded consistently", "Decision with foreign trace headers is
      re-parented", "Decision beyond the hop limit rejected"
      **Contracts**: db/schema.sql
      **Design decisions**: D13, D17
      **Dependencies**: 3.5, 3.12
- [ ] 4.2 Extend `approval.py` with `trace` plus `decision_trace` (S)
      `decide_request()` calls `reparent_current(submission_trace)` before the decision
      update and stores the ambient envelope.
      **Dependencies**: 4.1
- [ ] 4.3 Write `test_trace_handoffs.py` (S)
      Includes the supplied-envelope cases: the `trace.action_recorded` entry under P, the
      write's own entry re-parented onto P with no trace headers, `trace_mismatch` against a
      recorded cause with nothing stored, an unrecorded cause accepted, no entry under P when
      the RPC fails.
      **Spec scenarios**: causal-trace / "Handoff stores a supplied trace", "Handoff without a
      supplied trace uses the ambient one", "Supplied phase action is recorded in the spine",
      "Supplied trace contradicting its recorded cause rejected", "Earlier phase never
      uploaded leaves an honest gap"
      **Contracts**: db/schema.sql
      **Design decisions**: D3, D5, D11, D17
      **Dependencies**: 3.7, 3.12
- [ ] 4.4 Extend `handoffs.py` with `trace` on write plus read (S)
      A supplied envelope is validated, the request is re-parented onto it, and it is
      recorded with `trace.action_recorded` after the row is stored (D17).
      **Dependencies**: 4.3
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 4.5 Write `test_trace_events.py` (M)
      `CoordinatorEvent.trace` parse/serialize, truncation keeps `trace`, bus normalization of
      a trace-less payload, `for_current_action`, `is_echo`, `from_event().child()` hop rule.
      **Spec scenarios**: causal-trace / "Python-built event carries the ambient trace",
      "Truncation preserves trace", "Trace-less payload normalized", "Own action's event is an
      echo", "Another agent's event is not an echo"
      **Contracts**: events/coordinator-event.schema.json
      **Design decisions**: D7, D8
      **Dependencies**: 3.5
- [ ] 4.6 Extend `event_bus.py` with the event trace (M)
      **Dependencies**: 4.5
- [ ] 4.7 Write `test_trace_db_setting.py` for the transaction-local setting (S)
      With an ambient trace each write runs `set_config('app.trace', …, true)` inside one
      transaction; with none the statements are unchanged.
      **Spec scenarios**: causal-trace / "Trigger-built event carries the causing action"
      (client half)
      **Design decisions**: D7
      **Dependencies**: 3.2
- [ ] 4.8 Set `app.trace` in `DirectPostgresClient` writes (S)
      **Dependencies**: 4.7
- [ ] 4.9 Route watchdog events through `CoordinatorEvent.for_current_action` (S)
      Each watchdog run uses a scheduled root attributed to the operator principal.
      **Spec scenarios**: causal-trace / "Internal action attributed to the operator"
      **Design decisions**: D4, D7
      **Dependencies**: 4.6
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 5 — Coordinator API surface (wp-coordinator-api)

- [ ] 5.1 Write `test_trace_api.py` for context establishment over HTTP (M)
      Header-less root, response headers, asserted chain, 403 / 422 / 409 mappings, an old
      client writing a handoff, body `trace` on `/handoffs/write`. Over HTTP: a header-less
      decide call whose API-layer audit entry and `X-Correlation-Id` match the returned
      `decision_trace`; a follow-up request chained to the decision is accepted; a handoff
      write with a body `trace` makes `GET /trace/{P}/chain` answer 200.
      **Spec scenarios**: causal-trace / "Header-less request starts a root", "Old client
      writes a handoff", "Assertion contradicting the key-bound human rejected", "Chain over
      the limit rejected", "Header-less decision is recorded consistently", "Continuing from a
      decision is accepted", "Supplied phase action is queryable"
      **Contracts**: openapi/v1.yaml
      **Design decisions**: D4, D5, D6, D8, D13, D17
      **Dependencies**: 3.10, 4.4, 4.2
- [ ] 5.2 Wire the ASGI middleware plus `establish_trace` into `coordination_api.py` (M)
      Includes the audit entries for approval submit / decide, the `/status/report` event, and
      trace fields in the `/audit`, `/approvals/*`, `/handoffs/read` response bodies. The
      decide audit entry is logged after `decide_request()` returns, so it reads the
      re-parented context; the middleware takes the response headers from the effective
      envelope (D17).
      **Dependencies**: 5.1
- [ ] 5.3 Write `test_trace_chain_api.py` for the chain endpoints (S)
      `GET /audit/{entry_id}/chain`, `GET /trace/{action_id}/chain`, `GET /audit?correlation_id=`,
      404 for an unknown action.
      **Spec scenarios**: causal-trace / "Audit query filters by correlation", "Complete chain
      to a human request", "Unknown action", "Echo resolvable by causation ID"
      **Contracts**: openapi/v1.yaml
      **Design decisions**: D9
      **Dependencies**: 3.8
- [ ] 5.4 Add the chain endpoints with their canonical OpenAPI contracts (M)
      New `openspec/contracts/agent-coordinator/openapi/trace.yaml`; `audit.yaml`,
      `approvals.yaml`, `handoffs.yaml` updated in the same commit so
      `test_openapi_contract_verification.py` stays green without a baseline entry.
      **Dependencies**: 5.3, 5.2
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 5.5 Write `test_trace_mcp.py` (S)
      Process-level parent from `TRACE_*`, one child per tool call, `get_causal_chain` tool,
      MCP status event trace.
      **Spec scenarios**: causal-trace / "Records of one operation share an action",
      "Python-built event carries the ambient trace"
      **Design decisions**: D4, D9
      **Dependencies**: 3.10
- [ ] 5.6 Wrap MCP tools in a per-call trace in `coordination_mcp.py` (M)
      Adds the `get_causal_chain` tool.
      **Dependencies**: 5.5
- [ ] 5.7 Write `test_trace_completeness.py`, the completeness guard (M)
      Behavioral inventory over every write path plus the static scan of `src/` for
      uninventoried inserts or `pg_notify` calls.
      **Spec scenarios**: causal-trace / "Every enumerated path is attributed", "Uncovered
      write path fails the guard"
      **Design decisions**: D14
      **Dependencies**: 5.2, 5.6, 4.9
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 6 — Database (wp-db)

- [ ] 6.1 Write `test_causal_trace_migration.py` for the columns (S)
      Static assertions on the migration text plus, under the `integration` marker, apply
      twice to a seeded database; old rows keep null trace columns; UPDATE / DELETE on
      `audit_log` still rejected.
      **Spec scenarios**: causal-trace / "Migration applies to an existing database",
      "Migration is re-runnable", "Audit log stays append-only"
      **Contracts**: db/schema.sql
      **Design decisions**: D3, D12
      **Dependencies**: 1.2
- [ ] 6.2 Create `047_causal_trace.sql` with the columns, checks, indexes (M)
      **Dependencies**: 6.1
- [ ] 6.3 Write the function tests in `test_causal_trace_migration.py` (M)
      `get_causal_chain` over seeded chains (complete, broken, cyclic, depth-limited); exactly
      one `write_handoff`, `read_handoff`, `coordinator_notify`; notify emits `trace` from
      `app.trace`, prefers `context.trace`, emits none when unset.
      **Spec scenarios**: causal-trace / "Single overload after migration", "Notify function
      not overloaded", "Trigger-built event carries the causing action", "Cyclic data
      terminates"
      **Contracts**: db/schema.sql, events/coordinator-event.schema.json
      **Design decisions**: D7, D9, D12
      **Dependencies**: 6.2
- [ ] 6.4 Add the functions plus the paired down migration to `047_causal_trace.sql` (M)
      `get_causal_chain`, the `write_handoff` / `read_handoff` replacement (drop the 034
      signatures first), the `coordinator_notify` body; update `database/migrations/README.md`
      and `test_rpc_migration_alignment` inputs if that test enumerates RPC parameters.
      **Dependencies**: 6.3
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 7 — Phase record (wp-phase-record)

- [ ] 7.1 Write `skills/tests/trace-context/test_phase_record_trace.py` (M)
      Root for a first phase, chaining for the next, `**Trace**` line render / parse round
      trip, trace in the handoff payload plus local fallback, resolution failure reported as a
      warning, sanitizer leaves the line intact, existing `phase-record-compaction` tests
      unmodified.
      **Spec scenarios**: causal-trace / "First phase of a change is a root", "Next phase
      chains to the previous one", "Trace written with the coordinator unavailable", "Trace
      round-trips through markdown", "Sanitizer leaves the trace line intact"
      **Contracts**: schemas/trace-context.schema.json
      **Design decisions**: D11
      **Dependencies**: 2.8, 1.4
- [ ] 7.2 Add `trace` to `PhaseRecord` with the step-0 resolver (M)
      **Dependencies**: 7.1
- [ ] 7.3 Write `skills/tests/trace-context/test_bridge_trace.py` (S)
      `try_handoff_write` forwards the body `trace` plus headers; `try_causal_chain` request
      shape; both degrade to the existing skipped result with no coordinator.
      **Spec scenarios**: causal-trace / "Handoff stores a supplied trace"
      **Contracts**: openapi/v1.yaml
      **Design decisions**: D5, D9, D11
      **Dependencies**: 2.4
- [ ] 7.4 Extend `coordination_bridge.py` with trace forwarding plus `try_causal_chain` (S)
      **Dependencies**: 7.3
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 8 — Integration (wp-integration)

- [ ] 8.1 Write `tests/integration/test_causal_chain_integration.py` (M)
      Against PostgreSQL: a request chain of three operations plus a triggered event; the
      chain query returns them root-last; a 32-hop chain in a 100,000-row `audit_log` answers
      within the 250 ms assertion; an echo is identified from the delivered event. Two phase
      records uploaded as handoffs are walked upload → P2 → P1 by `get_causal_chain`; a
      header-less decision's `approval_queue` event, audit row and `decision_trace` agree.
      **Spec scenarios**: causal-trace / "Complete chain to a human request", "Trigger-built
      event carries the causing action", "Echo resolvable by causation ID", "Chain walks
      through uploaded phase records", "Header-less decision is recorded consistently"
      **Design decisions**: D3, D7, D9, D13, D17
      **Dependencies**: 5.4, 6.4
- [ ] 8.2 Write the guide link test in `skills/tests/trace-context/test_guide.py` (S)
      **Spec scenarios**: causal-trace / "Guide reachable", "Multiplayer guide stays valid"
      **Dependencies**: none
- [ ] 8.3 Write `docs/guides/causal-trace.md`, linked from `docs/guides/documentation.md` (S)
      Envelope, carriers, resolution order, loop guard, chain query, team-mode checklist, the
      interfaces `ri-04` / `ri-18` consume.
      **Dependencies**: 8.2
- [ ] 8.4 Update the multiplayer guide, the state-artifacts registry, the skills catalogue (S)
      Move `causal-trace-ids` mechanisms to `**Existing:**` for P1 / P9 while keeping the
      change-id resolvable for the guide guard; note the `**Trace**` line under Phase record;
      add `trace-context` to `docs/skills-catalogue.md` plus `skills/install-manifest.json`.
      **Dependencies**: 8.3
- [ ] 8.5 Run the full gates (S)
      Skills suite, coordinator unit suite with `mypy --strict` plus `ruff`, the integration
      marker, `openspec validate --strict --all`, `bash skills/install.sh --check`.
      **Dependencies**: 8.1, 8.4, 5.7, 7.4
- [ ] Checkpoint: run tests, review diff, verify scope
