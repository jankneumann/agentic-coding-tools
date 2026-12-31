# Change: causal-trace-ids — on-behalf-of chains and causal trace IDs on coordinator records

> Parent roadmap: `multiplayer-collaboration` · item `ri-03`
> Change ID: `causal-trace-ids`
> Effort: L · Priority: 2
> Depends on: `ri-02` (`ownership-map`, completed)
> Unblocks: `ri-04` (`attribution-trailers`), and through it `ri-18` (`intervention-capture`)
> and `ri-19` (`trust-posture-calibration`)
> Planning tier: local-parallel (coordinator unavailable at plan time; the change crosses the
> coordinator, its database and the skills tree)

## Why

Principle P1 says every action carries an on-behalf-of chain ending in a human principal, and
P9 says every action is traceable to its trigger under causal IDs. Neither holds today:

- `audit_log` records `agent_id` and an optional `delegated_from` agent, and nothing that names
  a human. `approval_queue.decided_by` is a free string. `handoff_documents` and
  `PhaseRecord.write_both()` record `agent_name` only.
- No record carries an identifier linking it to what caused it. `GET /audit` filters by agent,
  operation, time and `change_id`; there is no way to ask "what request led to this entry?".
- `CoordinatorEvent` carries the acting `agent_id` but no cause, so an agent subscribed to the
  bus cannot tell an event produced by its own write from one produced by someone else, and
  nothing bounds an event → reaction → event loop.

`ri-02` delivered the human principal registry (`humans:` in `agents.yaml`) and the ownership
resolver, so "which human" is now answerable. This change makes every coordinator record and
every phase record answer it, and gives the records the IDs that `ri-04` will copy into commit
trailers and that `ri-18` will use to link a human correction to the trace that produced the
corrected output.

## Acceptance outcome mapping

| # | Acceptance outcome (ri-03) | Spec requirement (`specs/causal-trace/spec.md`) |
|---|---|---|
| 1 | Given any audit entry, a query returns its full causal chain back to the originating event or human request | Causal Chain Query; Audit Entries Carry Trace |
| 2 | Every audit entry, event, approval, handoff and phase record written after the change carries a non-empty `on_behalf_of` chain ending in a human principal | On-Behalf-Of Chain Resolution; Audit Entries Carry Trace; Approvals Carry Trace; Handoffs Carry Trace; Events Carry Trace; Phase Records Carry Trace; Trace Completeness Guard |
| 3 | Events caused by an agent's own action are identifiable as echoes by causation ID, and a loop guard rejects causal chains exceeding the configured hop count | Echo Identification; Causal Loop Guard |
| 4 | In solo mode the chain resolves to the sole repository principal and no new prompts appear | Solo Mode Attribution; Trace-Less Client Compatibility |

## What Changes

**One trace envelope, defined once.** A versioned JSON Schema, `trace-context.schema.json`,
defines the envelope every record embeds:

```json
{
  "schema_version": 1,
  "correlation_id": "<uuid>",
  "action_id": "<uuid>",
  "causation_id": "<uuid> | null",
  "hop": 0,
  "on_behalf_of": [{"id": "claude-local", "kind": "agent"}, {"id": "jan", "kind": "human"}],
  "attribution_source": "asserted | key_bound | process_default | solo | sentinel",
  "origin": {"kind": "human_request | external_event | schedule | unknown", "ref": "..."}
}
```

`correlation_id` is constant for everything descending from one originating request.
`action_id` identifies one operation invocation; `causation_id` is the `action_id` of the
action that triggered it (null at the root); `hop` is the distance from the root. All IDs are
UUIDs minted by whoever starts the action, so they exist with the coordinator unreachable.

**Coordinator (`agent-coordinator/`).**

- New `src/trace_context.py`: the `TraceContext` value object, a `contextvars`-based ambient
  context, on-behalf-of resolution against the `humans:` registry, and the loop guard.
- HTTP middleware and the MCP tool wrapper establish the ambient context for each operation
  from `X-Correlation-Id`, `X-Causation-Id`, `X-Causal-Hop` and `X-On-Behalf-Of` (or start a
  new root when absent). The response echoes `X-Correlation-Id` and `X-Action-Id`.
- `audit.py`: `log_operation()` reads the ambient context, so the 36 existing call sites are
  untouched. `audit_log` gains indexed `action_id`, `correlation_id`, `causation_id`, `hop`,
  `on_behalf_of` and `attribution_source` columns. `query()` gains a `correlation_id` filter and
  a new `causal_chain()` walks the spine.
- `approval.py`: submission stores `trace`; a decision stores `decision_trace`, whose
  chain ends in the deciding human. The deciding operation is re-parented onto the submission
  as a whole, so its audit entry and event carry the same correlation, cause and hop as
  `decision_trace`. `decided_by` stays for compatibility.
- `handoffs.py`: `write()` stores `trace`; `read()` returns it. A supplied phase-record
  envelope is also recorded as its own action in the audit spine, so the chain query reaches
  it.
- `event_bus.py`: `CoordinatorEvent` gains a `trace` field (`correlation_id`, `causation_id`,
  `hop`, `on_behalf_of`, `event_id`). Trigger-built payloads take it from a transaction-local
  setting that `coordinator_notify()` reads; Python-built payloads take it from the ambient
  context. Truncation never drops `trace`. `is_echo(event, agent_id)` identifies an agent's
  own echoes.
- New endpoints `GET /audit/{entry_id}/chain` and `GET /trace/{action_id}/chain`, the MCP tool
  `get_causal_chain`, and a `correlation_id` filter on `GET /audit`.
- Migration `047_causal_trace.sql` (columns, indexes, `get_causal_chain()`, the
  `write_handoff`/`read_handoff` replacement, the `coordinator_notify()` body), with a paired
  down migration.

**Skills (`skills/`).**

- New infrastructure skill `skills/trace-context/`: a dependency-light library that mints and
  propagates the same envelope with no coordinator (environment variables `TRACE_*`, HTTP
  header codec, on-behalf-of resolution through `ownership-runtime`, a local loop guard, and a
  `chain` CLI that rebuilds a change's chain from `session-log.md` and local handoff files).
  This is the surface `ri-04` builds on.
- `session-log`: `PhaseRecord` gains `trace`; `write_both()` resolves it when unset, renders a
  `**Trace**` line into `session-log.md`, and includes it in the coordinator payload and the
  local fallback file. Consecutive phases of a change chain to each other.
- `coordination-bridge`: `try_handoff_write` forwards the trace; new `try_causal_chain`.

**Contracts and docs.** `trace-context.schema.json` promoted to `openspec/schemas/`; the
`phase-record` and `handoff-local-fallback` schemas extended; the coordinator OpenAPI contracts
for audit, approvals and handoffs extended and a `trace.yaml` contract added; a
`docs/guides/causal-trace.md` guide; the P1/P9 rows of the multiplayer guide updated.

### Interfaces later roadmap items build on

| Consumer | Interface delivered here | Stability promise |
|---|---|---|
| `ri-04` attribution-trailers | `skills/trace-context/scripts/trace_context.py`: `current_trace(change_id)`, `TraceContext.child()`, `format_on_behalf_of(chain)` / `parse_on_behalf_of(text)`; envelope schema v1; IDs minted locally with the coordinator unavailable | The string codec for a chain and the field names `correlation_id` / `on_behalf_of` do not change within `schema_version: 1` |
| `ri-18` intervention-capture | `GET /trace/{action_id}/chain`, `GET /audit?correlation_id=`, `try_causal_chain()`, the `chain` CLI for git-only lookups; `causation_id` may name an action the coordinator has never seen (reported, not rejected) | Chain result shape (`complete`, `broken_at`, `reason`, `nodes[]`) is versioned with the OpenAPI contract |
| `ri-19` trust-posture-calibration (via `ri-18`) | `approval_queue.decision_trace.on_behalf_of` names the deciding human per gate decision; an action taken under an approval names the decision's `action_id` as its `causation_id` | Same as above |
| `ri-08` team-work-queue (planned in parallel) | Any new record kind embeds the envelope by `$ref` to `trace-context.schema.json`; work-queue events already carry `trace` through `coordinator_notify()` without a `work_queue` schema change | This change does not edit `work_queue.py`, the `work_queue` table or its trigger function |

### Non-goals

- Commit trailers and PR-body metadata (`ri-04`).
- Correction records and their classification (`ri-18`); trust calibration (`ri-19`).
- Routing an approval to its owner or rejecting a decision by a non-owner
  (`owner-routed-escalation`). This change records who decided; it does not decide who may.
- Trace columns on `work_queue`, locks, memory or feature-registry tables. Their operations
  are traced through the audit entry each already writes.
- Recording "context versions" and a first-class "authorizing gate" field from P9. A gate is
  expressible as causation (the approval decision's `action_id`); context versions are left
  to a later item.
- Backfilling trace fields on rows written before the migration.
- Automatic suppression of echo events by the bus. The bus makes echoes identifiable;
  consumers choose what to do with them.
- OpenTelemetry span export of the causal IDs.

## Open Questions for Jan (assumed defaults)

These are the discovery questions `/plan-feature` step 3 would have asked. Jan was not present,
so each lists the default this plan assumes and why. None of the answers below came from Jan.

1. **What is one node in a causal chain: each record, or each operation?**
   *Assumed default: each operation invocation.* One HTTP request or MCP tool call is one
   action; every record it writes (possibly several audit entries, an approval row, an event)
   shares its `action_id`. Why: the alternative needs the caller to learn the ID of each row
   it caused before continuing, which the fire-and-forget audit insert cannot provide, and it
   multiplies chain length without adding information.

2. **In team mode, what happens to a request whose human principal cannot be resolved?**
   *Assumed default: fail closed, at the earliest point.* With two or more humans declared,
   the coordinator refuses to start without an operator principal, and an authenticated
   mutating request with no resolvable human is rejected with `422 principal_required`. An
   audit row is never dropped for this reason. Why: it matches `ownership-map`'s fail-closed
   rule for authority, and silently attributing a teammate's action to a default person is
   the failure P1 exists to prevent. Solo mode is unaffected.

3. **Which capability owns these requirements?**
   *Assumed default: a new capability, `causal-trace`.* The scaffold's
   `specs/multiplayer-collaboration/` placeholder is removed. Why: the requirements span the
   coordinator, the event bus and the skills-side phase record, and `ownership-map` set the
   precedent of one capability per multiplayer mechanism; folding them into the 3,000-line
   `agent-coordinator` spec would hide the cross-cutting contract `ri-04` and `ri-18` cite.

4. **What hop limit should the loop guard use, and what should a trip do?**
   *Assumed default: 32 hops (`TRACE_MAX_HOPS`), reject with `409 causal_loop_guard`, and
   audit the rejection.* Why: a full autopilot run with review iterations stays well under
   32 phase-to-phase hops, while an event echo loop reaches it in seconds. Rejecting (rather
   than warning) is what the acceptance outcome asks for.

5. **May a client assert its own on-behalf-of chain and causal IDs?**
   *Assumed default: yes, validated.* An asserted human must be a registered principal and
   must not contradict the human bound to the API key (`403` on mismatch, the same rule
   `resolve_identity` applies to `agent_id`). A `causation_id` the coordinator knows has its
   `hop` and `correlation_id` taken from the stored action, not from the client. Why: skills
   mint IDs offline and must be able to continue a chain, but a client must not be able to
   shorten a chain to evade the loop guard or attribute its action to another teammate.

6. **Should rows written before this change be backfilled?**
   *Assumed default: no.* Old rows keep null trace fields; a chain that reaches one reports
   `complete: false` with `reason: "untraced_ancestor"`. Why: there is no truthful value to
   backfill, and the acceptance outcome is scoped to records "written after the change".

## Approaches Considered

### Approach 1: Audit log as the causal spine, with an ambient trace context (Recommended)

Every coordinator operation is one action. An ambient, per-operation `TraceContext` is set at
the request boundary; `log_operation()` and the record services read it. `audit_log` carries
the IDs in indexed columns and is the only table the chain query walks; approvals, handoffs
and events embed the envelope of the action that wrote them. A skills-side library mints the
same envelope with no coordinator.

- **Pros**
  - No new store: the chain is a recursive query over a table every operation already writes.
  - 36 `log_operation()` call sites and all service signatures stay unchanged.
  - Events on every channel get a trace through one function body (`coordinator_notify`),
    with no change to the `work_queue` table that `ri-08` is planning against.
  - IDs are client-minted, so `ri-04` works with the coordinator down by construction.
- **Cons**
  - The chain is only as durable as the audit trail: fire-and-forget inserts and 90-day
    retention can leave gaps, which the query must report honestly (`complete: false`).
  - Ambient context is implicit; a write path that escapes the request boundary (a background
    task started before the context is set) would be silently unattributed without the
    completeness guard test.
  - The transaction-local setting for trigger-built events needs the PostgreSQL backend; the
    Supabase backend relies on bus-side normalization.
- **Effort**: L

### Approach 2: Dedicated causal graph table

A new append-only `causal_nodes` table holds one row per record (audit entry, approval,
decision, handoff, event), each with its own node ID and parent. Records reference their node.
The chain query walks that table.

- **Pros**
  - Per-record granularity; events become durable, queryable nodes.
  - Independent of audit retention; new record kinds need no column changes.
- **Cons**
  - A second write on every traced write, including one per NOTIFY inside triggers; the audit
    hot path doubles its inserts.
  - A new store to keep consistent with the records it indexes, with its own retention and
    its own failure mode (record written, node missing).
  - Callers must obtain a per-record node ID before causing the next record, which the
    asynchronous audit insert does not return.
- **Effort**: L, larger than Approach 1

### Approach 3: Reuse OpenTelemetry trace and span IDs

Propagate W3C `traceparent` through the coordinator (it already initializes OpenTelemetry in
`telemetry.py`), store `trace_id` / `span_id` / `parent_span_id` on records, and carry the
principal chain as baggage.

- **Pros**
  - A standard wire format and existing tooling (Langfuse, OTLP backends) for visualization.
  - Middleware for header propagation largely exists.
- **Cons**
  - Spans are scoped to a process lifetime and are sampled and exported best-effort; a causal
    chain here spans days, many sessions and git commits.
  - Tracing is optional in this coordinator and absent in the skills tree, so the git-native
    path `ri-04` needs would still require a separate ID scheme.
  - Baggage is not a validated, human-terminated principal chain; P1 would be met by
    convention only.
- **Effort**: M for the coordinator, with the skills-side gap left open

### Selected Approach

**Approach 1 — audit log as the causal spine, with an ambient trace context.**

*Approved by Jan on 2026-12-10 at Gate 2; open-question defaults he did not change are kept as written.* Jan was not present for
Gate 1, so this selection has not been approved by him. The specs, design, tasks, contracts
and work packages in this change are all derived from Approach 1 and from the assumed defaults
above; changing the approach or a default at Gate 1 means regenerating them.

Rationale: it is the only approach that adds no second store and leaves existing call sites
alone, and its main weakness (chain gaps when the audit trail has gaps) is one the query can
report rather than hide. Approach 2 was not chosen because of the doubled write path and the
per-record ID handshake; Approach 3 because it cannot serve the git-native consumer.

## Non-Functional Requirements

| Attribute | Metric | Target | Verifying phase |
|---|---|---|---|
| Compatibility (solo mode) | Existing `agent-coordinator/tests` and `skills/tests` suites | Pass with no pre-existing assertion modified or removed; a request with no trace headers succeeds exactly as before | implement (checkpoints), validate |
| Performance (audit hot path) | Added time per `log_operation()` call for trace capture, measured over 10,000 calls with a stub database | Median added cost < 50 µs; the test asserts < 250 µs so CI variance cannot flake it | implement (budget test) |
| Performance (chain query) | `get_causal_chain()` for a 32-hop chain in an `audit_log` seeded with 100,000 rows | < 50 ms design budget; the integration test asserts < 250 ms | implement (integration test) |
| Observability (completeness) | Share of coordinator write paths for audit entries, approvals, handoffs and events that produce a non-empty, human-terminated `on_behalf_of` | 100%, enforced by a guard test that enumerates the write paths | implement, CI |
| Resilience | Audit rows lost because trace resolution raised | 0: resolution failure degrades to a sentinel-attributed row and a logged error, never a dropped row | implement (fault-injection test) |
| Operability (coordinator independence) | `skills/trace-context` tests run with `COORDINATION_API_URL` unset and sockets blocked | 100% pass | implement, CI `test-skills` |

## Impact

- **Specs**: new capability `causal-trace`. No existing requirement is modified; the
  `agent-coordinator` Audit Trail and Event Bus Service requirements remain true.
- **Code**: `agent-coordinator/src/{trace_context.py (new), audit.py, approval.py, handoffs.py,
  event_bus.py, db_postgres.py, config.py, coordination_api.py, coordination_mcp.py,
  watchdog.py}`; `agent-coordinator/database/migrations/047_causal_trace.sql`;
  `skills/trace-context/` (new); `skills/session-log/scripts/phase_record.py`;
  `skills/coordination-bridge/scripts/coordination_bridge.py`.
- **Contracts**: `openspec/schemas/trace-context.schema.json` (new);
  `openspec/contracts/phase-record/schemas/*.json`;
  `openspec/contracts/agent-coordinator/openapi/{audit,approvals,handoffs}.yaml` and a new
  `trace.yaml`.
- **Docs**: `docs/guides/causal-trace.md` (new), `docs/guides/multiplayer-collaboration.md`,
  `docs/guides/state-artifacts.md`, `docs/skills-catalogue.md`.
- **Parallel work**: `team-work-queue` (`ri-08`) is being planned at the same time. Shared
  risk surfaces are `coordination_api.py`, the next migration number and
  `coordinator_notify()`; see design.md, Risks.

## Rollback

The migration is additive (nullable columns, new functions) and ships a paired down migration.
Reverting the code leaves the columns unused and harmless. `TRACE_ENFORCEMENT=off` disables
the loop guard and the team-mode rejection without a deploy, leaving recording in place.
Session-log `**Trace**` lines already written are inert markdown.
