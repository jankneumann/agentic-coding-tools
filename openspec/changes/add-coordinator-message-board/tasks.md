# Tasks: add-coordinator-message-board

Sizes are S or M; nothing is larger. In each phase the tests are written before the code they
cover. Scenario references are `<capability>.<n>`: the nth `#### Scenario:` in that capability's
delta file, counted in file order. Design references are `D1` to `D13` in `design.md`.

Phases 2, 3, 5 and 7 depend only on phase 1 and can run at the same time. Phases 2, 4, 6 and 8
run in that order, because each one edits coordinator files the one before it edited.

## Phase 1 — Contracts (wp-contracts)

- [x] 1.1 (S) Validate the change contracts: `contracts/openapi/v1.yaml` parses as OpenAPI 3.1, `contracts/db/schema.sql` applies to a database that already holds migrations 001 to 046, and `contracts/events/coordinator_message.schema.json` is a valid JSON Schema whose properties include no message body
  **Contracts**: contracts/openapi/v1.yaml, contracts/db/schema.sql, contracts/events/coordinator_message.schema.json
  **Design decisions**: D1, D3, D5, D11
  **Dependencies**: None
  **Files**: openspec/changes/add-coordinator-message-board/contracts/openapi/v1.yaml, openspec/changes/add-coordinator-message-board/contracts/db/schema.sql, openspec/changes/add-coordinator-message-board/contracts/events/coordinator_message.schema.json, openspec/changes/add-coordinator-message-board/contracts/README.md
- [x] Checkpoint: all three contract files validate; later phases read them and do not edit them

## Phase 2 — Session status and handles (wp-session-status)

- [ ] 2.1 (M) Write Postgres tests that register a session through `DiscoveryService.register` and check the result on the current schema (this fails before migration 047, because the service passes `p_delegated_from` to a function that does not take it), then cover handle assignment: lowest free number, two concurrent registrations, requested handle in use, requested handle equal to a human id or agent name, and re-registration
  **Spec scenarios**: agent-coordinator.1, agent-coordinator.2, agent-coordinator.3, agent-coordinator.4, agent-coordinator.5, agent-coordinator.12, agent-coordinator.13, agent-coordinator.14, agent-coordinator.15, agent-coordinator.16, agent-identity.8, agent-identity.9
  **Contracts**: contracts/db/schema.sql
  **Design decisions**: D1, D2
  **Dependencies**: 1.1
  **Files**: agent-coordinator/tests/integration/postgres/test_session_board_postgres.py, agent-coordinator/tests/test_discovery.py
- [ ] 2.2 (M) Add migration `047_agent_session_board.sql` (board columns on `agent_sessions`, the partial unique index on live handles, `register_agent_session` dropped and recreated with `p_delegated_from` and the board fields, undo statements in the header comment); return `handle` from `DiscoveryService.register`; add the optional board fields to `DiscoveryRegisterRequest` and `handle` to its response; update the canonical discovery contract
  **Contracts**: contracts/db/schema.sql, contracts/openapi/v1.yaml
  **Design decisions**: D1, D2, D3
  **Dependencies**: 2.1
  **Files**: agent-coordinator/database/migrations/047_agent_session_board.sql, agent-coordinator/src/discovery.py, agent-coordinator/src/coordination_api.py, openspec/contracts/agent-coordinator/openapi/discovery.yaml
- [ ] Checkpoint: registration succeeds against Postgres and returns a handle; `test_fresh_database_migration.py` passes with 047 applied
- [ ] 2.3 (S) Write tests for status persistence on `POST /status/report`: a report with a session id stores the stage on that session only, a sibling session under the same agent id is unchanged, a report without a session id behaves as it does today, a session id that belongs to another identity is refused, and a report whose event is `end` sets the end time and frees the handle
  **Spec scenarios**: agent-coordinator.10, agent-coordinator.17, agent-coordinator.18, agent-coordinator.19, agent-coordinator.20
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D3
  **Dependencies**: 2.2
  **Files**: agent-coordinator/tests/test_status_report_board.py
- [ ] 2.4 (M) Add the optional `session_id` and board fields to `StatusReportRequest`; update only the named session row; set `ended_at` on an `end` event; return `inbox_count` (0 until phase 4 supplies the count); update the canonical status contract for `POST /status/report`
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D3
  **Dependencies**: 2.3
  **Files**: agent-coordinator/src/coordination_api.py, agent-coordinator/src/discovery.py, openspec/contracts/agent-coordinator/openapi/status.yaml
- [ ] 2.5 (S) Write tests for the derived session state (ended, stale, working, waiting, with both thresholds) and for `GET /status/agents`: grouping by project and change, a session with no change id, a mid-turn session that stopped reporting, a session at rest, and a request with no key
  **Spec scenarios**: agent-coordinator.25, agent-coordinator.26, agent-coordinator.27, agent-coordinator.28, agent-coordinator.29
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D4, D11
  **Dependencies**: 2.2
  **Files**: agent-coordinator/tests/test_board_state.py, agent-coordinator/tests/test_status_agents_api.py
- [ ] 2.6 (M) Implement `src/session_board.py` (state derivation and the grouped read) and serve `GET /status/agents` with the coordinator key required and `phase_archetype` in each session entry; add `BOARD_STALE_WORKING_SECONDS` and `BOARD_STALE_WAITING_SECONDS`; give the canonical status contract the response schema and key requirement; remove `GET /status/agents` from the contract drift baseline
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D4, D11
  **Dependencies**: 2.4, 2.5
  **Files**: agent-coordinator/src/session_board.py, agent-coordinator/src/coordination_api.py, agent-coordinator/src/config.py, openspec/contracts/agent-coordinator/openapi/status.yaml, agent-coordinator/tests/openapi_contract_drift_baseline.yaml
- [ ] Checkpoint: `test_openapi_contract_verification.py` passes with the baseline entry gone; a registered session appears in `GET /status/agents`
- [ ] 2.7 (S) Write tests for `coordination-cli agents`: one row per session with handle, project, change, stage and age from a stubbed HTTP response; `--watch` redraws; an unreachable coordinator gives a non-zero exit and a one-line message
  **Spec scenarios**: agent-coordinator.41
  **Design decisions**: D13
  **Dependencies**: 2.5
  **Files**: agent-coordinator/tests/test_board_cli.py
- [ ] 2.8 (S) Add `src/board_cli.py` with the `agents [--watch]` subcommand, which calls the coordinator over HTTP, and register it from `coordination_cli.py` with one call
  **Design decisions**: D13
  **Dependencies**: 2.6, 2.7
  **Files**: agent-coordinator/src/board_cli.py, agent-coordinator/src/coordination_cli.py
- [ ] 2.9 (S) Add a timed Postgres test: with 50 live sessions, the 95th percentile of 40 reads of `GET /status/agents` is under 200 ms
  **Spec scenarios**: agent-coordinator.25
  **Design decisions**: D11
  **Dependencies**: 2.6
  **Files**: agent-coordinator/tests/integration/postgres/test_session_board_postgres.py
- [ ] Checkpoint: the status view works from the terminal with messaging still off

## Phase 3 — Hooks (wp-hooks)

- [ ] 3.1 (S) Verify the Codex hooks reference from the vendor's published documentation: which events exist and whether a hook's output reaches the model. Record the answer, its source and the date in `design.md` D9. Sessions keep `delivery_mode: tool` unless the documentation states that hook output reaches the model
  **Spec scenarios**: agent-coordinator.38
  **Design decisions**: D9
  **Dependencies**: None
  **Files**: openspec/changes/add-coordinator-message-board/design.md
- [ ] 3.2 (S) Write tests for stage resolution in `board_status.py`: from the loop state file, from artifacts (planning, implementing with task counts, validating), none on a branch with no change, and an unreadable loop state file
  **Spec scenarios**: agent-coordinator.21, agent-coordinator.22, agent-coordinator.23, agent-coordinator.24
  **Design decisions**: D3, D8
  **Dependencies**: None
  **Files**: skills/tests/session-bootstrap/test_board_status.py
- [ ] 3.3 (S) Implement `board_status.py` beside `session_scope.py`: project, change id, stage, stage source and task counts, with no network call
  **Design decisions**: D3, D8
  **Dependencies**: 3.2
  **Files**: skills/session-bootstrap/scripts/hooks/board_status.py
- [ ] 3.4 (M) Write tests for `board_hook.py` against a local stub server: delivery and receipt on prompt submit, a stop that continues for a queued instruction, a note that does not continue a stop, the limit on consecutive stop continuations, the framing of a note, a batch cut below 8,000 characters, a tool-mode session, one tick per 30 seconds with no network call when throttled, and exit 0 with no output when the server does not answer in two seconds
  **Spec scenarios**: agent-coordinator.11, agent-coordinator.30, agent-coordinator.31, agent-coordinator.32, agent-coordinator.33, agent-coordinator.34, agent-coordinator.35, agent-coordinator.36, agent-coordinator.37, agent-coordinator.38
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D8, D9
  **Dependencies**: 1.1, 3.3
  **Files**: skills/tests/session-bootstrap/test_board_hook.py
- [ ] 3.5 (M) Implement `board_hook.py`: one status report per event, inbox read, output in the form each event accepts, receipt for exactly the printed ids, local throttle and stop-continuation state, two-second network timeout, exit 0 on every error
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D8
  **Dependencies**: 3.4
  **Files**: skills/session-bootstrap/scripts/hooks/board_hook.py
- [ ] Checkpoint: both new hook modules pass their tests with no coordinator running
- [ ] 3.6 (S) Write tests for the changed lifecycle scripts: registration sends the session id, project, change id and stage and prints the handle; the stop report carries the session id; the sub-agent stop report refreshes the parent and registers nothing; the session end report carries event `end`; the existing lock release and handoff behaviour is unchanged
  **Spec scenarios**: agent-coordinator.6, agent-coordinator.7, agent-coordinator.8, agent-coordinator.9, agent-coordinator.10
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D2, D8
  **Dependencies**: 3.3
  **Files**: skills/tests/session-bootstrap/test_lifecycle_board_fields.py, agent-coordinator/tests/test_deregister_agent.py, agent-coordinator/tests/test_install_hooks.py
- [ ] 3.7 (M) Change `register_agent.py`, `report_status.py` and `deregister_agent.py` in both hook trees; add the `board_hook.py` entries to `.claude/settings.json` (SessionStart, UserPromptSubmit, PostToolUse, Stop) with a five-second timeout; add the registration and report fields to `.codex/hooks.json` commands; teach `install_hooks.py` the new entries
  **Design decisions**: D8, D9
  **Dependencies**: 3.5, 3.6
  **Files**: skills/session-bootstrap/scripts/hooks/register_agent.py, skills/session-bootstrap/scripts/hooks/report_status.py, skills/session-bootstrap/scripts/hooks/deregister_agent.py, agent-coordinator/scripts/register_agent.py, agent-coordinator/scripts/report_status.py, agent-coordinator/scripts/deregister_agent.py, agent-coordinator/scripts/install_hooks.py, .claude/settings.json, .codex/hooks.json
- [ ] Checkpoint: with the coordinator stopped, a session starts, runs a prompt and stops with no added delay and no hook error

## Phase 4 — Messaging (wp-messaging-core)

- [ ] 4.1 (M) Write service tests for posting: one message and one delivery per recipient, a retried post with the same request id, a body over the limit, leading mentions, a later mention that addresses nobody, an unknown mention with the nearest handles, a reply with no mention, no recipient at all, and the kind stamped for a person's own session, for an agent sender, for a client-supplied kind and for a coordinator with several people
  **Spec scenarios**: coordinator-messaging.1, coordinator-messaging.2, coordinator-messaging.3, coordinator-messaging.5, coordinator-messaging.6, coordinator-messaging.7, coordinator-messaging.8, coordinator-messaging.9, coordinator-messaging.10, coordinator-messaging.11, coordinator-messaging.12, coordinator-messaging.13
  **Contracts**: contracts/db/schema.sql, contracts/openapi/v1.yaml
  **Design decisions**: D5, D6, D7
  **Dependencies**: 2.6
  **Files**: agent-coordinator/tests/test_messaging.py
- [ ] 4.2 (M) Add migration `048_agent_messages.sql` (both tables, the idempotency constraint, the inbox index, undo statements in the header comment) and the posting half of `src/messaging.py`: mention parsing, recipient resolution, kind stamping, idempotent insert, audit entry
  **Contracts**: contracts/db/schema.sql
  **Design decisions**: D5, D6, D7, D13
  **Dependencies**: 4.1
  **Files**: agent-coordinator/database/migrations/048_agent_messages.sql, agent-coordinator/src/messaging.py
- [ ] 4.3 (M) Write service tests for reading and limits: queued deliveries oldest first, a receipt, redelivery when no receipt arrives, a reply that acknowledges, the hop limit, a person's message resetting the hop count, release, the sender rate limit, expiry of an old queued delivery and of an acknowledged one, the audit entries, and events that carry ids and no body
  **Spec scenarios**: coordinator-messaging.14, coordinator-messaging.15, coordinator-messaging.16, coordinator-messaging.18, coordinator-messaging.19, coordinator-messaging.20, coordinator-messaging.21, coordinator-messaging.23, coordinator-messaging.24, coordinator-messaging.25, coordinator-messaging.26, coordinator-messaging.27, coordinator-messaging.28, coordinator-messaging.29
  **Contracts**: contracts/db/schema.sql, contracts/events/coordinator_message.schema.json
  **Design decisions**: D5, D10, D11
  **Dependencies**: 4.2
  **Files**: agent-coordinator/tests/test_messaging.py, agent-coordinator/tests/test_watchdog.py
- [ ] 4.4 (M) Implement the rest of `src/messaging.py` (inbox, receipt, acknowledge, hold and release, rate limit, thread read) with the `coordinator_message` event, add the expiry check to the watchdog, and add the `BOARD_*` settings and `COORDINATOR_MESSAGING_ENABLED` to configuration
  **Contracts**: contracts/events/coordinator_message.schema.json
  **Design decisions**: D5, D10, D11, D13
  **Dependencies**: 4.3
  **Files**: agent-coordinator/src/messaging.py, agent-coordinator/src/watchdog.py, agent-coordinator/src/event_bus.py, agent-coordinator/src/config.py
- [ ] Checkpoint: the service tests pass against the in-memory database double; nothing is reachable over HTTP yet
- [ ] 4.5 (S) Write tests for the board key: a valid key identifies its person, an unknown key is refused and not treated as an agent post, a board key with no coordinator key is refused, a board key on a route outside messaging changes nothing, a configured key for an unknown person stops startup, and no generated agent environment contains a board key or its digest
  **Spec scenarios**: agent-identity.1, agent-identity.2, agent-identity.3, agent-identity.4, agent-identity.5, agent-identity.7
  **Design decisions**: D7
  **Dependencies**: 4.2
  **Files**: agent-coordinator/tests/test_board_key.py, agent-coordinator/tests/test_human_principals.py
- [ ] 4.6 (S) Parse and check `COORDINATION_BOARD_KEYS` at startup and add the constant-time board key lookup used by the messaging routes
  **Design decisions**: D7
  **Dependencies**: 4.5
  **Files**: agent-coordinator/src/agents_config.py, agent-coordinator/src/config.py
- [ ] 4.7 (M) Write route tests: no coordinator key, the feature flag off, a policy denial, an agent post naming another identity's session, an inbox read for another identity's session, release without a board key, the thread and session filters, and the status report returning the queued count
  **Spec scenarios**: coordinator-messaging.4, coordinator-messaging.17, coordinator-messaging.22, coordinator-messaging.30, coordinator-messaging.31, coordinator-messaging.32, coordinator-messaging.33, coordinator-messaging.34
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D7, D13
  **Dependencies**: 4.4, 4.6
  **Files**: agent-coordinator/tests/test_messaging_api.py, agent-coordinator/tests/test_cedar_policy_engine.py, agent-coordinator/tests/test_help_service.py
- [ ] 4.8 (M) Add `src/messaging_api.py` with the seven message routes behind the flag and install it from `coordination_api.py` with one call; add the `messaging` operations to the policy engine, the Cedar policies and schema, and the help service; supply the real `inbox_count`; add `messages.yaml` to the canonical contracts
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D7, D13
  **Dependencies**: 4.7
  **Files**: agent-coordinator/src/messaging_api.py, agent-coordinator/src/coordination_api.py, agent-coordinator/src/policy_engine.py, agent-coordinator/cedar/default_policies.cedar, agent-coordinator/cedar/schema.cedarschema, agent-coordinator/src/help_service.py, openspec/contracts/agent-coordinator/openapi/messages.yaml
- [ ] Checkpoint: `test_openapi_contract_verification.py` passes with no new baseline entry; with the flag off every message route answers 404 `messaging_disabled`
- [ ] 4.9 (S) Write tests for the MCP tools: `send_message` from an agent is stored as a note, `check_inbox` returns queued deliveries and marks them delivered in the same call, and `ack_message` acknowledges
  **Spec scenarios**: agent-coordinator.39, agent-coordinator.40
  **Design decisions**: D9, D13
  **Dependencies**: 4.4
  **Files**: agent-coordinator/tests/test_messaging_mcp.py
- [ ] 4.10 (S) Add the `send_message`, `check_inbox` and `ack_message` tools to the MCP server
  **Design decisions**: D9, D13
  **Dependencies**: 4.8, 4.9
  **Files**: agent-coordinator/src/coordination_mcp.py
- [ ] 4.11 (S) Write tests for the message commands: `msg send` with no board key file fails and sends nothing, a key file with mode 0644 is refused, a board key in an environment variable is ignored, `msg inbox` and `msg reply` call the right routes, and `board-key new` prints the key once and the digest line to configure
  **Spec scenarios**: agent-coordinator.42, agent-identity.6
  **Design decisions**: D7, D13
  **Dependencies**: 2.8
  **Files**: agent-coordinator/tests/test_board_cli.py
- [ ] 4.12 (S) Add `msg send`, `msg inbox`, `msg reply` and `board-key new` to `src/board_cli.py`
  **Design decisions**: D7, D13
  **Dependencies**: 4.8, 4.11
  **Files**: agent-coordinator/src/board_cli.py
- [ ] 4.13 (S) Add Postgres tests for messages: two concurrent posts with one request id store one message, every post, delivery and release leaves an audit row, and a fresh database takes migration 048
  **Spec scenarios**: coordinator-messaging.2, coordinator-messaging.26
  **Contracts**: contracts/db/schema.sql
  **Design decisions**: D5
  **Dependencies**: 4.8
  **Files**: agent-coordinator/tests/integration/postgres/test_message_board_postgres.py
- [ ] Checkpoint: a person can send to a handle from the terminal and the session's next inbox read returns it

## Phase 5 — Web app (wp-kanban)

- [ ] 5.1 (S) Write component tests for the Agents view: rows grouped by project and change, sessions that need a person listed first, the last data kept with a notice when a refresh fails, and the empty state
  **Spec scenarios**: coordinator-kanban-viz.1, coordinator-kanban-viz.2, coordinator-kanban-viz.3, coordinator-kanban-viz.4
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D4, D11
  **Dependencies**: 1.1
  **Files**: apps/kanban-viz/src/__tests__/AgentsView.test.tsx, apps/kanban-viz/src/__tests__/useAgentStatus.test.tsx
- [ ] 5.2 (M) Add the Agents view, a `useAgentStatus` hook that polls every five seconds while the view is visible, the response types, and the tab in the app shell
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D11
  **Dependencies**: 5.1
  **Files**: apps/kanban-viz/src/components/AgentsView.tsx, apps/kanban-viz/src/hooks/useAgentStatus.ts, apps/kanban-viz/src/lib/coordinator-types.ts, apps/kanban-viz/src/App.tsx
- [ ] 5.3 (S) Write component tests for the composer and thread: sending to a handle, delivery state updating, an unknown mention showing the suggested handles, no board key disabling the composer, messaging disabled hiding it, and the board key header sent only on message posts and releases
  **Spec scenarios**: coordinator-kanban-viz.5, coordinator-kanban-viz.6, coordinator-kanban-viz.7, coordinator-kanban-viz.8, coordinator-kanban-viz.9, coordinator-kanban-viz.10, coordinator-kanban-viz.11, coordinator-kanban-viz.12, coordinator-kanban-viz.13
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D6, D7
  **Dependencies**: 5.2
  **Files**: apps/kanban-viz/src/__tests__/MessageComposer.test.tsx, apps/kanban-viz/src/__tests__/boardKey.test.ts
- [ ] 5.4 (M) Add the message composer, the thread view and `lib/boardKey.ts` (keychain under Tauri, pasted value in the browser, never a build-time value)
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D6, D7
  **Dependencies**: 5.3
  **Files**: apps/kanban-viz/src/components/MessageComposer.tsx, apps/kanban-viz/src/components/ThreadView.tsx, apps/kanban-viz/src/lib/boardKey.ts, apps/kanban-viz/src/lib/coordinatorAuth.ts
- [ ] 5.5 (S) Extend the hermetic end-to-end test with the Agents view and one sent message, and add a test that the built bundle contains no board key
  **Spec scenarios**: coordinator-kanban-viz.1, coordinator-kanban-viz.5, coordinator-kanban-viz.14
  **Design decisions**: D7, D11
  **Dependencies**: 5.4
  **Files**: apps/kanban-viz/src/__tests__/e2e.integration.test.tsx, apps/kanban-viz/src/__tests__/bundleSecrets.test.ts
- [ ] Checkpoint: `npm run test:run` and the type check pass in `apps/kanban-viz`

## Phase 6 — Notifications (wp-notifications)

- [ ] 6.1 (S) Write tests for the wiring: the channels named in `NOTIFICATION_CHANNELS` are registered at startup, a message delivered to a person sends one notification, a held message and a session that starts needing a person each send one, and nothing is sent or polled when no channel is configured
  **Spec scenarios**: agent-coordinator.43, agent-coordinator.44, agent-coordinator.47
  **Contracts**: contracts/events/coordinator_message.schema.json
  **Design decisions**: D12
  **Dependencies**: 4.8
  **Files**: agent-coordinator/tests/test_board_notifications.py
- [ ] 6.2 (M) Register the configured channels in `start_notification_runtime` and subscribe the notifier to `coordinator_message` and to the needs-a-person change
  **Design decisions**: D12
  **Dependencies**: 6.1
  **Files**: agent-coordinator/src/coordination_api.py, agent-coordinator/src/notifications/notifier.py, agent-coordinator/src/notifications/base.py
- [ ] 6.3 (S) Write tests for inbound messages: a Telegram update from the configured chat becomes a message from the configured person, an update from any other chat is dropped and logged, and an email is accepted only as a reply that carries an unused token from an allowed sender
  **Spec scenarios**: agent-coordinator.45, agent-coordinator.46
  **Design decisions**: D7, D12
  **Dependencies**: 6.1
  **Files**: agent-coordinator/tests/test_telegram_inbound.py, agent-coordinator/tests/test_gmail_relay.py
- [ ] 6.4 (M) Add the Telegram long poll restricted to the configured chat, the single-use reply token for email, and `BOARD_NOTIFICATION_HUMAN`
  **Design decisions**: D7, D12
  **Dependencies**: 6.2, 6.3
  **Files**: agent-coordinator/src/notifications/telegram.py, agent-coordinator/src/notifications/relay.py, agent-coordinator/src/notifications/gmail.py, agent-coordinator/src/config.py
- [ ] Checkpoint: with no channel configured the coordinator starts no poll and sends nothing

## Phase 7 — Bridge and documentation (wp-docs-bridge)

- [ ] 7.1 (S) Write tests for the bridge helpers: each returns the coordinator's answer when messaging is on, each reports `skipped` and `CAN_MESSAGE` is false when the route answers 404, and each reports `skipped` when the coordinator is unreachable
  **Spec scenarios**: coordination-bridge.1, coordination-bridge.2, coordination-bridge.3
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D13
  **Dependencies**: 1.1
  **Files**: skills/coordination-bridge/scripts/tests/test_coordination_bridge.py
- [ ] 7.2 (S) Add `try_send_message`, `try_check_inbox`, `try_ack_message` and the `CAN_MESSAGE` flag with its probe to the bridge
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D13
  **Dependencies**: 7.1
  **Files**: skills/coordination-bridge/scripts/coordination_bridge.py
- [ ] 7.3 (S) Extend the guide's guard test: the heading `## Direct messages to agents` exists, its section names instruction and note and cites P1, P3, P8, P9 and P10, and the per-skill table still has nine rows
  **Spec scenarios**: multiplayer-collaboration.1, multiplayer-collaboration.2, multiplayer-collaboration.3
  **Dependencies**: None
  **Files**: skills/tests/multiplayer-collaboration/test_multiplayer_guide.py
- [ ] 7.4 (S) Write the `## Direct messages to agents` section of the multiplayer guide
  **Design decisions**: D7, D10
  **Dependencies**: 7.3
  **Files**: docs/guides/multiplayer-collaboration.md
- [ ] 7.5 (M) Document the board: setup of the board key and the flag, the status view and message commands, how messages reach a session, what the coordinator never does (no vendor credential, no model call, no agent process started), and the limits (same-user agents can read a key file; the shared coordinator key is not a private channel)
  **Design decisions**: D7, D8, D9, D13
  **Dependencies**: 7.2
  **Files**: docs/agent-coordinator.md, docs/kanban-viz/README.md, docs/cloud-session-hooks.md
- [ ] Checkpoint: the guide guard test and the bridge tests pass

## Phase 8 — Integration (wp-integration)

- [ ] 8.1 (M) Write an end-to-end test against a running coordinator and Postgres: register a session, post to its handle with a board key, run `board_hook.py` as the prompt-submit hook and check that it prints the message and that the delivery becomes `delivered`; kill the hook before the receipt and check that the next run prints the message again; check that the status view shows the session's stage and queued count
  **Spec scenarios**: coordinator-messaging.1, coordinator-messaging.15, coordinator-messaging.16, agent-coordinator.17, agent-coordinator.32
  **Contracts**: contracts/openapi/v1.yaml
  **Design decisions**: D5, D8, D11
  **Dependencies**: 3.7, 4.13, 5.5, 6.4, 7.5
  **Files**: agent-coordinator/tests/e2e/test_message_board_e2e.py
- [ ] 8.2 (S) Run every gate and fix what fails: both Python test trees, the type check and lint for `agent-coordinator` and `skills`, the web app tests, the contract verification test, `openspec validate add-coordinator-message-board --strict`, and the skills sync so the runtime copies carry the new hook scripts
  **Spec scenarios**: None
  **Dependencies**: 8.1
  **Files**: None (this task runs the gates; a fix lands in the file the failing gate names)
- [ ] Checkpoint: every gate is green with the flag on and with the flag off
