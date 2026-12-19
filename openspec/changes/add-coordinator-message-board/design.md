# Design: add-coordinator-message-board

## Context

The coordinator (`agent-coordinator/`) is a FastAPI and FastMCP service over Postgres. It
already has agent sessions (`agent_sessions`), API-key identities, a Cedar policy engine, an
audit trail, an event bus on `LISTEN/NOTIFY`, and three notification channels that nothing
registers at startup. Lifecycle hooks for Claude Code live in
`skills/session-bootstrap/scripts/hooks/`; Codex uses copies under `agent-coordinator/scripts/`.
The kanban web app (`apps/kanban-viz/`) reads the coordinator over HTTP with one API key.

Facts this design rests on, each read from code on 2026-12-18 and none run against a database:

| Fact | Where |
|------|-------|
| `DiscoveryService.register` sends `p_delegated_from`; `register_agent_session` does not declare it | `src/discovery.py:133`, `database/migrations/003_agent_discovery.sql:24` |
| `agent_heartbeat` with no session id updates every session of that `agent_id` | `database/migrations/023_add_phase_archetype.sql:91` |
| `/status/report` heartbeats by `agent_id` and persists neither `change_id` nor `phase` | `src/coordination_api.py:2845` |
| Several terminals share one API-key identity, so `agent_id` does not identify a session | `_principal_for_api_key`, `src/coordination_api.py:673` |
| Hooks already derive a session id (hook payload, then `SESSION_ID`, then a fallback) | `skills/session-bootstrap/scripts/hooks/session_scope.py` |
| `NotifierService.register_channel` has no caller outside `notifications/` | grep over `agent-coordinator/src` |
| The Telegram channel can send and cannot receive; email replies carry a single-use token | `src/notifications/telegram.py`, `src/notifications/relay.py` |

Hook behaviour for Claude Code was checked against `code.claude.com/docs/en/hooks` on
2026-12-18. The Codex hooks reference could not be reached from the planning environment (its
host is not on the network allowlist), so nothing here depends on Codex hook output.

## Goals / Non-Goals

**Goals**

- One table that shows, for every live session, its project, effort, stage, state and the age
  of its last report.
- A person can address one session with `@handle` from the web app, the terminal or Telegram,
  and see whether the message was delivered.
- An agent can leave a note for another session without being able to direct it.
- No session is ever blocked, failed or started by the board.

**Non-Goals**

- Starting or resuming an agent CLI to deliver a message.
- Channels, groups, attachments, reactions, search.
- Per-person login for the web app.
- Team-mode routing between several people. The data model records the person; the routing
  rules for more than one person are left to the multiplayer work.

## Decisions

### D1: Fix registration and reuse `/discovery/register`

Migration `047_agent_session_board.sql` drops `register_agent_session(TEXT, TEXT, TEXT, TEXT[], TEXT)`
and creates it again with the argument the caller already sends (`p_delegated_from`) plus the
board fields: handle prefix, requested handle, reserved names, project, change id, phase,
delivery mode and metadata. It returns `{success, session_id, handle}`.

The SessionStart hook calls the existing `POST /discovery/register`. That route gains optional
request fields and a `handle` in its response. No new registration endpoint is added, because
the existing one already carries the authentication and the `register_session` policy check.

The first test written for this change registers through `DiscoveryService.register` against
Postgres. It is expected to fail before the migration, which also confirms the mismatch.

### D2: Handles

A handle names one live session.

- Format: `<prefix>-<n>`, matching `^[a-z][a-z0-9-]{1,31}$`. The prefix is `claude` for
  `claude_code`, `codex` for `codex`, and otherwise the agent type lowercased with every
  character outside `[a-z0-9]` replaced by `-`.
- `n` is the lowest positive integer for which `<prefix>-<n>` is free among live sessions and
  is not a reserved name. Reserved names are the ids under `humans:` and the agent names in
  `agents.yaml`; the service passes them to the function, because the database does not hold
  them.
- `COORDINATOR_AGENT_HANDLE` requests a specific handle. If it is taken, reserved or malformed,
  the session gets the next free default handle and the response says the request was not
  honoured.
- A session that registers again with the same session id (resume, compact, clear) keeps its
  handle, and registering clears `ended_at`. If the session had ended and its handle has since
  gone to another live session, it gets the next free default handle. Deliveries are keyed by
  session id, so its queued messages still reach it.
- Allocation runs inside the function under a transaction-scoped advisory lock. A partial
  unique index on `handle WHERE ended_at IS NULL AND handle IS NOT NULL` is the backstop.
- A handle is a label for addressing. It is never an input to authorization.

A live session is a row whose `ended_at` is null. The SessionEnd hook's report sets `ended_at`.

### D3: Status is stored per session

New nullable columns on `agent_sessions`:

| Column | Meaning |
|--------|---------|
| `handle` | D2 |
| `project` | `owner/name` from the checkout's `origin` remote; the directory name when there is no remote |
| `change_id` | The effort |
| `phase`, `phase_source` | Stage, and whether it came from `loop-state`, `artifacts` or `none` |
| `tasks_done`, `tasks_total` | Set when the stage was derived from `tasks.md` |
| `work_package` | When one is claimed |
| `status_message` | Up to 500 characters |
| `needs_human` | Boolean |
| `last_event` | `session_start`, `prompt`, `tick`, `stop`, `subagent_stop` or `end` |
| `last_report_at` | Time of the last report |
| `delivery_mode` | `hook` or `tool` (D9) |

Host name, working directory and branch go in the existing `metadata` column.

`POST /status/report` gains an optional `session_id` and the fields above. The request already
carries `change_id`, `phase`, `message` and `needs_human`; those keep their names, and `message`
is stored in `status_message`. The request's existing `event_type` names the status event to
emit and is unchanged; the hook event is a new field, `lifecycle_event`, stored in `last_event`.
When `session_id` is present the report updates that row only. When it is absent the route behaves exactly as it does
today. The response gains `inbox_count`, the number of queued deliveries for that session, so a
hook fetches the inbox only when there is something in it.

**Stage resolution** happens in the hook, which is the only party that can see the checkout:

1. `loop-state.json` in the working directory: `current_phase` and `change_id`, source
   `loop-state`.
2. Otherwise a change id from `CHANGE_ID`, a branch named `openspec/<id>`, or the worktree name.
   If `openspec/changes/<id>/` exists the stage is derived: `planning` when `tasks.md` has no
   checked task, `implementing` with done and total counts when some are checked, `validating`
   when all are checked or a validation report exists. Source `artifacts`.
3. Otherwise no stage, and the row shows the branch. Source `none`.

A derived stage is always shown as derived. It is a reading of files, not a statement by the
agent.

**Sub-agents** get no row and no handle. A SubagentStop report carries the parent's session id
and refreshes the parent's row.

### D4: State is derived when read, never stored

| State | Rule |
|-------|------|
| `ended` | `ended_at` is set |
| `stale` | `last_event` is `prompt`, `tick` or `subagent_stop` and the last report is older than 15 minutes; or `last_event` is `session_start` or `stop` and it is older than 24 hours |
| `working` | `last_event` is `prompt`, `tick` or `subagent_stop`, within 15 minutes |
| `waiting` | `last_event` is `session_start` or `stop`, within 24 hours |

15 minutes is the existing dead-agent default. Both thresholds are configurable
(`BOARD_STALE_WORKING_SECONDS`, `BOARD_STALE_WAITING_SECONDS`). `needs_human` is a separate flag
shown beside the state. The age of the last report is always returned, so a reader can judge a
row for themselves.

### D5: Message store

Two tables.

`agent_messages`: `id` UUID, `seq` identity (display order only), `thread_id`, `reply_to`,
`sender_kind` (`human`, `agent`, `system`), `sender_id`, `sender_handle`, `request_id`, `body`
(1 to 4000 characters), `agent_hops`, `source` (`web`, `cli`, `mcp`, `telegram`, `email`),
`created_at`. Unique on `(sender_kind, sender_id, request_id)`.

`agent_message_deliveries`: `message_id`, `recipient_kind` (`human`, `session`), `recipient_id`,
`recipient_handle`, `kind` (`instruction`, `note`), `state` (`queued`, `held`, `delivered`,
`acknowledged`, `undeliverable`), `hold_reason`, and a timestamp per state. Primary key
`(message_id, recipient_kind, recipient_id)`. Index on `(recipient_kind, recipient_id, state)`.

- **Idempotent post.** A second post with the same sender and `request_id` returns the first
  message and creates nothing.
- **Inbox by state, not by position.** An inbox read returns the recipient's `queued`
  deliveries, oldest first. A position cursor was rejected: two posts can commit in the
  opposite order to their sequence numbers, and a reader that had moved past the higher number
  would never see the lower one.
- **Receipt.** The hook prints the messages and then posts a delivered receipt. If it dies in
  between, the deliveries are still `queued` and are returned again. Delivery is at-least-once;
  each message is printed with its id so a repeat is recognisable.
- **Acknowledged** means the recipient replied to the message or called `ack_message`.
- **Expiry.** The watchdog moves deliveries that have been `queued` or `held` for 72 hours
  (`BOARD_MESSAGE_TTL_SECONDS`) to `undeliverable`. Nothing else expires a message. A message to
  a session that has ended stays `queued` until expiry, so a resumed session still receives it.
- **Bodies are not secrets and are not scanned.** They are stored as written. The body limit and
  the rule that bodies never enter a notification payload (D11) bound the exposure.

### D6: Addressing

- Recipients are the `@name` tokens at the start of the body, up to the first token that is not
  a mention. An explicit `to` list in the request takes precedence over the body and is what
  programmatic callers should send.
- A name resolves to a live session's handle or to an id under `humans:`. Nothing else is
  addressable.
- An unresolved name rejects the whole post with status 422 and up to three nearest handles.
  Nothing is stored.
- A reply (`reply_to` set) with no recipient goes to the sender of the message it answers.
- A post with no recipient and no `reply_to` is rejected. There is no broadcast.
- A session may not address itself.

### D7: What a message means, and who a person is

**Kind.** The coordinator stamps every delivery. A client cannot set it.

- `instruction`: the sender is a person, and that person is the recipient session's principal.
- `note`: every other case, including every message sent by an agent and every delivery to a
  person.

A session's principal is the one person configured under `humans:` when there is exactly one.
With zero or several people configured the principal is unknown and every delivery is a `note`.
Assigning sessions to people when there are several is team-mode work and is not built here.

**Board key.** A post is a person's only if the request carries a board key in the
`X-Board-Key` header, in addition to the ordinary coordinator key. The coordinator is configured
with `COORDINATION_BOARD_KEYS`, a JSON object from human id to the SHA-256 of that person's key.
A request whose board key hashes to a configured value is from that person. The comparison is
constant-time.

- A board key identifies a person for the messaging routes and nothing else. It is not an
  API-key identity, grants no other operation, and is not accepted in place of a coordinator
  key.
- A post with no board key is from an agent. It must name a live `session_id` whose `agent_id`
  matches the calling key's identity, and it is stamped `note`.
- A board key that matches nothing is refused with status 403. The post is not downgraded to an
  agent post.
- A human id in `COORDINATION_BOARD_KEYS` that is not under `humans:` is a startup error.
- `coordination-cli board-key new --human <id>` prints a new key and the configuration line
  holding its hash. The coordinator never stores the key itself.

**Where a person keeps the key.** Agents hold the shared coordinator key, and agent CLIs
inherit the environment of the shell that started them. So:

- The CLI reads the board key from a file (`--board-key-file`, `COORDINATION_BOARD_KEY_FILE`,
  or `~/.config/coordination-cli/board-key`) and refuses a file readable by group or others. It
  does not accept the key's value in an environment variable.
- The web app takes the key from the OS keychain (Tauri) or from a value the person pastes into
  the browser. It is never a build-time constant.

See Risks for what this does and does not prevent.

**Telegram and email.** A Telegram update from the configured chat id is from the person named
by `BOARD_NOTIFICATION_HUMAN`, or from the only person under `humans:`. An email is accepted
only as a reply that carries the single-use token of a notification the coordinator sent, from
an allowed sender. Email cannot start a thread, because a From address can be forged.

### D8: Delivery inside a Claude Code session

Registration and the Stop report stay in the scripts that do them today. One new script,
`board_hook.py`, does delivery, and reports status for the two events no hook covers yet.

| Event | Script | Status reported | Delivery |
|-------|--------|-----------------|----------|
| SessionStart | `register_agent.py`, then `board_hook.py` | `session_start` (by registering) | Prints queued messages to standard output, which Claude Code adds to context |
| UserPromptSubmit | `board_hook.py` | `prompt` | Same |
| PostToolUse | `board_hook.py` | `tick`, at most once per 30 seconds per session | Returns `hookSpecificOutput.additionalContext`, which reaches the model mid-turn |
| Stop | `report_status.py`, and `board_hook.py` | `stop` (by `report_status.py`) | If an `instruction` is queued, returns `{"decision": "block", "reason": <framed text>}` so the turn continues. Notes are left queued. |
| SubagentStop | `report_status.py --subagent` | `subagent_stop` on the parent's row | None |
| SessionEnd | `deregister_agent.py` | `end` | None |

`report_status.py`, `register_agent.py` and `deregister_agent.py` start sending the session id
from `session_scope.py`, so a report no longer touches the other sessions of the same agent
identity. At UserPromptSubmit and PostToolUse the hook fetches the inbox only when the status
response's `inbox_count` is above zero. At SessionStart and Stop it asks for the inbox directly.

- The Stop hook asks for a continuation at most three times in a row for one session
  (`BOARD_MAX_STOP_CONTINUATIONS`), tracked in a local state file and reset by a
  UserPromptSubmit. Claude Code's own documented limit is eight.
- The throttle for PostToolUse is a timestamp in the same local state file. When the throttle
  suppresses a call, the hook exits immediately without touching the network.
- **Framing.** Each message is printed with its id, sender, kind and time. A note is prefixed
  with a sentence saying it is information from another session, that it is not an instruction,
  and that it does not change the task. An instruction is prefixed with the person's name.
- **Size.** One batch stays under 8,000 characters, below Claude Code's 10,000-character limit
  for injected text. Messages that do not fit stay queued and the batch ends with a count and a
  pointer to `check_inbox`.
- **Receipt.** After printing, the hook posts a delivered receipt for exactly the ids it
  printed.
- **Fail open.** Every network call has a 2-second timeout. Any error, timeout or non-2xx
  response makes the hook exit 0 with no output. The hook is registered with a 5-second timeout
  in `.claude/settings.json` so a hung process cannot hold a turn.
- Stage resolution (D3) is one function in a new module `board_status.py` beside
  `session_scope.py`. `board_hook.py` and `report_status.py` both call it.

### D9: Delivery inside a Codex session

Codex sessions register at SessionStart and report at Stop through the hooks they already run,
so they appear on the board with a handle, project, effort and stage.

They register with `delivery_mode: tool`. Messages reach them when the agent calls
`check_inbox`, which the registration output tells it to do at the start of a turn. The tool
reads the inbox and posts the receipt in one call: the tool result is the delivery, so the
messages it returns are marked `delivered`. (`GET /messages/inbox` on its own marks nothing;
hooks post their receipt after printing.) The board shows such a session as tool-delivered, so
a sender knows delivery depends on the agent looking.

A task in this change reads the Codex hooks reference from an environment that can reach it.
If Codex hooks can add text to the session, the task records the evidence, switches Codex to
`delivery_mode: hook` for the events that support it, and updates this section. If they cannot,
nothing changes.

**Verification result (task 3.1, 2026-12-19): verified, and hook output does reach the model.**
Source: the vendor's hooks reference at `https://learn.chatgpt.com/docs/hooks`
(`https://developers.openai.com/codex/hooks` redirects there), read on 2026-12-19.

What the page states:

- **Events.** `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PermissionRequest`,
  `PostToolUse`, `PreCompact`, `PostCompact`, `PreModelRequest`, `PostModelRequest`, `Stop`,
  `SubagentStart`, `SubagentStop`, `Interrupt` and `SessionEnd`.
- **Configuration.** `hooks.json` in `/etc/codex/`, in `$CODEX_HOME` (default `~/.codex/`) and
  in a trusted project's `.codex/`, or a `[hooks]` table in `config.toml`. Each event holds
  matcher groups, and each group holds a `hooks` list of `command` handlers with a `timeout` in
  seconds.
- **Input.** One JSON object on standard input with `session_id`, `transcript_path`, `cwd`,
  `hook_event_name` and `model`; turn-scoped events add `turn_id`. A subagent's hooks carry the
  parent's `session_id`.
- **Output that reaches the model.**

| Event | What reaches the model |
|-------|------------------------|
| `SessionStart`, `UserPromptSubmit` | Plain standard output, or `hookSpecificOutput.additionalContext`, added as developer context |
| `PostToolUse` | Only JSON `hookSpecificOutput.additionalContext`; plain output is ignored |
| `Stop`, `SubagentStop` | `{"decision": "block", "reason": ...}` continues the turn with the reason as the next prompt. Output must be JSON or empty; plain text is invalid |
| `SessionEnd` | Nothing. It is advisory, with a 1 second default and 3 second maximum timeout |

- **Limits.** Each model-visible hook message is capped at about 2,500 tokens by default; the
  rest is written to a file and the model sees a head-and-tail preview. A handler's
  `additionalContextLimit` changes the cap.
- **Trust.** A hook that is not centrally managed does not run until the person has reviewed
  and trusted it (the `/hooks` command). A changed hook is skipped until it is trusted again.

This matches the Claude Code contract of D8 in shape: the same event names, the same
`additionalContext` field and the same stop continuation. Hook delivery in a Codex session is
therefore possible.

**Decision: Codex stays on `delivery_mode: tool` in this change.** This departs from the
paragraph above, which expected the task to make the switch once the evidence was in. The
documentation satisfies the condition, but the switch is more than a flag, and task 3.1 covers
this file only. It needs four things this change does not contain:

1. Codex entries for `board_hook.py` in `.codex/hooks.json`, in the matcher-group shape above,
   and copies of `board_hook.py` and `board_status.py` where those entries point. The existing
   file lists handlers directly under each event, without matcher groups; whether Codex still
   loads that older form was not checked.
2. `board_hook.py` checked against the stricter output rules: JSON only on `Stop`, and JSON
   `additionalContext` rather than plain text on `PostToolUse`.
3. A batch that fits the cap. D8 prints up to 8,000 characters; the Codex default of about
   2,500 tokens can be smaller, so either the batch shrinks for Codex or the handler sets
   `additionalContextLimit`.
4. The person trusting the new hooks. Until they do, the hooks do not run and no message
   arrives. A session registered as `hook` would then look reachable on the board while
   receiving nothing, which is the silent drop this section exists to prevent. Registration
   would have to report `hook` only once a board hook has actually run.

These four form the follow-up "Codex hook delivery". Until it lands, Codex sessions register
and report through the hooks they already run, and receive messages through `check_inbox`.

### D10: Loop protection

Three independent limits.

1. **A note never causes a turn.** Notes are delivered at SessionStart, UserPromptSubmit and
   PostToolUse, all of which happen only because a person or the agent's existing work caused
   them. A note is never a reason to block a Stop. Two agents exchanging notes therefore cannot
   keep each other running.
2. **Thread hop cap.** `agent_hops` counts consecutive agent-authored messages in a thread
   since the last message from a person. When a post would exceed `BOARD_MAX_AGENT_HOPS`
   (default 3), its deliveries to sessions are created `held` with reason `hop_limit`. A
   person's message in the thread resets the count. A person can release a held message.
   Deliveries to people are never held.
3. **Sender rate.** More than `BOARD_RATE_LIMIT_COUNT` posts (default 20) from one session in
   `BOARD_RATE_LIMIT_WINDOW_SECONDS` (default 600) is refused with status 429. People are not
   rate limited.

### D11: Reading status and events

- `GET /status/agents` returns `{generated_at, projects: [{project, efforts: [{change_id,
  sessions: [...]}]}]}`. It requires a coordinator key. It returns live sessions and sessions
  that ended in the last 24 hours.
- The path is not new to the specification. The main `agent-coordinator` spec already names
  `GET /status/agents` as the listing that exposes `phase_archetype`, and
  `openspec/contracts/agent-coordinator/openapi/status.yaml` contracts it, but the app never
  served it: `agent-coordinator/tests/openapi_contract_drift_baseline.yaml` lists it as
  "contracted but not served". This change serves it, so each session entry also carries
  `phase_archetype`, the baseline entry is removed, and the contract gains the response
  schema and the key requirement. A second path beside it would have left that gap open.
- The web app polls it every 5 seconds. Server-sent events are not used: the existing SSE token
  binds a list of change ids, and the board is not scoped to a change. Polling meets the
  10-second target and adds no event plumbing.
- A new event bus channel, `coordinator_message`, carries `message_id`, `thread_id`, recipient
  ids and the event type. It never carries a body. Its consumers are the notifier (D12) and
  nothing else in this change.

### D12: Telegram and email

- At startup the coordinator registers each channel named in `NOTIFICATION_CHANNELS` with the
  notifier. Today that variable starts the digest loop and registers nothing.
- The notifier subscribes to `coordinator_message` and sends for three events: a delivery to a
  person, a held message, and a session whose `needs_human` turned true. It loads the body from
  the store when it builds the notification.
- Telegram inbound is a long poll of `getUpdates`, so no public URL is needed. Only updates
  from the configured chat id are read. A reply to a notification answers that message; a line
  that starts with `@handle` starts a new one.
- Email inbound extends the existing reply relay: a reply to a board notification posts a
  message in that thread.
- The `guidance` reply kind is unchanged when the reply has no recipient.
- Everything in this decision is off unless a channel is configured.

### D13: Layout, flag and authorization

- `src/messaging.py` holds the service (resolution, stamping, limits, store). `src/messaging_api.py`
  holds the routes and is installed from `coordination_api.py` with one call, the way
  `install_review_routes` is. `coordination_mcp.py` gains three thin tools. This keeps the edits
  to the two files that many active changes also touch to a few lines each.
- `COORDINATOR_MESSAGING_ENABLED` (default off) gates every messaging route and tool. With it
  off, routes answer 404 with `messaging_disabled` and tools return the same error. Session
  status (D1 to D4) is not behind the flag.
- A `messaging` capability is added to the policy engine with operations `send_message`,
  `read_messages` and `release_message`, to the Cedar schema and default policies, and to
  `help_service.py`. `release_message` is allowed only to a request carrying a board key.
- The bridge gains `try_send_message`, `try_check_inbox`, `try_ack_message` and a `CAN_MESSAGE`
  flag, following the existing envelope: helpers never raise.
- The new `coordination-cli agents`, `msg` and `board-key` subcommands live in
  `src/board_cli.py` and are registered from `coordination_cli.py` with one call. Unlike the
  existing subcommands, which call the service layer and therefore need database access,
  `agents` and `msg` call the coordinator over HTTP using `COORDINATION_API_URL` and
  `COORDINATION_API_KEY`. Two reasons: a person's terminal is usually not on the database
  host, and the check that turns a board key into a person happens at the HTTP boundary.
  `board-key new` is local: it generates a key and prints the digest, and touches neither the
  database nor the network.

### Fitness Functions

| NFR (from proposal.md) | Verifying check | Status |
|------------------------|-----------------|--------|
| Status report to row visible, p95 ≤ 10 s | the hermetic suite `apps/kanban-viz/src/__tests__/e2e.integration.test.tsx`: post a status report to the local coordinator, assert the Agents view shows the row within two refreshes | new |
| `GET /status/agents` p95 < 200 ms at 50 sessions | `agent-coordinator/tests/integration/postgres/test_session_board_postgres.py` (timed read at 50 sessions) | new |
| Hook adds p95 < 500 ms, hard timeout 2 s | `skills/tests/session-bootstrap/test_board_hook.py` with a delayed stub server | new |
| 0 turns blocked when the coordinator is unreachable | same file, refused-connection case | new |
| Exactly 1 row for N retries of one post | `agent-coordinator/tests/integration/postgres/test_message_board_postgres.py` | new |
| 0 messages lost on a crash between fetch and receipt | same file | new |
| 0 routes return a body without a coordinator key | `agent-coordinator/tests/test_messaging_api.py`, parametrized over the router's routes | new |
| 0 body bytes in `pg_notify` payloads | `agent-coordinator/tests/test_messaging.py` on the emitted event | new |
| 0 agent-authored instructions | same file, sender and recipient matrix | new |
| 0 vendor credentials read or stored | review at validation; no entry added under `vendor_credentials` | new (review) |
| ≤ 3 consecutive agent messages delivered per thread | `agent-coordinator/tests/test_messaging.py` | new |
| 100% of instruction deliveries audited | `agent-coordinator/tests/integration/postgres/test_message_board_postgres.py` | new |
| 0 prompts, gates or PR checkpoints added in solo mode | `skills/tests/multiplayer-collaboration/test_multiplayer_guide.py` | existing, extended |
| Old `/status/report` payload still accepted | `agent-coordinator/tests/test_status_report_board.py` | new |
| 0 stale sessions shown as working | `agent-coordinator/tests/test_board_state.py` | new |

## Alternatives Considered

The three approaches are compared in proposal.md. Alternatives to individual decisions:

| Decision | Alternative | Why not |
|----------|-------------|---------|
| D1 | A new `/board/register` endpoint | A second registration path with its own policy check, for no gain |
| D2 | Use the harness session id as the handle | 36 characters; nobody types it after `@` |
| D2 | Handle derived from the worktree or branch | Two sessions in one checkout would collide, and a session with no change has neither |
| D3 | A separate `session_status` table | One row per session either way; a join on every read and a second lifecycle to keep in step |
| D3 | Have skills report their own phase | Needs an edit to every orchestrator skill and still misses sessions that run none |
| D5 | Position cursor per inbox | Loses a message when posts commit out of sequence order |
| D5 | Reuse the handoff or memory tables | Compared as Approach 3 in the proposal |
| D6 | Any `@name` in the body is a recipient | Pasted code (`@pytest.fixture`, `@app.get`) would reject posts or address a session by accident |
| D7 | Treat the web app's API key as the person | Every agent holds the same key, so every agent could issue instructions |
| D7 | Per-person login (OAuth) | Correct long term; far larger than this change and listed as out of scope |
| D8 | Deliver notes at Stop as well | Lets two agents keep each other running |
| D8 | A background process per session that long-polls the coordinator | A second process to supervise per terminal; hooks already run at the moments that matter |
| D9 | Assume Codex hooks behave like Claude Code's | Unverified; a wrong guess would silently drop messages |
| D11 | Server-sent events for the Agents tab | The SSE token is bound to change ids; polling meets the target |

## Risks / Trade-offs

| Risk | Likelihood | Effect | Mitigation |
|------|-----------|--------|------------|
| An agent running as the person's OS user reads the board key file and posts as the person | Low | Its text is delivered as an instruction | Key is kept outside every repository and out of the environment; file mode is checked; every post made with a board key is audited with its source, so it is visible afterwards. This is not prevented. Per-person login is the real fix and is out of scope. |
| All agents share one coordinator key, so any agent can read any session's inbox and any thread | Certain in the default setup | Message bodies are visible to every agent on the coordinator | Stated in the docs: the board is not a private channel. Do not put secrets in a message. Per-agent keys already narrow this where they are configured. |
| A note steers an agent despite its framing | Medium | An agent acts on another agent's suggestion as if it were its task | Framing sentence on every note; notes never extend a turn; hop cap; the person sees every thread. Not eliminated: a note is text in the context. |
| A message body carries a prompt injection from outside (pasted web content) | Low | Same as above, with a person's authority if they pasted it | A person's instruction is by definition trusted; the composer shows the full text before sending. |
| Codex hook contract is not what D9's follow-up task expects | Medium | Codex stays tool-delivered | That is the designed fallback, and the board labels it. |
| Session id changes on resume in some harness | Medium | A resumed session gets a new row and a new handle; messages queued for the old handle expire | Old row goes stale and is shown as such; the sender sees `undeliverable` after expiry. The hook contract does not document id stability, so this is accepted. |
| PostToolUse hook adds latency to every tool call | Low | Slower turns | Throttle exits before any network call; one call per 30 seconds otherwise; 2-second cap |
| Two changes edit `coordination_api.py` and `coordination_mcp.py` concurrently | High | Merge conflicts | Routes live in a new module; one work package owns both edits and both lock keys |
| The stage derived from artifacts is wrong (for example a hand-edited `tasks.md`) | Medium | The board shows a misleading stage | Shown as derived with its source; `loop-state.json` wins when present |
| Telegram or email delivers a notification to the wrong person | Low | A message body reaches someone unintended | One configured chat id and address; channels off by default |

## Migration Plan

**Order of rollout**

1. Migration `047_agent_session_board.sql` (additive: nullable session columns, one replaced
   function) and migration `048_agent_messages.sql` (two new tables). They are separate files so
   the status view can be built, reviewed and shipped before messaging.
2. Coordinator with status persistence and `GET /status/agents`. Flag off.
3. Hooks. Sessions begin to register and appear. The Agents tab and `coordination-cli agents`
   are usable from here.
4. Configure a board key. Turn `COORDINATOR_MESSAGING_ENABLED` on.
5. Optionally configure a notification channel.

Each step works without the next. A coordinator at step 2 with old hooks behaves as it does
today. Hooks at step 3 against a coordinator that is not yet at step 2 get no handle and no
`inbox_count`; they treat any missing field or non-2xx response as "no board" and exit 0.

**Rollback**

- Messaging: turn the flag off. Stored messages remain and are not delivered.
- Hooks: remove the `board_hook.py` entries from `.claude/settings.json`; revert
  `register_agent.py`.
- Schema: this repository keeps no down migrations. Both migrations are additive, and with the
  flag off and the hooks removed nothing reads the new columns or tables, so the first two
  rollbacks need no schema change. If the schema must be reverted, it is done with a new
  forward migration; the header comment of each migration records the statements that undo it
  (drop the two tables; drop the added columns and restore the five-argument function).

## Sequences

**A person instructs a working agent**

```
person            web app            coordinator             board_hook (claude-2)        claude-2
  | type "@claude-2 rebase first"       |                          |                         |
  |---------------->| POST /messages    |                          |                         |
  |                 |  + X-Board-Key    |                          |                         |
  |                 |------------------>| resolve @claude-2        |                         |
  |                 |                   | stamp: instruction       |                         |
  |                 |                   | store, state=queued      |                         |
  |                 |<------------------| 201 {id, deliveries}     |                         |
  |                 |                   |                          |<-- PostToolUse ---------|
  |                 |                   |<-- POST /status/report --|                         |
  |                 |                   |--- {inbox_count: 1} ---->|                         |
  |                 |                   |<-- GET /messages/inbox --|                         |
  |                 |                   |--- [message] ----------->|                         |
  |                 |                   |                          |-- additionalContext --->|
  |                 |                   |<-- POST /messages/delivered                        |
  |                 |                   | state=delivered, audit   |                         |
  |                 | poll thread: delivered                       |                         |
```

**An agent leaves a note for another agent**

```
claude-1                 coordinator                    board_hook (claude-2)
  | send_message("@claude-2 schema moved to 047")            |
  |------------------------>| sender is a session -> note    |
  |                         | hops=1, state=queued           |
  |                         |                                |<-- Stop (claude-2)
  |                         |<-- GET inbox ------------------|
  |                         |--- [note] -------------------->|  a note at Stop is not printed;
  |                         |                                |  the turn ends normally
  |                         |                                |<-- UserPromptSubmit (later)
  |                         |--- [note] -------------------->|  printed with the note framing
  |                         |<-- delivered receipt ----------|
```
