# Change Context: add-coordinator-message-board

<!-- 3-phase incremental artifact:
     Phase 1 (pre-implementation): Req ID, Spec Source, Description, Contract Ref, Design Decision,
       Test(s) planned. Files Changed = "---". Evidence = "---".
     Phase 2 (implementation): Files Changed populated. Tests pass (GREEN).
     Phase 3 (validation): Evidence filled with "pass <SHA>", "fail <SHA>", or "deferred <reason>". -->

Req IDs are ordinal per capability, added requirements first and modified ones after, which is
the order `packages/gen-eval/scripts/generate_contract_refs.py` derives from the spec deltas.
`tasks.md` cites scenarios by a separate per-capability scenario number; the Test(s) column
below names the task that owns each requirement so the two numberings can be joined.

## Requirement Traceability Matrix

| Req ID | Spec Source | Description | Contract Ref | Design Decision | Files Changed | Test(s) | Evidence |
|--------|------------|-------------|-------------|----------------|---------------|---------|----------|
| agent-coordinator.1 | specs/agent-coordinator/spec.md | Session Handle Assignment: registration assigns a short unique handle, honours a requested one, keeps it on re-registration | --- | D2 | agent-coordinator/database/migrations/047_agent_session_board.sql, agent-coordinator/src/discovery.py, agent-coordinator/src/coordination_api.py | agent-coordinator/tests/integration/postgres/test_session_board_postgres.py, agent-coordinator/tests/test_discovery.py (task 2.1) | --- |
| agent-coordinator.2 | specs/agent-coordinator/spec.md | Session Status Persistence: a status report stores project, effort, stage, task counts and last event on the named session row | --- | D3 | agent-coordinator/src/coordination_api.py, agent-coordinator/src/discovery.py, agent-coordinator/database/migrations/047_agent_session_board.sql | agent-coordinator/tests/test_status_report_board.py (task 2.3) | --- |
| agent-coordinator.3 | specs/agent-coordinator/spec.md | Session Stage Resolution: hooks resolve the stage from loop-state, then artifacts, then none | --- | D3, D8 | skills/session-bootstrap/scripts/hooks/board_status.py | skills/tests/session-bootstrap/test_board_status.py (task 3.2) | --- |
| agent-coordinator.4 | specs/agent-coordinator/spec.md | Session Status Read Model: `GET /status/agents` groups sessions by project and effort with a derived state | --- | D4, D11 | agent-coordinator/src/session_board.py, agent-coordinator/src/coordination_api.py, agent-coordinator/src/config.py | agent-coordinator/tests/test_board_state.py, agent-coordinator/tests/test_status_agents_api.py, timed case in test_session_board_postgres.py (tasks 2.5, 2.9) | --- |
| agent-coordinator.5 | specs/agent-coordinator/spec.md | Board Tick Reporting: a throttled tick refreshes the row at most once per 30 seconds without a network call when throttled | --- | D8 | skills/session-bootstrap/scripts/hooks/board_hook.py | skills/tests/session-bootstrap/test_board_hook.py (task 3.4) | --- |
| agent-coordinator.6 | specs/agent-coordinator/spec.md | Board Message Delivery at Hook Points: queued messages are printed at hook points with framing, a size cap, receipts for printed ids and fail-open behaviour | --- | D8, D9 | skills/session-bootstrap/scripts/hooks/board_hook.py, .claude/settings.json | skills/tests/session-bootstrap/test_board_hook.py (task 3.4) | --- |
| agent-coordinator.7 | specs/agent-coordinator/spec.md | Messaging Tools, Routes and Command Line: MCP tools, HTTP routes and `coordination-cli` subcommands expose the board | --- | D13 | --- | agent-coordinator/tests/test_messaging_mcp.py, agent-coordinator/tests/test_board_cli.py (tasks 2.7, 4.9, 4.11) | --- |
| agent-coordinator.8 | specs/agent-coordinator/spec.md | Board Notification Wiring: configured channels are registered at startup and relay message events and inbound replies | --- | D12 | --- | agent-coordinator/tests/test_board_notifications.py, test_telegram_inbound.py, test_gmail_relay.py (tasks 6.1, 6.3) | --- |
| agent-coordinator.9 | specs/agent-coordinator/spec.md | Agent Sessions (modified): registration succeeds against the database function and returns session id and handle | --- | D1 | agent-coordinator/database/migrations/047_agent_session_board.sql, agent-coordinator/src/discovery.py | agent-coordinator/tests/integration/postgres/test_session_board_postgres.py, agent-coordinator/tests/test_discovery.py (task 2.1) | --- |
| agent-coordinator.10 | specs/agent-coordinator/spec.md | Lifecycle Hooks (modified): hook scripts send board fields, end the session on SessionEnd, and are installed per event | --- | D2, D8 | skills/session-bootstrap/scripts/hooks/register_agent.py, skills/session-bootstrap/scripts/hooks/report_status.py, skills/session-bootstrap/scripts/hooks/deregister_agent.py, agent-coordinator/scripts/install_hooks.py, .claude/settings.json | skills/tests/session-bootstrap/test_lifecycle_board_fields.py, agent-coordinator/tests/test_deregister_agent.py, agent-coordinator/tests/test_install_hooks.py (task 3.6) | --- |
| agent-identity.1 | specs/agent-identity/spec.md | Board Key Bound To A Human Principal: a hashed per-person key in `X-Board-Key` proves a human sender on messaging routes | --- | D7 | --- | agent-coordinator/tests/test_board_key.py, agent-coordinator/tests/test_human_principals.py, agent-coordinator/tests/test_board_cli.py (tasks 4.5, 4.11) | --- |
| agent-identity.2 | specs/agent-identity/spec.md | Session Handles Share The Principal Namespace: a handle never collides with a configured person and is never an authorization input | --- | D2 | agent-coordinator/src/discovery.py, agent-coordinator/database/migrations/047_agent_session_board.sql | agent-coordinator/tests/test_discovery.py (task 2.1) | --- |
| coordination-bridge.1 | specs/coordination-bridge/spec.md | Messaging Bridge Helpers: `try_send_message`, `try_check_inbox`, `try_ack_message` and `CAN_MESSAGE` degrade without raising | --- | D13 | skills/coordination-bridge/scripts/coordination_bridge.py | skills/coordination-bridge/scripts/tests/test_coordination_bridge.py (task 7.1) | --- |
| coordinator-kanban-viz.1 | specs/coordinator-kanban-viz/spec.md | Agents View: a tab lists sessions grouped by project and effort, refreshed every 5 seconds | --- | D11 | apps/kanban-viz/src/components/AgentsView.tsx, apps/kanban-viz/src/hooks/useAgentStatus.ts, apps/kanban-viz/src/App.tsx, apps/kanban-viz/src/lib/coordinator-types.ts | apps/kanban-viz/src/__tests__/AgentsView.test.tsx, useAgentStatus.test.tsx (task 5.1) | --- |
| coordinator-kanban-viz.2 | specs/coordinator-kanban-viz/spec.md | Message Composer and Thread View: compose with `@` completion, read a thread, release held messages | --- | D6, D10 | apps/kanban-viz/src/components/MessageComposer.tsx, apps/kanban-viz/src/components/ThreadView.tsx | apps/kanban-viz/src/__tests__/MessageComposer.test.tsx, e2e.integration.test.tsx (tasks 5.3, 5.5) | --- |
| coordinator-kanban-viz.3 | specs/coordinator-kanban-viz/spec.md | Authentication Posture for Kanban UI (modified): the board key is stored in the keychain or pasted at run time, never built in | openspec/contracts/agent-coordinator/openapi/kanban-viz.yaml | D7 | apps/kanban-viz/src/lib/boardKey.ts, apps/kanban-viz/src/lib/coordinatorAuth.ts | apps/kanban-viz/src/__tests__/boardKey.test.ts, bundleSecrets.test.ts (tasks 5.3, 5.5) | --- |
| coordinator-messaging.1 | specs/coordinator-messaging/spec.md | Message Store: posts are stored once per sender request id with a monotonic sequence | --- | D5 | --- | agent-coordinator/tests/test_messaging.py, integration/postgres/test_message_board_postgres.py (tasks 4.1, 4.13) | --- |
| coordinator-messaging.2 | specs/coordinator-messaging/spec.md | Mention Addressing: leading `@name` tokens or an explicit `to` list resolve recipients; unknown names are rejected with suggestions | --- | D6 | --- | agent-coordinator/tests/test_messaging.py (task 4.1) | --- |
| coordinator-messaging.3 | specs/coordinator-messaging/spec.md | Delivery Kind Stamping: the coordinator stamps `instruction` only for the recipient session's human principal, otherwise `note` | --- | D7 | --- | agent-coordinator/tests/test_messaging.py (task 4.1) | --- |
| coordinator-messaging.4 | specs/coordinator-messaging/spec.md | Inbox and Delivery Receipts: the inbox is state based, reading marks nothing, receipts move queued to delivered | --- | D5, D9 | --- | agent-coordinator/tests/test_messaging.py, agent-coordinator/tests/test_messaging_api.py (tasks 4.3, 4.7) | --- |
| coordinator-messaging.5 | specs/coordinator-messaging/spec.md | Agent Message Loop Protection: a hop cap holds agent chains, a rate limit rejects bursts, people are exempt | --- | D10 | --- | agent-coordinator/tests/test_messaging.py, agent-coordinator/tests/test_messaging_api.py (tasks 4.3, 4.7) | --- |
| coordinator-messaging.6 | specs/coordinator-messaging/spec.md | Delivery Expiry: the watchdog expires undelivered deliveries after the configured lifetime | --- | D5 | --- | agent-coordinator/tests/test_watchdog.py (task 4.3) | --- |
| coordinator-messaging.7 | specs/coordinator-messaging/spec.md | Message Audit Trail: each post, delivery, hold and release writes an audit entry | --- | D5 | --- | agent-coordinator/tests/test_messaging.py, integration/postgres/test_message_board_postgres.py (tasks 4.3, 4.13) | --- |
| coordinator-messaging.8 | specs/coordinator-messaging/spec.md | Message Events Carry Identifiers Only: `coordinator_message` events hold ids and never the message body | --- | D11 | --- | agent-coordinator/tests/test_messaging.py (task 4.3) | --- |
| coordinator-messaging.9 | specs/coordinator-messaging/spec.md | Messaging Access Control and Feature Flag: routes answer 404 `messaging_disabled` while the flag is off and check the `messaging` capability when on | --- | D13 | --- | agent-coordinator/tests/test_messaging_api.py, test_cedar_policy_engine.py, test_help_service.py (task 4.7) | --- |
| coordinator-messaging.10 | specs/coordinator-messaging/spec.md | Thread Reading: `GET /messages` returns a thread in sequence order with `after_seq` paging | --- | D5 | --- | agent-coordinator/tests/test_messaging_api.py (task 4.7) | --- |
| multiplayer-collaboration.1 | specs/multiplayer-collaboration/spec.md | Guide covers direct messages to agents: the guide has a section naming instruction and note and citing P1, P3, P8, P9, P10 | --- | D7 | docs/guides/multiplayer-collaboration.md | skills/tests/multiplayer-collaboration/test_multiplayer_guide.py (task 7.3) | --- |

## Design Decision Trace

| Decision | Rationale | Implementation | Why This Approach |
|----------|-----------|----------------|-------------------|
| D1 | Registration is broken against the database today | agent-coordinator/database/migrations/047_agent_session_board.sql (function recreated with `p_delegated_from` and board fields); agent-coordinator/src/discovery.py | Fix the existing function and route instead of adding a second registration path |
| D2 | People need a name short enough to type after `@` | 047_agent_session_board.sql (advisory lock, partial unique index, lowest free number); agent-coordinator/src/discovery.py `_reserved_handle_names` | Lowest free number per prefix keeps handles stable and readable |
| D3 | The board needs project, effort and stage per session | 047_agent_session_board.sql (columns); agent-coordinator/src/discovery.py `record_status`; agent-coordinator/src/coordination_api.py `StatusReportRequest`; skills/session-bootstrap/scripts/hooks/board_status.py | Nullable columns on the existing session row avoid a second table to keep in step |
| D4 | A stored state would go stale when a session dies | agent-coordinator/src/session_board.py (state derived at read); agent-coordinator/src/config.py `BoardConfig` | Deriving state at read time needs no background writer |
| D5 | Hooks can be killed between printing and confirming | --- | At-least-once delivery with a receipt after printing never loses a message |
| D6 | `@name` is the addressing the user asked for | --- | Rejecting unknown names with suggestions beats silently dropping a message |
| D7 | An agent must not be able to forge a person's instruction | --- | The coordinator stamps the kind from a key only the person holds |
| D8 | Messages must reach a session without driving its CLI | skills/session-bootstrap/scripts/hooks/board_hook.py; skills/session-bootstrap/scripts/hooks/register_agent.py, report_status.py, deregister_agent.py; .claude/settings.json | Documented hook points inside a session the owner started |
| D9 | The Codex hook contract is not yet verified | Verified 2026-12-19 (design.md D9). Codex stays on tool delivery; hook delivery is a follow-up | Tool delivery works with any MCP client until it is |
| D10 | Two agents can reply to each other without end | --- | A hop cap and a rate limit bound the loop and hand it to a person |
| D11 | The web app and terminal need one status source | agent-coordinator/src/session_board.py `build_agent_status`; `GET /status/agents` in agent-coordinator/src/coordination_api.py; apps/kanban-viz/src/hooks/useAgentStatus.ts | One grouped read model, and events that carry ids only |
| D12 | The user asked for Telegram or email | --- | Reuse the notification channels that exist but are never registered |
| D13 | The feature must be safe to merge before it is finished | --- | New modules behind a flag that defaults off |

## Review Findings Summary

| Finding ID | Package | Type | Criticality | Disposition | Resolution |
|------------|---------|------|-------------|-------------|------------|

## Coverage Summary

- **Requirements traced**: 27/27
- **Tests mapped**: 27 requirements have at least one test
- **Evidence collected**: 0/27 requirements have pass/fail evidence
- **Gaps identified**: ---
- **Deferred items**: ---
