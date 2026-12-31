# Design — causal-trace-ids

> Change ID: `causal-trace-ids` · Roadmap item `multiplayer-collaboration/ri-03`
> Selected approach: Approach 1 of proposal.md (audit log as the causal spine, ambient trace
> context). The selection is provisional until Jan confirms it at Gate 1.

## Context

What exists today, verified in the checkout at `785cfef`:

- `agent-coordinator/src/audit.py` — `AuditService.log_operation()` builds a row of
  `agent_id, agent_type, operation, parameters, result, duration_ms, success, error_message,
  delegated_from` and inserts it fire-and-forget. There are 36 call sites across 18 modules.
  `query()` filters by agent, operation, time, `delegated_from` and `change_id`.
- `agent-coordinator/src/approval.py` — `approval_queue` rows with a free-string `decided_by`.
- `agent-coordinator/src/handoffs.py` — `write()` calls the `write_handoff` RPC (nine
  parameters since migration 034) and then logs an audit entry.
- `agent-coordinator/src/event_bus.py` — `CoordinatorEvent` is built in SQL by
  `coordinator_notify()` (migration 025, seven parameters) from table triggers, and in Python
  by `POST /status/report`, the MCP status tool and the watchdog, which call `pg_notify`
  directly. `to_json()` truncates `context` above 7 KB.
- `agent-coordinator/src/agents_config.py` — `load_human_principals()` and `HumanEntry`
  (from `ownership-map`).
- `agent-coordinator/src/coordination_api.py` — `verify_api_key` yields
  `{api_key, agent_id, agent_type}`; `resolve_identity` rejects a spoofed `agent_id` with 403.
- `skills/session-log/scripts/phase_record.py` — `PhaseRecord.write_both()`: markdown append,
  sanitize, coordinator handoff or local fallback, decision index.
- `skills/ownership-runtime/` — `load_ownership()`, `ctx.mode`, `derive_solo_principal()`.
- No module uses `contextvars`; no record carries a correlation or causation identifier.

Constraints that shaped the decisions:

- Solo mode adds no prompt, gate or checkpoint (multiplayer guide, Modes).
- `ri-04` must write trailers "using locally generated IDs" with the coordinator unavailable.
- `migrations.py` documents an outage caused by a second `coordinator_notify` overload;
  migration 034 documents the same hazard for `write_handoff`.
- `team-work-queue` (`ri-08`) is planned in parallel and will change `work_queue`.
- Tests must not pin `openspec/changes/causal-trace-ids/` (use `change_dir()`).

## Decisions

### D1 — One envelope, two shapes, one schema file

`openspec/schemas/trace-context.schema.json` (Draft 2020-12) defines `$defs/ActionTrace` (the
root schema) and `$defs/EventTrace`.

```
ActionTrace = {
  schema_version: 1,
  correlation_id: uuid,            # constant across one causal tree
  action_id: uuid,                 # this operation invocation
  causation_id: uuid | null,       # the action that triggered this one; null at the root
  hop: int >= 0,                   # 0 at the root, cause.hop + 1 otherwise
  on_behalf_of: [Principal, ...],  # acting agent first, human last; minItems 1
  attribution_source: "asserted" | "key_bound" | "process_default" | "solo" | "sentinel",
  origin: { kind: "human_request" | "external_event" | "schedule" | "unknown", ref?: string }
}
Principal  = { id: string, kind: "agent" | "human" }
EventTrace = { event_id: uuid, correlation_id, causation_id: uuid, hop, on_behalf_of }
```

`origin` is meaningful on a root and is copied unchanged to descendants so any node can say
what started its tree. JSON Schema cannot express "last item has kind human"; the schema
enforces shape and `minItems`, and a `validate_chain()` function in both libraries enforces the
positional rule. Both implementations are tested against the same fixture set (D14).

IDs are UUIDv4 strings. They are opaque: no component is derived from time, host or principal.

*Rejected:* a chain of bare id strings. The registry shares one namespace for agents and
humans, so strings would be unambiguous today, but a consumer without the registry (a
teammate reading a PR in `ri-04`) could not tell which entry is the human except by position.
The text codec (D10) is positional; the stored form is self-describing.

### D2 — A node is an operation invocation, not a record

One HTTP request, one MCP tool call or one internal job run is one action with one
`action_id`. Every record written during it shares that ID: several audit entries, an approval
row, a handoff row and any events. A record is a facet of an action.

Why: `log_operation()` returns before its insert runs, so a per-record node ID could not be
handed to the next step. Per-operation IDs are minted before the operation starts and need no
round trip.

Consequence: `audit_log.action_id` is not unique. The chain query groups entries by action
(D9).

### D3 — `audit_log` is the causal spine

`audit_log` gains real, indexed columns: `action_id UUID`, `correlation_id UUID`,
`causation_id UUID`, `hop INTEGER`, `on_behalf_of JSONB`, `attribution_source TEXT`,
`trace_origin JSONB`. The chain query walks only this table. `approval_queue` gains
`trace JSONB` and `decision_trace JSONB`; `handoff_documents` gains `trace JSONB`. Those
columns hold the full `ActionTrace` of the writing action and exist so a record read on its
own is self-describing; they are not walked.

Every traced record write also produces an audit entry under the same action (handoff writes
already do; approval submit and decide gain one in the API layer where they do not exist), so
each action that touches a record is present in the spine. The rule is about the action named
in the record's own envelope: a handoff stored with a supplied envelope P (D5) belongs to
action P, not to the request that uploaded it, so `HandoffService.write()` also writes one
audit entry under P itself (D17). Without it every uploaded phase action would be absent from
the spine and the gap would be systematic, not the exceptional one described next.

The honest limits of this choice are surfaced, not hidden: audit inserts are asynchronous and
may fail, and rows expire after `AUDIT_RETENTION_DAYS`. A chain that reaches a missing cause
is reported `complete: false` (D9).

*Rejected:* a `causal_nodes` table (proposal Approach 2).

### D4 — Ambient context through `contextvars`

`agent-coordinator/src/trace_context.py` holds

```python
_current: ContextVar[TraceContext | None]

def current_trace() -> TraceContext | None
def use_trace(ctx: TraceContext) -> ContextManager[TraceContext]   # sets and resets the token
def ensure_trace(*, origin_kind: str = "unknown") -> TraceContext   # current or a new root
```

- HTTP: a pure-ASGI middleware (not `BaseHTTPMiddleware`, which runs the endpoint in a
  different task context) parses the headers, authenticates nothing itself, and stores the raw
  carrier. `verify_api_key` / `optional_api_key` then call `establish_trace(principal,
  carrier)`, which resolves the chain (D6), applies the guard (D8) and sets the context. The
  middleware adds `X-Correlation-Id` and `X-Action-Id` to the response.
- MCP: the server process reads `TRACE_*` from its environment once as the parent context;
  the tool wrapper derives one child per tool call.
- Internal jobs (watchdog tick, approval expiry, merge watcher): each run calls
  `use_trace(new_root(origin_kind="schedule"))` attributed to the operator principal.
- `asyncio.create_task` copies the context, so the fire-and-forget audit insert keeps it.
  `log_operation()` still captures the envelope synchronously into the row dict before
  scheduling the insert, so the insert does not depend on that copy.

`log_operation()` gains one optional keyword, `trace: TraceContext | None = None`. No existing
call site changes.

An operation has one context, and that context has one set of causal fields. When a service
learns the operation's real cause only after the boundary established the context (a handoff
write that carries a body `trace`, an approval decision), it replaces the ambient context
with `reparent_current(cause)` before its first write; it never keeps a second, corrected
copy for one record (D17).

*Rejected:* threading a `trace` argument through every service method. It would touch 36 call
sites and every service signature, and a forgotten argument would silently produce an
unattributed row, which is the same failure the ambient approach has but in 36 places.

### D5 — Wire carriers

| Carrier | Fields | Used by |
|---|---|---|
| HTTP request headers | `X-Correlation-Id`, `X-Causation-Id`, `X-Causal-Hop`, `X-On-Behalf-Of` | coordination bridge, any HTTP client |
| HTTP response headers | `X-Correlation-Id`, `X-Action-Id` | callers that want to chain to this operation |
| Environment | `TRACE_CORRELATION_ID`, `TRACE_CAUSATION_ID`, `TRACE_HOP`, `TRACE_ON_BEHALF_OF` | sub-agent dispatch, MCP server start, skill subprocesses |
| Request body | `trace` (an `ActionTrace`) on `POST /handoffs/write` only | `PhaseRecord.write_both()`, which mints its own action |
| Session log | a `**Trace**` line per phase entry (D11) | git-native readers, `ri-04` |

`X-Causation-Id` is the cause's `action_id`; `X-Causal-Hop` is the cause's `hop`. In the
environment, `TRACE_CAUSATION_ID` and `TRACE_HOP` likewise describe the parent; a child calls
`from_env().child()`. `X-On-Behalf-Of` and `TRACE_ON_BEHALF_OF` use the text codec of D10.

A body `trace` on a handoff write wins over headers for the stored handoff row; the request's
own action is then a child of the supplied action, so the audit entry for the write names the
phase record's `action_id` as its cause. "Is then a child" is done to the ambient context
itself with `reparent_current()` (D17), whatever the headers said, and the supplied action
gets its own audit entry (`trace.action_recorded`, D17) so that the cause the write names is
present in the spine and `GET /trace/{P}/chain` resolves.

### D6 — Resolving the human: precedence, validation, and the two modes

Mode is derived exactly as `ownership-runtime` derives it: team when the registry declares two
or more humans, solo otherwise. The coordinator reads the registry through
`agents_config.load_human_principals()`; it does not read `openspec/owners.yaml`.

Resolution order for the human at the end of the chain:

1. **Asserted** — `X-On-Behalf-Of` (or a body `trace`). The last id must be a registered human.
   If the API key identity binds a human, the asserted human must equal it, else 403.
2. **Key-bound** — an optional `principal` entry in the API key identity
   (`COORDINATION_API_KEY_IDENTITIES`, and the OpenBao identity snapshot when it carries one).
3. **Process default** — the operator principal, `COORDINATOR_OPERATOR_PRINCIPAL`
   (`config.agent.principal`). Used for internal jobs and for the local MCP transport.
4. **Solo** — the single declared human.
5. **Sentinel** — `repository-default`, only in solo mode with no declared human.

Team mode stops after step 3 for internal actions and after step 2 for authenticated mutating
requests: an unresolved human is `422 principal_required` (assumed default 2 in proposal.md).
Read-only requests are never rejected for attribution; they run under the operator principal
with `attribution_source: process_default`, because rejecting a read protects nobody.
Startup in team mode fails when the operator principal is unset or unregistered.

In solo mode an assertion is accepted when it names the sole principal, and also when the
registry declares no human and the asserted id has the `git:` form the ownership resolver
derives; this keeps the skills side and the coordinator in agreement when no human is declared.
Any other assertion in solo mode is ignored in favor of the sole principal and logged at debug
level, since there is only one person it could be.

Agents ahead of the human: the first entry is always the authenticated `agent_id` (or the
request's `agent_id` on the unauthenticated path, as `resolve_identity` already allows). Asserted
intermediate agents are kept as given; they are informational and are not validated against the
registry, because sub-agent names are not registered.

`delegated_from` on `audit_log` is unchanged. When a caller passes it and asserts no chain, the
delegating agent is inserted as the second entry.

`TRACE_ENFORCEMENT` has three values: `enforce` (default), `off` (never reject for
`principal_required` or the loop guard; log a warning instead), and `record_only` as an alias of
`off` kept for readability in deploy configs. Recording is never disabled.

### D7 — Events take their trace from a transaction-local setting

Trigger-built payloads cannot see Python state. Two options were considered: add trace columns
to every table whose trigger emits an event (`work_queue`, `agent_discovery`, `approval_queue`,
`audit_log`), or pass the trace through the database session. The second is chosen.

- `DirectPostgresClient.rpc/insert/update/delete` wrap their statement in a transaction when an
  ambient trace exists and first run `SELECT set_config('app.trace', $1, true)` with the
  compact `EventTrace` fields. The setting is transaction-local, so pooled connections cannot
  leak it. With no ambient trace the code path is byte-for-byte what it is today.
- `coordinator_notify()` keeps its seven-parameter signature and is replaced with
  `CREATE OR REPLACE`. Its body reads `current_setting('app.trace', true)`, adds a fresh
  `event_id`, and emits it as a top-level `trace` key. If the caller passed a `trace` key inside
  `context`, that one wins and is removed from `context`.
- `CoordinatorEvent` gains `trace: dict | None`. `to_json()` truncates `context` only; if the
  payload is still too large after `context` is emptied, `summary` is shortened next. `trace`
  is never dropped.
- Python-built events (`/status/report`, MCP status, watchdog `_emit_event`) are constructed
  through a new `CoordinatorEvent.for_current_action(...)` classmethod that fills `trace` from
  the ambient context.
- `EventBusService._dispatch` normalizes: a payload without `trace` gets a root trace
  attributed to the operator principal with `attribution_source: sentinel`. This covers the
  Supabase backend, which cannot set a transaction-local setting through PostgREST, and any
  writer that bypasses the coordinator.

This is why the change needs no `work_queue` column and does not touch
`notify_work_queue_change()`.

An event is not an action. Its `causation_id` is the causing action's `action_id` and its `hop`
is that action's `hop`. A consumer that reacts calls `TraceContext.from_event(event).child()`,
which yields `causation_id = event.trace.causation_id` and `hop = event.trace.hop + 1`: the
reaction is recorded as caused by the action, with the event as the delivery mechanism. The
reaction's `on_behalf_of` is the reacting agent's own chain (D6), never the event's.

### D8 — Loop guard and echo identification

Guard, coordinator side, inside `establish_trace()`:

```
if causation_id is None:                     hop = 0
elif (cause := lookup(causation_id)):        hop = cause.hop + 1; correlation must match
else:                                        hop = int(X-Causal-Hop or 0) + 1
if hop > config.trace.max_hops:              reject 409 causal_loop_guard
```

`lookup` is one indexed query on `audit_log.action_id` (`LIMIT 1`), cached per process in a
small LRU because a cause is usually looked up many times in a row. A recorded cause is
authoritative, so a client cannot understate its depth. A cause the coordinator has never seen
(minted offline, or expired) falls back to the client's hop. The rejection is audited under
the offending `correlation_id` with operation `trace.loop_guard_rejected`, attributed to the
resolved chain, at `hop = max_hops + 1`, and is itself exempt from the guard.

The same guard runs a second time when an operation is re-parented (D17): the recomputed
`hop` is checked against `max_hops` before the operation's first write, with the same 409,
the same audited rejection and the same `TRACE_ENFORCEMENT` switch.

Guard, skills side: `TraceContext.child()` raises `CausalLoopError` beyond `TRACE_MAX_HOPS`.

Echo: `is_echo(event, agent_id)` in `event_bus.py` is `event.trace.on_behalf_of[0].id ==
agent_id`. The skills-side `is_echo(event_trace, own_action_ids)` additionally checks
`causation_id in own_action_ids`, for clients that remember what they minted. The bus never
filters; `on_event()` is unchanged.

### D9 — Chain query

SQL function `get_causal_chain(p_action_id UUID, p_max_depth INT DEFAULT 64)` is a recursive
CTE over `audit_log` grouped by `action_id`, with a visited-array cycle check and a depth
bound. It returns one row per action: `action_id, causation_id, correlation_id, hop,
on_behalf_of, attribution_source, trace_origin, agent_id, first_seen, operations JSONB` (up to
20 `{entry_id, operation, success, created_at}` per action, plus an `operations_truncated`
flag).

`AuditService.causal_chain(action_id=None, entry_id=None, max_depth=64) -> CausalChain`:

```python
@dataclass
class CausalChain:
    correlation_id: str | None
    nodes: list[CausalNode]       # queried action first, root last
    complete: bool
    broken_at: str | None         # the causation_id that could not be found
    reason: Literal["unknown_cause", "untraced_ancestor", "depth_limit", "cycle"] | None
```

Surfaces: `GET /audit/{entry_id}/chain`, `GET /trace/{action_id}/chain`, MCP
`get_causal_chain`, bridge `try_causal_chain`. For the Supabase backend the same function is
called through `rpc`.

The git-native counterpart is the `chain` command of the skills library (D10), which walks
`**Trace**` lines and local handoff files and returns the same node shape with
`operations: []`.

### D10 — `skills/trace-context/`: the git-native library

An infrastructure skill, not user-invocable, laid out like `ownership-runtime`:

```
skills/trace-context/
  SKILL.md
  scripts/trace_context.py     # library + `python3 trace_context.py chain|new|show`
  install_assets/openspec/schemas/trace-context.schema.json
```

Public surface (this is the contract `ri-04` codes against):

```python
@dataclass(frozen=True)
class TraceContext:
    correlation_id: str; action_id: str; causation_id: str | None; hop: int
    on_behalf_of: tuple[Principal, ...]; attribution_source: str; origin: Origin
    def child(self, *, actor: str | None = None) -> TraceContext      # raises CausalLoopError
    def to_dict(self) -> dict; def to_env(self) -> dict[str, str]; def to_headers(self) -> dict[str, str]
    @classmethod
    def from_dict(cls, d) / from_env(cls, env=None) / from_headers(cls, h) / from_event(cls, event_trace)

def new_root(*, actor: str, origin_kind: str = "human_request", origin_ref: str | None = None,
             repo_root: Path | None = None) -> TraceContext
def current_trace(change_id: str | None = None, *, actor: str | None = None,
                  repo_root: Path | None = None) -> TraceContext
def resolve_on_behalf_of(actor: str, *, repo_root: Path | None = None) -> tuple[Principal, ...]
def format_on_behalf_of(chain) -> str          # "worker-1, claude-local, jan"
def parse_on_behalf_of(text: str) -> tuple[Principal, ...]   # last id is the human
def validate_chain(chain) -> None
def is_echo(event_trace: dict, own_action_ids: Collection[str]) -> bool
def chain_for_change(change_id: str, *, repo_root: Path | None = None) -> dict
```

`current_trace(change_id)` returns, in order: the context in `TRACE_*`; else the envelope of
the latest phase record of that change (read from the handoff fallback files and the
session-log `**Trace**` lines, resolved with `change_dir()`-style lookup so archived changes
work); else a new root. It does not write anything. `ri-04` calls it to obtain the
`Correlation-Id` and `On-Behalf-Of` values for a commit.

Human resolution on the skills side goes through `ownership-runtime` (`load_ownership()`):
solo mode yields the sole principal the resolver derives, including its `git:<email>` and
`repository-default` forms; team mode uses `TRACE_ON_BEHALF_OF`, then the registered human
whose `email` or `github` matches `git config user.email` / the `gh` login recorded in the
registry, else `PrincipalUnresolvedError`. No prompt is ever issued.

Dependencies: the standard library plus `ownership-runtime` (already `pyyaml`, `jsonschema`).
The module imports nothing from `agent-coordinator` and opens no socket.

The coordinator has its own `trace_context.py` rather than importing this one: the coordinator
is deployed as a container without the skills tree, and `ownership-map` D2 set the precedent
of one shape with two validators pinned equal by test.

### D11 — `PhaseRecord.trace`

- New field `trace: TraceContext | None = None`.
- `write_both()` gains a step 0, `_step_resolve_trace(warnings)`: if `self.trace` is None, set
  it to `current_trace(self.change_id, actor=self.agent_type).child()` when a parent exists, or
  the new root itself. On any exception append `step_0_trace: ...` to warnings and continue
  with `trace=None`; in that case the entry is written without a `**Trace**` line. In solo
  mode resolution cannot fail short of an I/O error, because the sentinel exists.
- `render_markdown()` emits, directly under the agent line:

  ```
  **Trace**: correlation=<uuid> action=<uuid> caused-by=<uuid|root> hop=<n> on-behalf-of=<a, b, human>
  ```

  One line, key=value, parseable by a regular expression; `parse_markdown()` restores it. The
  session-log sanitizer already allowlists UUIDs; a test pins that the line survives.
- `to_handoff_payload()` adds `trace`. `_write_local_fallback()` therefore carries it too.
  `phase-record.schema.json` and `handoff-local-fallback.schema.json` gain an optional `trace`
  property; both have `additionalProperties: false`, so the schema change is required, not
  cosmetic. The property inlines the `ActionTrace` definition instead of a cross-file `$ref`,
  because the existing fixture tests validate these schemas with no reference registry; a
  test pins the inlined copy equal to the envelope schema.
- `coordination_bridge.try_handoff_write` forwards `content["trace"]` in the body and sets the
  request headers from it. `try_causal_chain(action_id)` is added.

Chaining rule: within one change, phase N+1 is a child of phase N unless `TRACE_*` says
otherwise. The correlation of a change's workflow therefore starts at its first phase record
(normally Plan) and its origin is `human_request`.

### D12 — Migration `047_causal_trace.sql`

One migration, additive, re-runnable (`ADD COLUMN IF NOT EXISTS`, `CREATE INDEX IF NOT
EXISTS`, `CREATE OR REPLACE FUNCTION`):

1. `audit_log` columns and three b-tree indexes (D3). No `NOT NULL`: old rows and the
   Supabase path stay valid. A `CHECK (on_behalf_of IS NULL OR
   jsonb_array_length(on_behalf_of) >= 1)` added `NOT VALID` then validated.
2. `approval_queue.trace`, `approval_queue.decision_trace`, `handoff_documents.trace`, each
   with an object-or-null check.
3. `write_handoff` / `read_handoff`: drop the 034 signatures first, then create the versions
   with `p_trace JSONB DEFAULT NULL` and `trace` in the read projection (the 034 pattern).
4. `get_causal_chain` (D9).
5. `coordinator_notify` body (D7), same signature.
6. A commented, paired down migration.

The immutability triggers on `audit_log` are untouched; a migration test asserts UPDATE and
DELETE still fail. The number 047 is the next free slot at `785cfef`; see Risks for the
collision with `ri-08`.

### D13 — Approvals

`submit_request()` stores `trace` from the ambient context. `decide_request()` re-parents
the deciding operation onto the submission, regardless of what the deciding client sent,
because a decision is by definition caused by its request. It does this to the ambient
context, not to a copy: after loading the request row and before the decision update it calls
`reparent_current(submission_trace)` (D17), so `causation_id` is the submission's
`action_id`, `correlation_id` and `origin` are the submission's and `hop` is the submission's
`hop + 1`, guarded. `decision_trace` is then simply the ambient envelope. Everything else the
operation writes reads the same context afterwards: the `app.trace` setting of the decision
update and therefore the trigger-built event (D7), the API-layer audit entry (task 5.2, logged
after `decide_request()` returns) and the response headers. One decision action therefore has
one correlation, one cause and one hop in the approval row, in the audit spine and on the
event, and an agent that continues with `X-Causation-Id` set to the returned
`decision_trace.action_id` and `X-Correlation-Id` set to its `correlation_id` passes D8's
recorded-cause check. A request row with a null `trace` (written before the change) is not
re-parented; the decision keeps the context the boundary established. A decision whose
recomputed `hop` exceeds the limit is rejected with 409 before the row changes; that follows
from D8 and is accepted, since an approval requested at the hop limit is the tail of a chain
the guard exists to stop. `decided_by` defaults to the chain's human id when the caller omits
it and is otherwise stored as given. `expire_stale_requests()` writes a `decision_trace`
under a scheduled root attributed to the operator; one expiry run closes many requests under
one action, so it is not re-parented.

An action performed because an approval was granted should name the decision's `action_id` as
its cause; `GET /approvals/{id}` returns `decision_trace` so the waiting agent can do so. This
is how P9's "authorizing gate" is expressed without a dedicated field, and it is the join
`ri-19` needs for per-gate, per-owner rates.

### D14 — Tests and their placement

| Area | Location |
|---|---|
| Envelope, resolution, guard, ambient context | `agent-coordinator/tests/test_trace_context.py` |
| Audit, approvals, handoffs, events | extend-by-addition in `agent-coordinator/tests/test_trace_audit.py`, `test_trace_approval.py`, `test_trace_handoffs.py`, `test_trace_events.py` (new files; existing test files are not edited) |
| Completeness guard | `agent-coordinator/tests/test_trace_completeness.py` |
| Migration | `agent-coordinator/tests/test_causal_trace_migration.py` and `tests/integration/test_causal_chain_integration.py` |
| API and MCP | `agent-coordinator/tests/test_trace_api.py` |
| Skills library | `skills/tests/trace-context/` |
| Phase record | `skills/tests/trace-context/test_phase_record_trace.py` |
| Cross-implementation parity | `skills/tests/trace-context/fixtures/chains/*.json`, consumed by both `test_trace_context.py` files; the coordinator test reads them by repository-relative path |
| Schema copies | `skills/tests/trace-context/test_schema_copies.py` (uses `change_dir()`) |

The completeness guard has two halves: a behavioral half that drives each inventoried write
path against a recording stub database, and a static half that greps `agent-coordinator/src/`
for inserts into the three tables and for `pg_notify` and fails on any file not in the
inventory.

### D15 — What this change deliberately leaves for later items

- `ri-04` owns trailer names and PR-body layout. It receives values from `current_trace()` and
  `format_on_behalf_of()` and must not re-derive either.
- `ri-18` owns the correction record. It will mint a child of the corrected action (found
  through a trailer's `Correlation-Id` or the chain query) and may add `correction.*`
  operations to the audit spine; no schema change here is needed for that.
- `ri-08` owns `work_queue`. If it adds `on_behalf_of` to queue entries it should embed
  `Principal` by `$ref` so the two stay one vocabulary.

### D16 — Task sizing note

No task is XL. Two tasks are L-adjacent and were split rather than kept: the migration (6.2
columns/indexes, 6.4 functions) and the API surface (5.2 context establishment, 5.4 chain
endpoints, 5.6 MCP). The list contains no task title joining two outcomes with "and". The
D17 work is two S tasks in phase 3 (3.11, 3.12) plus added cases in the existing test tasks
4.1, 4.3, 5.1 and 8.1.

### D17 — One context per operation: re-parenting, and recording a supplied action

Added after plan review. Two paths in the first draft corrected a record's envelope without
correcting the operation's context, or stored an action without putting it in the spine.
Both are closed by two small rules in `trace_context.py` / `handoffs.py`; no column, route or
envelope field is added.

**Re-parenting.** `reparent_current(cause: TraceContext) -> TraceContext` replaces the
ambient context for the remainder of the operation. The new context keeps `action_id`,
`on_behalf_of` and `attribution_source`, and takes `correlation_id` and `origin` from
`cause`, `causation_id = cause.action_id` and `hop = cause.hop + 1`. It then applies the D8
limit to the new `hop` (409 `causal_loop_guard`, audited, honoring `TRACE_ENFORCEMENT`) and
only then sets the context variable. It sets without a reset token, because the corrected
context must outlive the service call that made it: the boundary's own `use_trace` reset still
ends it with the operation. It must be called in the operation's own task and before the
operation's first database write, audit entry or event; calling it after a record was
captured under the old fields raises `TraceReparentError`, which is a programming error and
is covered by a test. `establish_trace()` and `reparent_current()` both publish the effective
envelope to the request scope, and the middleware reads it when the response starts, so
`X-Correlation-Id` reports the re-parented correlation.

Callers: `ApprovalService.decide_request()` with the stored submission `trace` (D13), and
`HandoffService.write()` with a supplied body `trace` (D5). Both run before their own write.

**Recording a supplied action.** When `HandoffService.write()` stores an envelope P whose
`action_id` is not the ambient one, it validates P and, after the handoff row is written,
logs one extra audit entry with `log_operation(operation="trace.action_recorded",
trace=P, ...)`, whose parameters name the `handoff_id`. The entry carries P's fields as
stored, so the spine holds P with `causation_id` equal to the previous phase action (D11),
which was recorded the same way when its handoff was uploaded. Then:

- `GET /trace/{P}/chain` returns P (200, not 404);
- the chain of the upload action W is `W → P → P_prev → … → root` and is `complete` when
  every phase of the change was uploaded;
- W's `causation_id` names a recorded action, so D8's lookup is authoritative for anything
  that later chains to P.

Validation of P before anything is stored, on top of the schema and human checks the spec
already requires: if P's `causation_id` names a recorded action, P's `correlation_id` must
equal the recorded one and P's `hop` must equal the recorded `hop + 1`, else 422
`trace_mismatch`; P's `hop` above the limit is 409 `causal_loop_guard`. An unrecorded cause
(an earlier phase written offline and never uploaded) is accepted as given, and the chain
then honestly reports `unknown_cause` at that phase: that is the exceptional gap of D3. A
repeated upload of the same P adds another `trace.action_recorded` entry under the same
action, which the chain query groups (D2, D9). If the handoff write fails, no entry is logged
under P; W's failed-write entry still names P and the chain reports `unknown_cause`.

*Rejected:* extending `get_causal_chain` to resolve `handoff_documents.trace` (and, for
symmetry, `approval_queue.trace`). It would make the query walk three tables, break D3's
single-spine rule and D8's single-table cause lookup, and still leave `lookup(P)` blind, so
a client could understate the depth of anything chained to a phase action.

*Rejected:* re-parenting at the HTTP boundary by loading the approval row inside
`establish_trace()`. The boundary would need per-route knowledge, and the MCP and internal
callers of `decide_request()` would keep the defect.

## Open questions carried to implementation

- Whether the OpenBao identity snapshot can carry a `principal` field without a change to the
  credential architecture, or whether Bao-mode deployments rely on assertion plus the operator
  principal until that roadmap adds it. The plan assumes the field is read when present and
  absent otherwise.
- Whether `GET /audit` list responses should include the full `on_behalf_of` array or only the
  human id, for payload size. The plan returns the full array.
- The exact `gh`/email matching rule for team-mode skills-side resolution when a human has
  several emails. The plan matches the registry `email` exactly and the `github` handle
  against `git config github.user` when set.

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| A write path runs outside any established context and is attributed to the process default without anyone noticing | Medium | `log_operation()` always produces a valid chain; `attribution_source` distinguishes `process_default`; the completeness guard (D14) inventories paths; a counter metric `trace_context_defaulted_total` is exported |
| `ri-08` also takes migration 047 or edits `coordinator_notify()` | Medium | Lock keys `db:migration-slot` and `feature:causal-trace-ids:notify`; whichever lands second renumbers. This change never alters the notify signature, so a body-level merge is the worst case |
| Both changes edit `coordination_api.py` | Medium | This change's edits are confined to auth helpers, one middleware registration, three response dicts and two new routes; `wp-coordinator-api` holds a file lock |
| Wrapping database writes in a transaction changes behavior | Low | Only when an ambient trace exists; single-statement transactions; existing `test_db_postgres` suites run unmodified in the package's verification |
| The per-request cause lookup adds a query to every request | Low | Only when `X-Causation-Id` is present; indexed; LRU-cached |
| Chain gaps from failed asynchronous audit inserts | Low | Reported as `unknown_cause`, never as a complete chain; `drain()` is used in tests and shutdown |
| A service re-parents after a record was already captured, leaving one action with two sets of causal fields | Low | `reparent_current()` raises `TraceReparentError` once the context has been captured (D17); the consistency scenarios compare the approval row, the audit entry and the event of one decision |
| A team flips to team mode and requests start failing with 422 | Medium | Startup check names the missing operator principal; `TRACE_ENFORCEMENT=off` is the documented escape hatch; the guide has a team-mode checklist |
| `git:<email>` sentinel principals put an email address in audit rows and session logs | Low | Only when no human is declared; `ownership-runtime` already emits the same value; the guide recommends declaring the human |
