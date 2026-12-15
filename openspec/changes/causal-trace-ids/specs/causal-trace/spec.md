## ADDED Requirements

### Requirement: Trace Envelope

The system SHALL define one trace envelope, versioned by `schema_version`, in
`openspec/schemas/trace-context.schema.json`, and every traced record SHALL embed it or its
event subset. The action envelope MUST contain `schema_version`, `correlation_id`, `action_id`,
`causation_id` (a UUID or null), `hop` (a non-negative integer), `on_behalf_of`,
`attribution_source` and `origin`. `correlation_id`, `action_id` and `causation_id` MUST be
lowercase UUID strings. An envelope whose `causation_id` is null MUST have `hop` equal to 0, and
an envelope whose `causation_id` is not null MUST have `hop` of at least 1. An `action_id` MUST
NOT equal its own `causation_id`. Identifiers SHALL be minted by the party that starts the
action; the coordinator MUST NOT be required to mint them.

#### Scenario: Root envelope validates

- **WHEN** a new root trace is created for a human request
- **THEN** the envelope has a null `causation_id`, `hop` 0, an `origin.kind` of `human_request`
  and a `correlation_id` distinct from every earlier root
- **AND** it validates against `trace-context.schema.json`

#### Scenario: Child envelope keeps the correlation

- **WHEN** a child is derived from an envelope with `action_id` A, `correlation_id` C and `hop` n
- **THEN** the child has `causation_id` A, `correlation_id` C, `hop` n + 1 and a new `action_id`

#### Scenario: Self-caused envelope rejected

- **WHEN** an envelope is presented whose `causation_id` equals its `action_id`
- **THEN** validation fails and names the `causation_id` field

#### Scenario: Schema copies pinned

- **WHEN** the schema copy test runs
- **THEN** `openspec/schemas/trace-context.schema.json` is byte-identical to the copy under
  `skills/trace-context/install_assets/openspec/schemas/` and to the draft in this change's
  `contracts/schemas/`, located through `change_dir()`

### Requirement: On-Behalf-Of Chain Resolution

Every trace envelope SHALL carry a non-empty `on_behalf_of` chain of `{id, kind}` entries
ordered from the acting agent to the human principal. The last entry MUST have `kind` equal to
`human` and every earlier entry MUST have `kind` equal to `agent`. The coordinator SHALL resolve
the human from the first source that yields one, in this order: a validated assertion carried
with the request; the human bound to the authenticated API key identity; the process default
principal; the sole repository principal in solo mode. The envelope SHALL record which source
was used in `attribution_source`. The first entry of the chain MUST be the authenticated agent
identity; when an asserted chain starts with a different agent, the coordinator SHALL prepend
the authenticated agent identity so that it stays first.

#### Scenario: Chain ends in a human

- **WHEN** any trace envelope is produced by the coordinator or by the skills-side library
- **THEN** its `on_behalf_of` has at least one entry and its last entry has `kind` `human`

#### Scenario: Asserted registered human accepted

- **WHEN** a request carries `X-On-Behalf-Of: claude-local, jan` and `jan` is a registered
  human principal
- **THEN** the chain is `[claude-local (agent), jan (human)]` and `attribution_source` is
  `asserted`

#### Scenario: Assertion contradicting the key-bound human rejected

- **WHEN** the API key identity is bound to human `jan` and the request asserts a chain ending
  in a different registered human
- **THEN** the request is rejected with HTTP 403 and no operation runs

#### Scenario: Unregistered asserted human rejected in team mode

- **WHEN** the registry declares two or more humans and a request asserts a human id that is
  not registered
- **THEN** the request is rejected with HTTP 422 and error code `unknown_principal`

#### Scenario: Delegated chain preserved

- **WHEN** a sub-agent `worker-1` acts with an inherited chain `claude-local, jan`
- **THEN** its chain is `[worker-1 (agent), claude-local (agent), jan (human)]`

### Requirement: Solo Mode Attribution

When the principal registry declares fewer than two human principals, the system SHALL resolve
every chain to the sole repository principal without any prompt, gate or additional required
input. The sole principal SHALL be the single declared human, or, when none is declared, the
principal the ownership resolver derives; the coordinator SHALL use the `repository-default`
sentinel with `attribution_source` `sentinel` when it can derive none. A request that carries
no trace headers MUST succeed exactly as it did before this change.

#### Scenario: Solo chain resolves to the sole principal

- **WHEN** the registry declares exactly one human `jan` and agent `claude-local` performs an
  operation with no trace headers
- **THEN** the recorded chain is `[claude-local (agent), jan (human)]` with
  `attribution_source` `solo`

#### Scenario: No new prompts in solo mode

- **WHEN** the existing skill and coordinator test suites run in a solo-mode repository
- **THEN** they pass with no pre-existing assertion modified or removed
- **AND** no code path introduced by this change reads from standard input or requests an
  approval

#### Scenario: No declared human uses the sentinel

- **WHEN** the registry declares no human and the coordinator records an operation
- **THEN** the chain ends in `{"id": "repository-default", "kind": "human"}` and
  `attribution_source` is `sentinel`

### Requirement: Team Mode Attribution Fails Closed

When the registry declares two or more human principals, the coordinator SHALL refuse to start
without a configured operator principal that is a registered human, and SHALL reject an
authenticated mutating request for which no human principal can be resolved with HTTP 422 and
error code `principal_required`. The coordinator MUST NOT substitute a default human for an
unresolved one in team mode. Internal coordinator actions (watchdog, expiry, scheduled jobs)
SHALL be attributed to the operator principal. Setting `TRACE_ENFORCEMENT=off` SHALL disable the
rejection and attribute such requests to the operator principal with `attribution_source`
`process_default`.

#### Scenario: Team-mode start without an operator principal fails

- **WHEN** the registry declares two humans and no operator principal is configured
- **THEN** coordinator startup fails with an error naming the missing setting

#### Scenario: Unresolvable principal rejected in team mode

- **WHEN** the registry declares two humans and an authenticated mutating request arrives with
  no assertion and an API key bound to no human
- **THEN** the response is HTTP 422 with error code `principal_required`
- **AND** the rejection itself is recorded as an audit entry attributed to the operator
  principal

#### Scenario: Internal action attributed to the operator

- **WHEN** the watchdog expires a stale approval in team mode
- **THEN** the audit entry's chain ends in the operator principal

### Requirement: Ambient Trace Propagation

The coordinator SHALL establish exactly one trace context for each operation invocation (one
HTTP request, one MCP tool call, or one internal job run) before the operation executes, and
every record written during that invocation SHALL share its `action_id`. The context SHALL be
built from the `X-Correlation-Id`, `X-Causation-Id`, `X-Causal-Hop` and `X-On-Behalf-Of` request
headers when present, and SHALL be a new root otherwise. When `X-Causation-Id` names an action
the coordinator has recorded, the coordinator MUST take `correlation_id` and `hop` from the
recorded action and MUST reject a conflicting `X-Correlation-Id` with HTTP 422 and error code
`trace_mismatch`. The HTTP response SHALL carry `X-Correlation-Id` and `X-Action-Id`.

Every record of one invocation (audit entries, approval and handoff envelopes, event traces)
MUST carry the same `correlation_id`, the same cause and the same `hop`, not only the same
`action_id`. When an operation's cause is determined by the record it acts on (an approval
decision, a handoff write that supplies an envelope), the coordinator SHALL re-parent the
invocation's context onto that cause before the operation's first database write, audit entry
or event, SHALL recompute `hop` as the cause's `hop` plus 1 and apply the causal loop guard to
it, and SHALL report the re-parented `correlation_id` in `X-Correlation-Id`.

#### Scenario: Header-less request starts a root

- **WHEN** a request arrives with no trace headers
- **THEN** the operation runs under a new root context with `hop` 0
- **AND** the response carries `X-Correlation-Id` and `X-Action-Id`

#### Scenario: Known cause is authoritative

- **WHEN** a request names `X-Causation-Id` A, action A is recorded with `hop` 3 and
  `correlation_id` C, and the request claims `X-Causal-Hop: 0`
- **THEN** the operation runs with `correlation_id` C and `hop` 4

#### Scenario: Unknown cause accepted from the client

- **WHEN** a request names an `X-Causation-Id` the coordinator has never recorded, with
  `X-Correlation-Id` C and `X-Causal-Hop: 5`
- **THEN** the operation runs with `correlation_id` C, that `causation_id` and `hop` 6

#### Scenario: Conflicting correlation rejected

- **WHEN** a request names a recorded `X-Causation-Id` whose `correlation_id` is C and also
  sends `X-Correlation-Id` D
- **THEN** the response is HTTP 422 with error code `trace_mismatch`

#### Scenario: Records of one operation share an action

- **WHEN** one request writes two audit entries and one approval row
- **THEN** all three carry the same `action_id` and `correlation_id`

#### Scenario: Re-parented operation has one set of causal fields

- **WHEN** an operation established as a root with `correlation_id` R is re-parented onto a
  cause with `action_id` S, `correlation_id` C and `hop` n before its first write
- **THEN** every audit entry, stored envelope and event trace of that operation has
  `correlation_id` C, cause S and `hop` n + 1, and none has `correlation_id` R
- **AND** the response's `X-Correlation-Id` is C

#### Scenario: Re-parenting after a write is refused

- **WHEN** code attempts to re-parent an operation that has already captured its context into
  an audit entry
- **THEN** `TraceReparentError` is raised and the ambient context is unchanged

### Requirement: Audit Entries Carry Trace

Every audit entry written by `AuditService.log_operation()` SHALL store `action_id`,
`correlation_id`, `causation_id`, `hop`, `on_behalf_of` and `attribution_source`, taken from an
explicitly supplied trace when given and from the ambient context otherwise. When no context is
established, `log_operation()` SHALL create a root context attributed to the process default
principal. A failure to resolve the trace MUST NOT prevent the audit entry from being written;
the entry SHALL then carry the `repository-default` sentinel chain and the failure SHALL be
logged at error level. Existing callers of `log_operation()` MUST continue to work without
passing any new argument. `GET /audit` SHALL return the trace fields and SHALL accept a
`correlation_id` filter.

#### Scenario: Entry inherits the ambient trace

- **WHEN** a service calls `log_operation(operation="acquire_lock", ...)` with no trace
  argument inside a request whose context has `action_id` A
- **THEN** the inserted row has `action_id` A and a non-empty `on_behalf_of` ending in a human

#### Scenario: Entry without a context becomes a root

- **WHEN** `log_operation()` is called with no ambient context established
- **THEN** the inserted row has `hop` 0, a null `causation_id` and a chain ending in the
  process default principal

#### Scenario: Resolution failure does not drop the entry

- **WHEN** trace resolution raises while an audit entry is being logged
- **THEN** the entry is still inserted, with a chain ending in `repository-default`
- **AND** an error is logged naming the operation

#### Scenario: Audit query filters by correlation

- **WHEN** a client calls `GET /audit?correlation_id=C`
- **THEN** only entries with `correlation_id` C are returned, each with its trace fields

### Requirement: Approvals Carry Trace

An approval request SHALL store the envelope of the action that submitted it in `trace`, and a
decision SHALL store the envelope of the deciding action in `decision_trace`. The
`decision_trace` MUST have the submission's `correlation_id`, MUST name the submission's
`action_id` as its `causation_id`, and MUST end in the deciding human principal. The existing
`decided_by` field SHALL remain and SHALL be set to the deciding human's id when the caller
does not supply it. Expiry by the coordinator SHALL record a `decision_trace` attributed to the
operator principal.

A decision made through `decide_request()` SHALL be re-parented as an operation, not only in
its stored envelope: the audit entries and the event trace of the deciding action MUST carry
the same `correlation_id`, cause and `hop` as `decision_trace`, whatever trace headers the
deciding client sent or omitted, and `decision_trace.hop` MUST be the submission's `hop` plus
1. A decision whose `hop` would exceed the configured maximum SHALL be rejected by the causal
loop guard before the approval row changes. A request whose stored `trace` is null SHALL be
decided under the context the request boundary established.

#### Scenario: Submission records its trace

- **WHEN** an agent submits an approval request
- **THEN** the stored row's `trace.on_behalf_of` is non-empty and ends in a human

#### Scenario: Decision chains to the submission

- **WHEN** a human decides a request whose submission has `action_id` S and `correlation_id` C
- **THEN** `decision_trace.causation_id` is S, `decision_trace.correlation_id` is C and the
  last entry of `decision_trace.on_behalf_of` is the deciding human

#### Scenario: Header-less decision is recorded consistently

- **WHEN** a client that sends no trace headers decides a request whose submission has
  `action_id` S, `correlation_id` C and `hop` n
- **THEN** `decision_trace`, the audit entry of the decision and the trace of the event
  emitted for the approval row all have `correlation_id` C and `hop` n + 1
- **AND** the audit entry has `causation_id` S and the same `action_id` as `decision_trace`,
  and the event's `trace.causation_id` is that `action_id`

#### Scenario: Decision with foreign trace headers is re-parented

- **WHEN** the deciding client sends `X-Correlation-Id` D and an `X-Causation-Id` naming an
  action other than the submission
- **THEN** the decision's audit entry and `decision_trace` both have the submission's
  `correlation_id` and name the submission's `action_id` as `causation_id`

#### Scenario: Continuing from a decision is accepted

- **WHEN** an agent reads `decision_trace` from `GET /approvals/{id}` and sends a request
  with `X-Causation-Id` equal to `decision_trace.action_id` and `X-Correlation-Id` equal to
  `decision_trace.correlation_id`
- **THEN** the request is accepted without `trace_mismatch` and runs at
  `decision_trace.hop` + 1

#### Scenario: Decision beyond the hop limit rejected

- **WHEN** a client decides a request whose submission `hop` equals the configured maximum
- **THEN** the response is HTTP 409 with error code `causal_loop_guard` and the approval row
  is unchanged

#### Scenario: Expired request attributed to the operator

- **WHEN** `expire_stale_requests()` expires a pending request
- **THEN** its `decision_trace` chain ends in the operator principal

### Requirement: Handoffs Carry Trace

A handoff document written through `HandoffService.write()` SHALL store the trace envelope in
`trace`, taken from the request body when the writer supplies one and from the ambient context
otherwise, and `read()` SHALL return it. A supplied envelope MUST validate against the schema
and its human principal MUST pass the same validation as an asserted chain. The stored
procedure signature change MUST NOT leave two overloads of `write_handoff` or `read_handoff`.

When the writer supplies an envelope, the supplied action SHALL itself be recorded in the
audit spine: after the handoff is stored, the coordinator SHALL write one audit entry with
operation `trace.action_recorded` that carries the supplied envelope's `action_id`,
`correlation_id`, `causation_id`, `hop` and `on_behalf_of`, and the writing request's own
action SHALL be re-parented onto the supplied action. A supplied envelope whose
`causation_id` names a recorded action MUST have that action's `correlation_id` and its `hop`
plus 1, and SHALL otherwise be rejected with HTTP 422 and error code `trace_mismatch` before
anything is stored; a supplied `hop` above the configured maximum SHALL be rejected by the
causal loop guard.

#### Scenario: Handoff stores a supplied trace

- **WHEN** a phase record writes a handoff with a `trace` whose `action_id` is P
- **THEN** the stored handoff's `trace.action_id` is P and the audit entry for the write has
  `causation_id` P

#### Scenario: Supplied phase action is recorded in the spine

- **WHEN** a handoff write with a supplied `trace` whose `action_id` is P, `correlation_id`
  is C and `hop` is n succeeds
- **THEN** an audit entry with operation `trace.action_recorded` exists with `action_id` P,
  `correlation_id` C, `hop` n and P's `on_behalf_of`
- **AND** the audit entry for the write itself has `correlation_id` C and `hop` n + 1, also
  when the request carried no trace headers

#### Scenario: Supplied phase action is queryable

- **WHEN** a client calls `GET /trace/{action_id}/chain` for P after that write
- **THEN** the response is HTTP 200 and the first node has `action_id` P

#### Scenario: Chain walks through uploaded phase records

- **WHEN** two consecutive phase records of one change, with actions P1 (a root) and P2
  (caused by P1), were each uploaded as a handoff, and a client queries the chain for the
  action that uploaded P2
- **THEN** the result lists the upload action, P2 and P1 in that order with `complete` true

#### Scenario: Supplied trace contradicting its recorded cause rejected

- **WHEN** a handoff write supplies a `trace` whose `causation_id` names a recorded action
  with `correlation_id` C while the supplied `correlation_id` is D
- **THEN** the response is HTTP 422 with error code `trace_mismatch`, no handoff is stored
  and no `trace.action_recorded` entry is written

#### Scenario: Earlier phase never uploaded leaves an honest gap

- **WHEN** a handoff supplies a `trace` whose `causation_id` names an action the coordinator
  has never recorded
- **THEN** the write succeeds and the chain for the supplied action has `complete` false and
  `reason` `unknown_cause`

#### Scenario: Handoff without a supplied trace uses the ambient one

- **WHEN** a client writes a handoff with no `trace` field
- **THEN** the stored handoff's `trace` equals the request's ambient envelope

#### Scenario: Single overload after migration

- **WHEN** the migration has been applied
- **THEN** exactly one function named `write_handoff` and one named `read_handoff` exist

### Requirement: Events Carry Trace

Every `CoordinatorEvent` delivered to a subscriber SHALL carry a `trace` object with `event_id`,
`correlation_id`, `causation_id`, `hop` and `on_behalf_of`, where `causation_id` is the
`action_id` of the action that caused the event and `hop` and `on_behalf_of` are that action's.
Trigger-built payloads SHALL take the trace from a transaction-local database setting written by
the coordinator's database client; Python-built payloads SHALL take it from the ambient context.
`coordinator_notify()` MUST keep its existing parameter list. Payload truncation MUST NOT remove
or alter `trace`. When a payload arrives without a `trace` (a write that bypassed the
coordinator, or the Supabase backend), the event bus SHALL attach a root trace attributed to the
operator principal with `attribution_source` `sentinel` before dispatch.

#### Scenario: Trigger-built event carries the causing action

- **WHEN** an operation with `action_id` A updates a `work_queue` row to `completed`
- **THEN** the `task.completed` event delivered to subscribers has `trace.causation_id` A and
  a non-empty `trace.on_behalf_of` ending in a human

#### Scenario: Python-built event carries the ambient trace

- **WHEN** `POST /status/report` emits a `coordinator_status` event during an operation with
  `action_id` A
- **THEN** the event's `trace.causation_id` is A

#### Scenario: Truncation preserves trace

- **WHEN** an event's context exceeds the payload limit and is truncated
- **THEN** the serialized payload still contains the complete `trace` object

#### Scenario: Trace-less payload normalized

- **WHEN** the bus receives a NOTIFY payload with no `trace`
- **THEN** the dispatched event has a root `trace` ending in the operator principal with
  `attribution_source` `sentinel`

#### Scenario: Notify function not overloaded

- **WHEN** the migration has been applied
- **THEN** exactly one function named `coordinator_notify` exists and it accepts the same
  seven parameters as before

### Requirement: Echo Identification

The system SHALL let an agent identify an event caused by its own action from the event's
`causation_id`. `is_echo(event, agent_id)` SHALL return true when the first entry of
`event.trace.on_behalf_of` is `agent_id`, and the skills-side library SHALL additionally treat
an event as an echo when its `trace.causation_id` is in the set of `action_id` values the
caller has minted in the current process. The event bus MUST NOT suppress echoes itself.

#### Scenario: Own action's event is an echo

- **WHEN** agent `claude-local` completes a task under `action_id` A and receives the resulting
  `task.completed` event
- **THEN** `is_echo(event, "claude-local")` is true and `event.trace.causation_id` is A

#### Scenario: Another agent's event is not an echo

- **WHEN** agent `codex-local` receives that same event
- **THEN** `is_echo(event, "codex-local")` is false

#### Scenario: Echo resolvable by causation ID

- **WHEN** a client queries the chain for the event's `causation_id`
- **THEN** the first node's acting agent is the agent that caused the event

### Requirement: Causal Loop Guard

The system SHALL reject an action whose `hop` would exceed the configured maximum, which
defaults to 32 and is set by `TRACE_MAX_HOPS`. The coordinator SHALL respond with HTTP 409 and
error code `causal_loop_guard`, MUST NOT execute the operation, and SHALL record the rejection
as an audit entry carrying the offending `correlation_id`. The skills-side library SHALL raise
`CausalLoopError` when deriving a child beyond the maximum. Setting `TRACE_ENFORCEMENT=off`
SHALL turn the rejection into a logged warning.

#### Scenario: Chain at the limit accepted

- **WHEN** a request would run at `hop` equal to the configured maximum
- **THEN** the operation runs

#### Scenario: Chain over the limit rejected

- **WHEN** a request names a recorded cause whose `hop` equals the configured maximum
- **THEN** the response is HTTP 409 with error code `causal_loop_guard`
- **AND** the operation does not run
- **AND** an audit entry with operation `trace.loop_guard_rejected` and the offending
  `correlation_id` is written

#### Scenario: Understated hop cannot evade the guard

- **WHEN** a request names a recorded cause at the maximum `hop` and claims `X-Causal-Hop: 0`
- **THEN** the response is HTTP 409 with error code `causal_loop_guard`

#### Scenario: Local derivation guarded

- **WHEN** the skills-side library derives a child from an envelope at the maximum `hop`
- **THEN** it raises `CausalLoopError` naming the `correlation_id`

### Requirement: Causal Chain Query

The coordinator SHALL return, for any audit entry or `action_id`, the chain of actions from that
action back to its root, ordered from the queried action to the root. Each node SHALL contain
`action_id`, `causation_id`, `hop`, `on_behalf_of`, the acting agent, the earliest timestamp and
the operations recorded under that action. The result SHALL state `complete` as true only when
the last node has a null `causation_id`; otherwise it SHALL state `complete` as false with
`broken_at` set to the missing `causation_id` and a `reason` of `unknown_cause`,
`untraced_ancestor`, `depth_limit` or `cycle`. The query MUST terminate on cyclic data. It SHALL
be available as `AuditService.causal_chain()`, `GET /audit/{entry_id}/chain`,
`GET /trace/{action_id}/chain` and the MCP tool `get_causal_chain`.

#### Scenario: Complete chain to a human request

- **WHEN** a human request causes action A, A causes B and B causes C, and a client queries the
  chain for an audit entry of C
- **THEN** the result lists C, B, A in that order with `complete` true
- **AND** node A has a null `causation_id` and its chain ends in the requesting human

#### Scenario: Chain broken at an unknown cause

- **WHEN** the queried action's ancestor names a `causation_id` the coordinator never recorded
- **THEN** the result has `complete` false, `broken_at` equal to that ID and `reason`
  `unknown_cause`

#### Scenario: Entry written before the change

- **WHEN** a client queries the chain for an audit entry with null trace fields
- **THEN** the response is HTTP 200 with an empty `nodes` list, `complete` false and `reason`
  `untraced_ancestor`

#### Scenario: Cyclic data terminates

- **WHEN** stored rows form a causation cycle
- **THEN** the query returns with `complete` false and `reason` `cycle`

#### Scenario: Unknown action

- **WHEN** a client queries `GET /trace/{action_id}/chain` for an ID with no recorded entry
- **THEN** the response is HTTP 404

### Requirement: Phase Records Carry Trace

`PhaseRecord` SHALL have an optional `trace` field, and `write_both()` SHALL resolve one when it
is unset: from the `TRACE_*` environment when present, otherwise as a child of the most recent
phase record of the same change, otherwise as a new root. `write_both()` SHALL render the trace
as a `**Trace**` line in the session-log entry, SHALL include it in the coordinator handoff
payload and in the local fallback file, and `parse_markdown()` SHALL restore it. Trace
resolution MUST NOT raise out of `write_both()`; a failure SHALL be reported in
`PhaseWriteResult.warnings`. The phase-record and handoff-local-fallback schemas SHALL accept
the field.

#### Scenario: First phase of a change is a root

- **WHEN** `write_both()` runs for a change with no earlier phase record and no `TRACE_*`
  environment
- **THEN** the appended session-log entry has a `**Trace**` line with `hop` 0 and a chain
  ending in a human

#### Scenario: Next phase chains to the previous one

- **WHEN** a second phase record is written for the same change
- **THEN** its `causation_id` is the previous record's `action_id` and its `correlation_id` is
  unchanged

#### Scenario: Trace written with the coordinator unavailable

- **WHEN** `write_both()` runs with no coordinator reachable
- **THEN** the local fallback file's payload contains the same `trace` as the session-log entry

#### Scenario: Trace round-trips through markdown

- **WHEN** a rendered entry is parsed by `parse_markdown()`
- **THEN** the restored record's `trace` equals the original

#### Scenario: Sanitizer leaves the trace line intact

- **WHEN** the session-log sanitizer runs over an entry with a `**Trace**` line
- **THEN** the line contains no `[REDACTED:` marker

### Requirement: Git-Native Trace Library

The repository SHALL provide `skills/trace-context/` as an infrastructure skill that creates,
derives, serializes and resolves trace envelopes without importing coordinator code and without
opening a network connection. It SHALL expose `TraceContext`, `new_root()`, `child()`,
`current_trace(change_id)`, `to_env()` / `from_env()`, `to_headers()` / `from_headers()`,
`format_on_behalf_of()` / `parse_on_behalf_of()` and `resolve_on_behalf_of()`, and a `chain`
command that reconstructs a change's chain from its session log and local handoff files. The
textual chain form SHALL be the principal ids joined by a comma and a space, acting agent first
and human last. In team mode the library SHALL resolve the human from `TRACE_ON_BEHALF_OF`, then
from the registered human whose `email` or `github` matches the local git identity, and SHALL
raise `PrincipalUnresolvedError` otherwise.

#### Scenario: Works with no coordinator

- **WHEN** the library's tests run with `COORDINATION_API_URL` unset and socket creation
  blocked
- **THEN** every test passes

#### Scenario: Environment round trip

- **WHEN** a parent exports `to_env()` and a child process calls `from_env().child()`
- **THEN** the child's `causation_id` is the parent's `action_id` and the `correlation_id`
  matches

#### Scenario: Chain text codec round trip

- **WHEN** `format_on_behalf_of()` renders `[worker-1 (agent), claude-local (agent), jan (human)]`
- **THEN** the text is `worker-1, claude-local, jan` and `parse_on_behalf_of()` restores the
  same chain

#### Scenario: Current trace for a change

- **WHEN** `current_trace("some-change")` is called after two phase records were written for
  that change
- **THEN** it returns the envelope of the latest phase record

#### Scenario: Local chain reconstruction

- **WHEN** the `chain` command runs for a change with three phase records and no coordinator
- **THEN** it prints three nodes from latest to root and reports the chain complete

#### Scenario: Team mode without a resolvable human

- **WHEN** the registry declares two humans, `TRACE_ON_BEHALF_OF` is unset and the git identity
  matches neither
- **THEN** `resolve_on_behalf_of()` raises `PrincipalUnresolvedError`

### Requirement: Trace-Less Client Compatibility

The coordinator SHALL continue to accept requests, handoff writes and approval calls from
clients that send no trace headers or fields, and SHALL continue to read rows written before
this change. Response bodies MUST only gain fields; no existing field SHALL be removed or
change type.

#### Scenario: Old client writes a handoff

- **WHEN** a client that predates this change posts to `/handoffs/write` in solo mode
- **THEN** the response is unchanged in shape and the stored handoff has a resolved `trace`

#### Scenario: Old row reads cleanly

- **WHEN** an approval row with null `trace` and `decision_trace` is read
- **THEN** the service returns it with both fields null and raises no error

### Requirement: Trace Completeness Guard

The repository SHALL contain a test that enumerates the coordinator's write paths for audit
entries, approvals, approval decisions, handoffs and events, and fails when any of them produces
a record without a non-empty `on_behalf_of` ending in a human principal. A newly added write
path to those tables or to `pg_notify` that is not covered by the enumeration MUST cause the
test to fail.

#### Scenario: Every enumerated path is attributed

- **WHEN** the guard test drives each enumerated write path with a stub database
- **THEN** every captured record has a chain whose last entry has `kind` `human`

#### Scenario: Uncovered write path fails the guard

- **WHEN** a source file under `agent-coordinator/src/` gains a direct insert into
  `audit_log`, `approval_queue` or `handoff_documents`, or a `pg_notify` call, that is not
  listed in the guard's inventory
- **THEN** the guard test fails and names the file

### Requirement: Trace Storage Migration

The database migration SHALL add nullable trace columns to `audit_log`, `approval_queue` and
`handoff_documents`, indexes on `audit_log.action_id`, `audit_log.correlation_id` and
`audit_log.causation_id`, and the `get_causal_chain` function, and SHALL be re-runnable without
error. It SHALL preserve the append-only guarantees of `audit_log` and SHALL include a paired
down migration.

#### Scenario: Migration applies to an existing database

- **WHEN** the migration runs against a database holding rows written before the change
- **THEN** it succeeds and those rows have null trace columns

#### Scenario: Migration is re-runnable

- **WHEN** the migration runs a second time
- **THEN** it succeeds and leaves the schema unchanged

#### Scenario: Audit log stays append-only

- **WHEN** an update or delete of an `audit_log` row is attempted after the migration
- **THEN** the database rejects it as before

### Requirement: Causal Trace Documentation

The repository SHALL document the trace envelope, the carriers (headers, environment variables,
session-log line), the resolution order, the loop guard and the chain query in
`docs/guides/causal-trace.md`, linked from `docs/guides/documentation.md`, and
`docs/guides/multiplayer-collaboration.md` SHALL list `causal-trace-ids` mechanisms as existing
for P1 and P9 once the change ships.

#### Scenario: Guide reachable

- **WHEN** a reader opens `docs/guides/documentation.md`
- **THEN** it links to `docs/guides/causal-trace.md` and that file exists

#### Scenario: Multiplayer guide stays valid

- **WHEN** the multiplayer guide guard test runs after the guide is updated
- **THEN** it passes
