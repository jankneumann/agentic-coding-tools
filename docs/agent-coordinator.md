# Agent Coordinator

A multi-agent coordination system that enables AI coding agents — Claude Code, Codex, Antigravity, Grok, Pi, and others — to collaborate safely on shared codebases.

## Problem

When multiple AI agents work on the same codebase simultaneously, they face merge conflicts from concurrent edits, context loss between sessions, no shared task tracking, and safety risks from autonomous destructive operations. The agent coordinator solves these by providing shared infrastructure for locking, queuing, discovery, and verification.

## Core Capabilities

| Capability | Description |
|------------|-------------|
| **File Locking** | Exclusive locks with TTL and auto-expiration prevent concurrent edits. Supports both file paths and logical lock keys (`api:`, `db:`, `event:`, `flag:`, `env:`, `contract:`, `feature:` namespaces) |
| **Work Queue** | Task assignment with priorities, dependencies, and atomic claiming prevents double-work. Includes `get_task` by ID and orchestrator cancellation convention |
| **Session Handoffs** | Structured handoff documents preserve context across agent sessions |
| **Agent Discovery** | Agents register capabilities and status, enabling peers to find collaborators |
| **Heartbeat Monitoring** | Periodic heartbeats detect unresponsive agents; stale agents' locks are auto-released |
| **Episodic Memory** | Cross-session learning with relevance scoring and time-decay |
| **Guardrails Engine** | Deterministic pattern matching to detect and block destructive operations |
| **Agent Profiles** | Trust levels (0-4), operation restrictions, resource limits |
| **Audit Trail** | Immutable append-only logging for all coordination operations |
| **Network Policies** | Domain-level allow/block lists for outbound access control |
| **Cedar Policy Engine** | Optional AWS Cedar-based authorization (alternative to native profiles) |
| **GitHub Coordination** | Branch tracking, label locks, webhook-driven sync for restricted-network agents |
| **MCP Integration** | Native tool integration with Claude Code and other MCP clients via stdio transport |
| **Feature Registry** | Cross-feature resource claim management with conflict analysis and parallel feasibility assessment (`FULL`/`PARTIAL`/`SEQUENTIAL`) |
| **Merge Queue** | Priority-ordered merge queue with pre-merge conflict re-validation for cross-feature coordination |

## Skill Integration Patterns

Workflow skills integrate coordinator features through a transport-aware capability model.

### Transport Model

- **CLI runtimes (Claude Code CLI, Codex CLI, Antigravity CLI, Grok CLI, Pi CLI)**: use MCP tools directly.
- **Web/Cloud runtimes (Claude Web, Codex Cloud/Web)**: use HTTP detection/operations via `skills/coordination-bridge/scripts/coordination_bridge.py`.
- **Fallback**: when neither transport is available, skills run in standalone mode.

All integrated skills set:

- `COORDINATOR_AVAILABLE`
- `COORDINATION_TRANSPORT` (`mcp|http|none`)
- `CAN_LOCK`, `CAN_QUEUE_WORK`, `CAN_HANDOFF`, `CAN_MEMORY`, `CAN_GUARDRAILS`

Hooks are capability-gated and best-effort. Coordinator failures are reported informationally and do not hard-stop feature workflow execution.

### Skill-to-Capability Mapping

| Skill | Capability Hooks |
|------|-------------------|
| `/implement-feature` | lock (`CAN_LOCK`), queue (`CAN_QUEUE_WORK`), guardrails (`CAN_GUARDRAILS`), handoff read/write (`CAN_HANDOFF`) |
| `/plan-feature` | handoff read/write (`CAN_HANDOFF`), memory recall (`CAN_MEMORY`) |
| `/iterate-on-plan` | handoff read/write (`CAN_HANDOFF`), memory recall/remember (`CAN_MEMORY`) |
| `/iterate-on-implementation` | handoff read/write (`CAN_HANDOFF`), memory recall/remember (`CAN_MEMORY`) |
| `/validate-feature` | memory recall/remember (`CAN_MEMORY`) |
| `/cleanup-feature` | handoff read/write (`CAN_HANDOFF`), lock cleanup best-effort (`CAN_LOCK`) |
| `/security-review` | guardrail pre-check reporting (`CAN_GUARDRAILS`) |
| `/explore-feature` | memory recall (`CAN_MEMORY`) |
| `/parallel-implement-feature` | lock (`CAN_LOCK`), queue (`CAN_QUEUE_WORK`), guardrails (`CAN_GUARDRAILS`), handoff (`CAN_HANDOFF`), discover (`CAN_DISCOVER`), audit (`CAN_AUDIT`) |
| `/parallel-plan-feature` | handoff (`CAN_HANDOFF`), memory (`CAN_MEMORY`), discover (`CAN_DISCOVER`), policy (`CAN_POLICY`) |
| `/parallel-cleanup-feature` | lock cleanup (`CAN_LOCK`), handoff (`CAN_HANDOFF`), audit (`CAN_AUDIT`), memory (`CAN_MEMORY`) |
| `/parallel-validate-feature` | guardrails (`CAN_GUARDRAILS`), handoff (`CAN_HANDOFF`), memory (`CAN_MEMORY`), audit (`CAN_AUDIT`) |

### Setup Guidance

- CLI MCP setup and verification: `skills/setup-coordinator/SKILL.md`
- Web/Cloud HTTP setup and verification: `skills/setup-coordinator/SKILL.md`
- Shared detection preamble: `docs/coordination-detection-template.md`

For canonical skill parity, author under `skills/` and sync runtime mirrors via:

```bash
skills/install.sh --mode rsync --agents claude,agents --deps none --python-tools none
```

### Backend Scope Note

Coordinator skill integration is backend-agnostic. Neon adoption as the default cloud Postgres option is tracked in a separate coordinator infrastructure proposal; this integration change should only reference that proposal and not hard-couple skills to a specific Postgres provider.

## Architecture

```
LOCAL AGENTS (Claude Code)     CLOUD AGENTS (Claude API)
         |                              |
         | MCP (stdio)                  | HTTP API
         v                              v
+-------------------------------------------------+
|  coordination_mcp.py / coordination_api.py      |
|  - acquire_lock / release_lock / check_locks    |
|  - get_work / complete_work / submit_work       |
+-------------------------+-----------------------+
                          | asyncpg (direct)
                          v
+-------------------------------------------------+
|  PostgreSQL (ParadeDB by default; Supabase opt) |
|  - file_locks, work_queue, agent_sessions       |
|  - episodic_memories, operation_guardrails      |
|  - agent_profiles, audit_log, network_domains   |
|  - cedar_policies, verification_results         |
|  - PL/pgSQL functions (atomic operations)       |
+-------------------------------------------------+
```

Local agents connect via MCP (stdio transport). Cloud agents with restricted network access connect via HTTP API. Both share state through PostgreSQL with PL/pgSQL functions ensuring atomic operations for lock acquisition and task claiming. The default local backend is ParadeDB via Docker Compose; Supabase is supported as an optional cloud-managed alternative selected via `DB_BACKEND=supabase`.

## Implementation Status

| Phase | Scope | Status |
|-------|-------|--------|
| **Phase 1 (MVP)** | File locking, work queue, MCP server, PostgreSQL persistence | **Implemented** |
| **Phase 2** | Episodic memory, session handoffs, agent discovery, GitHub coordination, DB factory | **Implemented** |
| **Phase 3** | Guardrails engine, verification gateway, agent profiles, audit trail, network policies, Cedar policy engine | **Implemented** |
| Phase 4 | Multi-agent orchestration via Strands SDK, AgentCore integration | Specified |

### Implementation Details

- **Database**: 12 migrations, 12+ tables, 17+ PL/pgSQL functions, DatabaseClient protocol with asyncpg (Postgres/ParadeDB) as the default backend and Supabase as an optional cloud-managed alternative
- **MCP Server**: 19 tools + 7 resources
- **Services**: Locks (with logical lock key namespaces), Work Queue (with `get_task` and cancellation convention), Handoffs, Discovery, Memory, Guardrails, Profiles, Audit, Network Policies, Policy Engine (Cedar + Native), GitHub Coordination, Feature Registry, Merge Queue
- **Tests**: 300+ unit tests (respx mocks + AsyncMock)

## MCP Tools

| Tool | Description |
|------|-------------|
| `acquire_lock` | Get exclusive access to a file before editing |
| `release_lock` | Release a lock when done editing |
| `check_locks` | See which files are currently locked |
| `get_work` | Claim a task from the work queue |
| `get_task` | Get a specific task by ID (for orchestrator status polling) |
| `complete_work` | Mark a claimed task as completed/failed (with guardrails pre-check). Supports `cancel_task_convention` with `error_code="cancelled_by_orchestrator"` |
| `submit_work` | Add a new task to the work queue |
| `write_handoff` | Create a structured session handoff |
| `read_handoff` | Read the latest handoff document |
| `discover_agents` | Find other active agents |
| `register_session` | Register this agent for discovery |
| `heartbeat` | Send a heartbeat signal |
| `remember` | Store an episodic memory |
| `recall` | Retrieve relevant memories |
| `check_guardrails` | Scan text for destructive patterns |
| `get_my_profile` | Get this agent's profile and trust level |
| `query_audit` | Query the audit trail |
| `check_policy` | Check operation authorization (Cedar/native) |
| `validate_cedar_policy` | Validate Cedar policy syntax |
| `send_message` | Post a message to a session handle or a person (`@claude-2 ...`). Only when `COORDINATOR_MESSAGING_ENABLED` is on; sent as an agent, so always a `note` |
| `check_inbox` | Read this session's queued messages and mark exactly those delivered, in one call. Only when messaging is on |
| `ack_message` | Acknowledge a delivered message. Only when messaging is on |

## Session Status and Message Board

The coordinator can show what every agent session is doing and let people and agents send each
other short text messages. The status view needs no flag. Messaging is behind
`COORDINATOR_MESSAGING_ENABLED`, which defaults to off, so none of the message features below are
active until you turn them on.

### Status view and handles

Each session that registers gets a **handle**, a short label such as `claude-2` or `codex-1`, in the form
`<prefix>-<n>`. The handle is unique among sessions that have not ended and is only a label for
addressing; it never decides who may do what. Set `COORDINATOR_AGENT_HANDLE` to request a
specific handle. If it is taken, reserved or malformed, the session gets the next free default.

Sessions report a stage, task counts, a status message and a needs-human flag through the
lifecycle hooks (see [cloud-session-hooks.md](cloud-session-hooks.md)). `GET /status/agents`
returns live sessions, and sessions that ended in the last 24 hours, grouped by project and then
by change. Each session has a derived state:

| State | Meaning |
|-------|---------|
| `working` | A prompt, tick or sub-agent stop was reported within 15 minutes |
| `waiting` | The session started or stopped within 24 hours and is not running a turn |
| `stale` | The last report is older than those limits |
| `ended` | The session ended |

A stage read from `tasks.md` or the branch name is shown as inferred, because it is a reading of
files, not a statement by the agent. The web view is described in
[kanban-viz/README.md](kanban-viz/README.md).

### Message routes

All routes need the coordinator key. With messaging off, each answers 404 `messaging_disabled`.

| Route | Purpose |
|-------|---------|
| `POST /messages` | Post a message. `body` is 1 to 4000 characters and `request_id` makes a retry store one message |
| `GET /messages` | Read a thread or one session's messages |
| `GET /messages/inbox` | Read a recipient's queued deliveries, oldest first. Marks nothing |
| `POST /messages/delivered` | Record that messages were shown, for exactly the ids named |
| `POST /messages/{message_id}/ack` | Acknowledge a delivered message |
| `GET /messages/held` | List messages held by the hop limit |
| `POST /messages/{message_id}/release` | Release a held message. Needs a board key |

Recipients are the `@name` tokens that open the body, or an explicit `to` list, which wins. A name
is a live session handle or a person listed under `humans:` in `agents.yaml`. An unknown name
rejects the whole post with 422 and the nearest handles. There is no broadcast, and a session
cannot message itself.

### Instructions, notes and the board key

The coordinator marks each delivery as an `instruction` or a `note`; a client cannot choose.
A message is an instruction only when its sender is the recipient session's human principal.
Everything else is a note, which is information and not a command. A session's principal is the
one person under `humans:` when exactly one is configured; with zero or several, every delivery
is a note. See the [multiplayer guide](guides/multiplayer-collaboration.md#direct-messages-to-agents).

A person proves who they are with a **board key**, a secret sent in the `X-Board-Key` header
next to the coordinator key. The coordinator keeps only its SHA-256 digest. A board key
identifies a person on the messaging routes and grants nothing else. A board key that matches no
person is refused with 403; it is not treated as an agent post.

### Command line

| Command | What it does |
|---------|--------------|
| `coordination-cli agents` | Print the status view as a table. `--watch` redraws it |
| `coordination-cli msg send "@claude-2 ..."` | Post a message as the person who owns the board key |
| `coordination-cli msg inbox` | Read that person's queued messages |
| `coordination-cli msg reply` | Reply to a message |
| `coordination-cli board-key new --human <id>` | Generate a key, print it once and print the digest line to add to `COORDINATION_BOARD_KEYS`. Works offline |

`agents` and `msg` call the coordinator over HTTP, using `COORDINATION_API_URL` and
`COORDINATION_API_KEY`, so they work from a laptop that has no database access. The CLI reads
the board key from a file: `--board-key-file`, `COORDINATION_BOARD_KEY_FILE`, or
`~/.config/coordination-cli/board-key`. It refuses a file that group or others can read, and it
does not accept the key as an environment variable, because agent CLIs inherit the shell
environment.

### Configuration

| Variable | Default | Meaning |
|----------|---------|---------|
| `COORDINATOR_MESSAGING_ENABLED` | off | Turns on every messaging route and tool |
| `COORDINATION_BOARD_KEYS` | unset | JSON object from human id to the SHA-256 of that person's board key. An id not under `humans:` stops startup |
| `BOARD_STALE_WORKING_SECONDS` | 900 | Age after which a `working` session shows as `stale` |
| `BOARD_STALE_WAITING_SECONDS` | 86400 | Age after which a `waiting` session shows as `stale` |
| `BOARD_MESSAGE_TTL_SECONDS` | 259200 (72 hours) | A delivery still `queued` or `held` after this long becomes `undeliverable` |
| `BOARD_MAX_AGENT_HOPS` | 3 | Consecutive agent messages in a thread before further deliveries are held |
| `BOARD_RATE_LIMIT_COUNT` | 20 | Posts one session may make in the window; more is refused with 429 |
| `BOARD_RATE_LIMIT_WINDOW_SECONDS` | 600 | The rate-limit window |
| `BOARD_MAX_STOP_CONTINUATIONS` | 3 | Times in a row the Stop hook may continue a turn for an instruction |
| `BOARD_NOTIFICATION_HUMAN` | the only person under `humans:` | The person whose Telegram chat and email replies are accepted |
| `COORDINATOR_AGENT_HANDLE` | unset | Handle a session asks for when it registers |

Telegram and email notifications are off unless a channel is named in `NOTIFICATION_CHANNELS`.
Notifications carry message ids, never message bodies.

### Turning it on and off

1. Apply migrations `047_agent_session_board.sql` and `048_agent_messages.sql`.
2. Start the coordinator with messaging off. The status view and the Agents tab work from here,
   once the hooks are installed.
3. Run `coordination-cli board-key new --human <id>`, save the key in a file only you can read,
   and put the printed digest line in `COORDINATION_BOARD_KEYS`.
4. Set `COORDINATOR_MESSAGING_ENABLED=true` and restart.
5. Optionally name a channel in `NOTIFICATION_CHANNELS`.

To turn messaging off, unset the flag and restart. Stored messages stay in the tables and are
not delivered. To remove the hooks as well, delete the `board_hook.py` entries from
`.claude/settings.json`. There are no down migrations; undoing the schema takes a new forward
migration.

### How a message reaches a session

Delivery is pulled by the session, never pushed into it. In Claude Code the hook script
`board_hook.py` reads the inbox at session start, on each prompt, after tool calls (at most once
every 30 seconds) and when a turn ends. Only an `instruction` can keep a turn from ending, and at
most `BOARD_MAX_STOP_CONTINUATIONS` times in a row. A note never starts or extends a turn. A
message waits until the next of these points, so it never interrupts a running turn. A Codex
session receives messages only when its agent calls `check_inbox`, and the board marks it as
tool-delivered. Waking an idle agent to deliver a message is deferred and is not part of this
feature.

Delivery is at least once: each message is printed with its id so a repeat is recognisable.
Skills that call the coordination bridge use `try_send_message`, `try_check_inbox` and
`try_ack_message`; they return a `skipped` result and never raise when the coordinator is
unreachable or messaging is off (`CAN_MESSAGE` is false).

### Limits you should know

- Agents on one machine run as the same OS user, so an agent can read a board key file. The file
  is kept outside every repository and out of the environment, and every post made with a board key
  is audited with its source. Reading is not prevented.
- All agents share the coordinator key, so any agent can read any session's inbox and any thread
  unless per-agent keys are configured. The board is not a private channel. Do not put secrets
  in a message; bodies are stored as written and are not scanned.
- A note is text in an agent's context. It is framed as information and does not extend a turn,
  but the framing cannot make a model ignore it.

### Terms-of-service posture

This is an engineering note, not legal advice. The coordinator stores and routes text. It holds
only its own keys and never holds a vendor credential. It makes no model call. It starts no
agent CLI process: every delivery happens inside a session that its owner started under their own
login, through the CLI's documented hooks and MCP interface. Waking an idle agent would start a
CLI with no person present, so it is deferred; if built, it falls under
`add-headless-auth-policy`.

## Parallel Workflow Coordinator Extensions

### Logical Lock Keys

Beyond file paths, the lock service accepts logical lock keys with namespace prefixes:

| Prefix | Example | Purpose |
|--------|---------|---------|
| `api:` | `api:/auth/login` | API route ownership |
| `db:` | `db:users` | Database table/migration ownership |
| `event:` | `event:user.created` | Event schema ownership |
| `flag:` | `flag:dark-mode` | Feature flag ownership |
| `env:` | `env:DATABASE_URL` | Environment variable ownership |
| `contract:` | `contract:auth-api` | Contract artifact ownership |
| `feature:` | `feature:add-auth:pause` | Feature-level coordination (pause-lock) |

See [`docs/lock-key-namespaces.md`](lock-key-namespaces.md) for the full namespace reference.

### `get_task` API

The `get_task(task_id)` endpoint enables orchestrators to poll task status by ID:

- **MCP**: `get_task` tool
- **HTTP**: `GET /api/v1/tasks/{task_id}`

This is used by the DAG scheduler to monitor package progress during parallel execution.

### Cancellation Convention

The `cancel_task_convention(task_id, reason)` helper standardizes orchestrator-initiated task cancellation:

```python
await work_queue.cancel_task_convention(
    task_id=task_id,
    reason="contract revision bump required"
)
# Calls complete(success=False) with error_code="cancelled_by_orchestrator"
```

### Feature Registry

The feature registry (`src/feature_registry.py`) manages cross-feature resource claims:

- **Register**: declare lock keys a feature will use before implementation
- **Conflict analysis**: detect overlapping claims between active features
- **Feasibility assessment**: classify as `FULL` (no overlaps), `PARTIAL` (some), or `SEQUENTIAL` (too many)
- **Deregister**: free claims when a feature completes or is cancelled

Backed by `feature_registry` table (migration `012_feature_registry.sql`).

### Merge Queue

The merge queue (`src/merge_queue.py`) orders feature merges by priority:

- **Enqueue**: add a feature's PR to the merge queue
- **Pre-merge checks**: re-validate resource conflicts before merging
- **Priority ordering**: features merge in `merge_priority` order (1=highest)
- **Mark merged**: deregister feature and free its resource claims

Uses feature registry metadata for queue state (no separate table).

## Future Capabilities

**Phase 4** enables multi-agent orchestration via the Strands SDK with agents-as-tools, swarm, and graph patterns, backed by AgentCore for runtime isolation and policy enforcement.

## Design Documentation

The agent coordinator is formally specified across three OpenSpec specs:

- [`openspec/specs/agent-coordinator/spec.md`](../openspec/specs/agent-coordinator/spec.md) — formal requirements covering file locking, memory, work queue, MCP/HTTP interfaces, verification, guardrails, orchestration, and audit
- [`openspec/specs/evaluation-framework/spec.md`](../openspec/specs/evaluation-framework/spec.md) — Evaluation harness for benchmarking coordination effectiveness

The original architectural design drafts are preserved as historical artifacts under [`docs/archive/`](archive/): see [`agent-coordinator-design-original.md`](archive/agent-coordinator-design-original.md) and [`agent-coordinator-design-v1.md`](archive/agent-coordinator-design-v1.md). They predate the ParadeDB migration and the retirement of the verification gateway, and should not be treated as current.

## Getting Started

See [`agent-coordinator/README.md`](../agent-coordinator/README.md) for setup instructions, including database configuration (ParadeDB via Docker Compose, or Supabase as an optional alternative), dependency installation, Claude Code MCP integration, and development commands.

## Local Validation Ports

The local `docker-compose` stack supports host-port remapping so the coordinator can run alongside other services:

- `AGENT_COORDINATOR_DB_PORT` (default `54322`)
- `AGENT_COORDINATOR_REST_PORT` (default `3000`)
- `AGENT_COORDINATOR_REALTIME_PORT` (default `4000`)

Example:

```bash
AGENT_COORDINATOR_DB_PORT=55432 \
AGENT_COORDINATOR_REST_PORT=13000 \
AGENT_COORDINATOR_REALTIME_PORT=14000 \
docker compose -f agent-coordinator/docker-compose.yml up -d
```

When using remapped REST ports, run e2e tests with:

```bash
BASE_URL=http://localhost:13000 uv run pytest -q tests/e2e
```
