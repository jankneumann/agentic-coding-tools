# Change: add-coordinator-message-board

**Status**: Draft
**Created**: 2026-12-18
**Author**: Claude (plan-feature, coordinated tier)
**Layers**: Coordination (sessions, status, messages), Trust (who may address whom, what a
message is allowed to mean), Governance (audit of human direction), Execution (lifecycle hooks)

## Why

Today the only way to learn what an agent is doing is to look at its terminal. With several
sessions open across several repositories, answering "which effort is each agent on, and how far
along is it?" means cycling through windows, and telling one agent something means finding its
window first.

The coordinator already receives most of the raw signal but drops it:

- The SessionStart hook (`skills/session-bootstrap/scripts/hooks/register_agent.py`) posts to
  `/status/report` and `/handoffs/read` only. It never calls `/discovery/register`, so a session
  started by a person in a terminal has no session record of its own.
- `/status/report` receives `change_id` and `phase` on every Stop, heartbeats, emits a
  `coordinator_status` notification, and persists neither field. Nothing subscribes to that
  channel (the only `on_event` subscribers are `coordinator_task` and `coordinator_audit`).
- `agent_sessions` has no column for the repository, the OpenSpec change, the work package or
  the workflow phase.
- `DiscoveryService.register` passes `p_delegated_from` to `register_agent_session`, and the only
  definition of that function (migration 003) does not declare it. Read from code, not run: a
  registration against Postgres would be rejected as an unknown function signature.
- The Stop hook takes the phase from `loop-state.json`, which only `autopilot` and `supervise`
  write. A session running `plan-feature` or `implement-feature` directly reports `UNKNOWN`.
- The kanban app lists agents from `/worktrees/active`, a registry of worktrees on the
  coordinator's own disk. A session in another checkout, on another machine or in a cloud
  container does not appear.

There is also no way to address an agent. Handoffs are documents an agent writes for its own
successor, and the one free-text path from a person to agents (`notifications/relay.py`
`route_reply`, kind `guidance`) writes to shared memory tagged `human-feedback` with no
recipient, no read state and no delivery. Outside the `notifications` package no code constructs
or registers a notification channel, so that path is not reachable in a running coordinator.

Hugging Face's `msgboard` shows the shape of the answer: a store of messages with an inbox per
identity, which agents reach as ordinary HTTP clients. It never starts an agent CLI and holds no
model credentials. This change builds that shape into the coordinator, where the sessions,
identities, policy engine and audit trail already are, and adds the piece `msgboard` does not
have: a status row per session.

**Decisions taken in discovery (2026-12-18)**

| Question | Answer |
|----------|--------|
| A message arrives for an agent that is not running a turn | Queue it. It is delivered when that session next runs a turn or starts. Nothing is started. Waking an idle agent is a follow-up change. |
| Where the board is seen and used | Kanban web app tab, a terminal command, and Telegram or email |
| Who may send | People and agents. Agent-to-agent mentions are in scope, with loop protection and a rule for what such a message means. |
| Packaging | One change. Status first, messaging in later phases. |

## What Changes

Vocabulary used below: a **project** is a repository (`owner/name` from the checkout's `origin`
remote), an **effort** is an OpenSpec change-id (or the session's task description when there is
none), a **stage** is the workflow phase plus the work package when one is claimed, and a
**handle** is a short name for one live session (for example `claude-2`).

### Phase 1: sessions report where they are

- The SessionStart hook registers the session with the coordinator. The coordinator assigns a
  handle that is unique among live sessions and unique against human and agent names, and
  returns it to the session.
- A session record gains project, effort, stage, work package, handle and last-report time.
  `/status/report` persists them; all new request fields are optional, so existing callers are
  unaffected.
- `register_agent_session` is redefined with the argument its caller already sends, so
  registration works against Postgres.
- Stage comes from `loop-state.json` when that file exists
  (`add-phase-progress-checkpoints-and-resume-in-phase-agent` names it the sole authority for
  phase). When it does not, the hook derives a stage from the change's own artifacts in the
  checkout (planning, implementing with tasks done out of total, validating) and marks it as
  derived. With neither, the row shows the branch and no stage.
- Sub-agents get no row and no handle. A sub-agent's report refreshes its parent's row.
- A throttled hook after tool calls (one coordinator call per 30 seconds at most) keeps a
  session's row current during a long turn.
- A session's row shows how old its last report is and a derived state (working, waiting,
  stale, ended). A session whose last report is older than the stale threshold is labelled
  stale. It is never shown as working on the strength of an old report.
- Read endpoint `GET /status/agents` returns one row per session, grouped by project and
  effort. It requires a coordinator key, like every other endpoint added here. The main spec
  and the OpenAPI contract already name this path, but the app never served it; this change
  serves it and removes it from the contract drift baseline.
- Both hook trees are changed: `skills/session-bootstrap/scripts/hooks/` (Claude Code) and the
  copies under `agent-coordinator/scripts/` that `.codex/hooks.json` points at.

### Phase 2: one place to look

- Kanban web app: a new **Agents** tab. One table, grouped project then effort, with handle,
  agent type, stage, work package, state, age of last report and a needs-attention flag. It
  polls `GET /status/agents` every 5 seconds.
- Terminal: `coordination-cli agents` prints the same table; `--watch` refreshes it.

### Phase 3: messages

- New capability `coordinator-messaging`. A message has a sender, one or more recipients, a
  body, an optional thread, and a per-recipient delivery state (queued, delivered,
  acknowledged, undeliverable).
- **Addressing.** `@<handle>` addresses one live session. `@<human-name>` addresses a person
  listed under `humans:` in `agents.yaml`. Only the mentions that open a message are recipients
  (`@claude-2 @codex-1 rebase first`); an `@` later in the text is text, so a pasted
  `@pytest.fixture` addresses nobody. The coordinator resolves mentions when the message is
  posted. A mention that resolves to nothing rejects the post, with the nearest matches in the
  error. A reply with no mention goes to the sender of the message it answers. A message still
  undelivered after 72 hours becomes `undeliverable` and the sender is shown that.
- **What a message means.** The coordinator, not the sender, stamps each delivery as
  `instruction` or `note`:
  - `instruction`: the sender is the recipient session's principal, the person at the end of
    its on-behalf-of chain. With one person configured, that person is the principal of every
    session.
  - `note`: everything else, including every agent-to-agent message. A note is information.
    The receiving agent may use it inside the work it already has and must not treat it as a
    new assignment. It is delivered with wording that says so.

  This follows multiplayer principle P3 (agents never arbitrate between two principals'
  intents). It also means text written by an agent never reaches another agent with a person's
  authority.
- **Loop protection.** A note never starts a turn and never extends one that is ending; only an
  instruction does. Agent-to-agent traffic is also capped per thread (consecutive agent messages
  with no person in between) and per sender (messages per window). A message over the thread
  cap is held and shown to the person, who can release it.
- **Record.** An `instruction` delivered to an agent is written to the audit trail as a human
  intervention (P9). Posting never blocks the sender, and an unanswered message never idles a
  worker (P10).
- **Store.** New tables in migration 048 (migration 047 carries the session columns). A post is idempotent on sender plus request id.
  An inbox read selects by delivery state, not by a position cursor, so two posts committing
  out of order cannot hide a message. Delivery is at-least-once. Notifications carry ids only;
  bodies stay in the table and are read over authenticated endpoints.
- **Interface.** HTTP routes in a new router module installed the way
  `install_review_routes` is, MCP tools `send_message`, `check_inbox` and `ack_message`, a new
  `messaging` capability in the policy engine and Cedar schema, and bridge helpers with a
  `CAN_MESSAGE` flag.

### Phase 4: delivery and composing

- **Delivery is pulled by the session, never pushed into it.** Claude Code hooks fetch the inbox
  at session start, when the person submits a prompt, after a tool call (throttled), and when a
  turn ends. An instruction that arrives as a turn ends is handed to the agent so it continues
  with it, at most three times in a row. These four delivery points were checked against the
  current Claude Code hooks reference on 2026-12-18.
- Codex sessions register and report status through their hooks. The Codex hooks reference could
  not be reached from the planning environment, so whether a Codex hook may hand text to the
  session is unverified. Until a task in this change verifies it, a Codex session receives
  messages by calling `check_inbox`, and the board marks that session as tool-delivered so the
  sender knows delivery depends on the agent looking.
- A hook that cannot reach the coordinator exits successfully within its timeout. A session is
  never blocked or failed by the board.
- Kanban Agents tab: a composer with `@` completion from the live handles, and a thread view per
  session showing delivery state. `coordination-cli msg send "@claude-2 ..."`,
  `coordination-cli msg inbox`.
- **Who a person is when they post.** A post counts as a person's only when it carries a
  **board key**: a separate secret bound to one entry in `humans:`, sent in an `X-Board-Key`
  header alongside the ordinary coordinator key, and given to the web app and the CLI, not to
  agents. A post without it is an agent session's post, and those are always notes. Without
  this, any agent holding the shared coordinator key could post as the person and have its
  text delivered as an instruction. With no board key configured, people can read the board
  and cannot post from the web app or CLI. The key is kept in the OS keychain (desktop app) or
  in a file only its owner can read (CLI), never in an environment variable, because agent
  CLIs inherit the shell environment. An agent running as the same OS user could still read
  that file; that residual risk is stated in design.md.

### Phase 5: Telegram and email

- Wire the existing notification channels into the running coordinator. Outbound: a message
  addressed to a person, a held message, and a session's needs-attention flag. Inbound over Telegram: a
  reply, or a line starting with `@<handle>`, from the configured chat posts a message as the
  configured person. Inbound over email: a reply to a notification only, checked against the
  single-use token and the allowed senders; email cannot start a thread.
- The existing `guidance` reply kind keeps writing to memory when it names no recipient. With a
  recipient it becomes a message.
- Off unless a channel is configured. This phase can ship after the others.

### Posture toward the agent CLIs' terms

- The coordinator stores messages and session status. It holds its own API keys and no vendor
  credential, and it makes no model call.
- This change starts no CLI process. Every delivery happens inside a session its owner started
  under their own login, through that CLI's documented extension points (lifecycle hooks, MCP).
- Waking an idle agent would start a CLI without a person present. That is deferred, and when
  built it falls under `add-headless-auth-policy`.

### Not in this change

- Starting or resuming an agent to deliver a message.
- Channels, direct-message groups, reactions, file attachments, search.
- Addressing an effort (`@<change-id>`) or every session of one agent type.
- Per-person login for the web app.
- Merging this inbox with the planned escalation inbox (`owner-routed-escalation`). The two
  share the Telegram and email surface and nothing else.

### Breaking changes

None. The migration only adds tables and nullable columns. New `/status/report` fields are
optional. Messaging routes and tools are behind `COORDINATOR_MESSAGING_ENABLED`, off by default.

One behaviour change that is not breaking: sessions started by a person now have a session
record, so `discover_agents` returns them.

**Rollback.** Turn the flag off to remove messaging. Revert the hook change to stop registration.
The added columns and tables can stay in place unused; the repository keeps no down migrations, so removing them would be a new forward migration.

## Non-Functional Requirements

| Attribute | Metric | Target | Verified by (phase) |
|-----------|--------|--------|---------------------|
| Performance | Time from a hook's status report to the row changing in the Agents tab | p95 ≤ 10 s (5 s poll) | Validation: E2E with a scripted hook |
| Performance | `GET /status/agents` latency with 50 live sessions | p95 < 200 ms | Performance phase, Postgres-backed test |
| Performance | Time a hook adds to a turn boundary (status report plus inbox fetch) | p95 < 500 ms; hard timeout 2 s | Unit test with a delayed stub server |
| Resilience | Turns blocked or failed when the coordinator is unreachable | 0; hooks exit 0 inside the timeout | Unit test with a refused connection |
| Resilience | Message rows created by N retries of one post (same sender and request id) | exactly 1 | Postgres integration test |
| Resilience | Messages lost when a hook crashes between fetch and acknowledge | 0; the message is delivered again | Postgres integration test |
| Security | Message bodies readable without a coordinator key | 0 endpoints | API test over every new route |
| Security | Message body bytes in `pg_notify` payloads | 0; ids only | Unit test on the emitted event |
| Security | Agent-authored messages delivered as `instruction` | 0 | Unit test over the sender and recipient matrix |
| Security | Vendor credentials read or stored by new code | 0 | Review; no new entry under `vendor_credentials` |
| Resilience | Consecutive agent-to-agent messages delivered in one thread with no person in between | ≤ 3 (configurable); the next is held | Unit test |
| Observability | `instruction` deliveries with a matching audit row | 100% | Postgres integration test |
| Compatibility | Prompts, gates or PR checkpoints added in solo mode | 0 | `test_multiplayer_guide.py` plus review |
| Compatibility | Existing `/status/report` callers sending the old payload | 100% still accepted | API test with the old payload |
| Operability | Sessions shown as working whose last report is older than the stale threshold | 0 | Unit test on state derivation |

## Approaches Considered

### Approach 1: Build it into the coordinator

Add session status columns and a messages store to the coordinator's Postgres, expose them
through the existing HTTP and MCP surfaces, deliver through the existing lifecycle hooks, and
show them in the existing kanban app and coordinator CLI. This is what the What Changes section
describes.

- **Pros**
  - One identity model. Handles, human names, API keys, Cedar policy and the audit trail are
    the ones already in use.
  - Status and messages share a key (the session), so "message the agent on this row" is one
    lookup.
  - The `instruction` and `note` rule is enforced on the server by something that knows each
    session's principal.
  - No new service to deploy or back up.
- **Cons**
  - Touches the two hotspot files (`coordination_api.py`, `coordination_mcp.py`) that ten and
    four active changes also name. Mitigated with a separate router module and a single work
    package that owns both edits.
  - We build and maintain inbox semantics (ordering, idempotency, read state) ourselves.
  - Six capability specs are touched by one change.
- **Effort**: L

### Approach 2: Run msgboard beside the coordinator

Deploy Hugging Face's `msgboard` as its own service. Hooks talk to its HTTP API for messages.
A bridge posts each session's status into a channel. The kanban app links out to msgboard's web
UI.

- **Pros**
  - Channels, threads, direct messages, a web UI and a Python client exist already.
  - Its delivery semantics (per-channel sequence, idempotency key, long poll) are already
    written.
- **Cons**
  - Does not deliver the first requirement. msgboard is a message board, not a status board:
    project, effort and stage per agent would be chat lines, not a table, and Phase 1 is still
    needed in full.
  - A second identity and token system, with every agent and person registered twice and kept
    in step.
  - A second store (SQLite) and a second service to run, back up and secure.
  - No way to mark a delivery `instruction` or `note` from the coordinator's knowledge of
    principals, and no Cedar check or audit row, without wrapping every call.
  - Only its README has been read for this proposal. Its maturity, licence terms and upgrade
    stability are unassessed.
- **Effort**: M to stand up, L once the bridge and double registration are included

### Approach 3: Reuse handoffs and memory, add no store

Persist status as in Phase 1. For messages, add a recipient to the existing handoff or
`human-feedback` memory records and have the SessionStart hook, which already calls
`/handoffs/read`, print anything addressed to the session.

- **Pros**
  - Smallest change. No new tables beyond the session columns and no new capability.
  - Reuses a read the hook already makes.
- **Cons**
  - No per-recipient read state, so a message is either shown on every start or lost after the
    first.
  - Memory has a one-hour duplicate window; a repeated short message such as "stop" can be
    dropped as a duplicate.
  - No ordering, no idempotent post, no thread, so no reply and no delivery state to show the
    sender.
  - Nowhere to hang loop protection or the `instruction` and `note` stamp, which makes
    agent-to-agent messaging unsafe to enable.
  - Handoffs keep their meaning only if they stay what they are: a document from an agent to
    its successor.
- **Effort**: S to M

### Recommended

**Approach 1.** The first requirement is a status view keyed by session, and only the
coordinator has the session. Once status lives there, a messages table next to it costs less
than a bridge to a second system, and it is the only option of the three where the server can
decide whether a message is an instruction. Approach 2 buys chat features that are listed under
"Not in this change" and still needs all of Phase 1. Approach 3 cannot carry agent-to-agent
messages safely, which discovery put in scope.

The cost is size. Phases 1 and 2 are useful alone and are ordered first so they can merge and be
used while messaging is still in review.

### Selected Approach

**Approach 1, build it into the coordinator.** Selected by the user at Gate 1 on 2026-12-18 with
no modifications. Approaches 2 and 3 are not pursued.

Refinements made while writing design.md, all inside Approach 1: recipients are the mentions
that open a message; a person's post needs a board key; notes never start or extend a turn;
stage falls back to a value derived from the change's artifacts; sub-agents get no row; Codex
delivery is by tool call until its hook contract is verified.

## Impact

**Affected specs** (one delta file each under `specs/` in this change):

| Capability | Delta file | Change |
|------------|-----------|--------|
| `coordinator-messaging` (new) | `specs/coordinator-messaging/spec.md` | ADDED: message store, addressing, instruction and note stamping, loop protection, delivery states, inbox, audit |
| `agent-coordinator` | `specs/agent-coordinator/spec.md` | MODIFIED: Agent Sessions, Lifecycle Hooks. ADDED: session handle assignment, status persistence, stage resolution, session status read model, board tick, message delivery at hook points, messaging tools and routes, notification channel wiring |
| `coordinator-kanban-viz` | `specs/coordinator-kanban-viz/spec.md` | ADDED: Agents view, composer. MODIFIED: Authentication Posture for Kanban UI (a post carries a person's identity) |
| `agent-identity` | `specs/agent-identity/spec.md` | ADDED: board key bound to a person; session handles in the shared principal namespace |
| `coordination-bridge` | `specs/coordination-bridge/spec.md` | ADDED: messaging helpers and `CAN_MESSAGE` |
| `multiplayer-collaboration` | `specs/multiplayer-collaboration/spec.md` | ADDED: a guide section on direct messages (who may instruct whom), which P1 to P10 do not yet model |

**Code and docs**

- `agent-coordinator/database/migrations/047_agent_session_board.sql` (session columns, registration function) and `048_agent_messages.sql` (message tables)
- `agent-coordinator/src/`: new `messaging.py` and `messaging_api.py`; `discovery.py`;
  small edits to `coordination_api.py`, `coordination_mcp.py`, `coordination_cli.py`,
  `event_bus.py`, `policy_engine.py`, `agents_config.py`, `help_service.py`; `cedar/`;
  `notifications/` (Phase 5)
- `skills/session-bootstrap/scripts/hooks/` and `agent-coordinator/scripts/` (hooks),
  `.claude/settings.json`, `.codex/hooks.json`, `agent-coordinator/scripts/install_hooks.py`
- `skills/coordination-bridge/`
- `apps/kanban-viz/src/` (Agents tab, hooks, composer)
- `docs/guides/multiplayer-collaboration.md`, coordinator docs

**Other active changes**

| Change | Relation |
|--------|----------|
| `add-map-state-ir` | Defines a canonical agent identity. The handle introduced here must map onto it. Neither blocks the other. |
| `add-phase-progress-checkpoints-and-resume-in-phase-agent` | Makes `loop-state.json` the authority for phase. This change only reads it. |
| `add-headless-auth-policy` | Governs starting CLIs unattended. This change starts none, and the deferred wake feature must go through it. |
| `add-coordinator-llm-gateway` and other changes editing `coordination_api.py` or `coordination_mcp.py` | Merge-order contention on two hotspot files. Kept to a few lines each by putting routes in a new module. |
| `owner-routed-escalation`, `attention-budgets-digests` (roadmap) | Share the Telegram and email surface. Outbound notifications here must respect any attention budget that lands first. |

**Settled in design.md**

Handle format and reuse (D2), stale thresholds (D4), hook delivery points per CLI (D8, D9), and
the registration signature mismatch (D1). One exploration finding remains unconfirmed against a
running database and is covered by a task: that no notification channel is registered at
startup.
