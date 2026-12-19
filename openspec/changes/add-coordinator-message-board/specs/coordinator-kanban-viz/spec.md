# coordinator-kanban-viz Specification (delta)

## ADDED Requirements

### Requirement: Agents View

The Kanban UI SHALL provide an Agents view that shows every agent session, grouped by project
and by change, from the coordinator's session status read model.

- The view SHALL be reachable from the app's top-level navigation, next to the board.
- The view SHALL read `GET /status/agents` and SHALL refresh every 5 seconds while it is
  visible. It SHALL stop refreshing while the document is hidden.
- Each session row SHALL show the handle, agent type, stage, task progress when counts are
  present, state, the time since the last report, the status message and the count of queued
  messages.
- A session whose needs-human flag is true SHALL be marked and SHALL be listed before other
  sessions in its group.
- A session whose stage source is `artifacts` SHALL show that its stage is inferred.
- State SHALL be shown with text and SHALL NOT be conveyed by color alone.
- When a refresh fails, the view SHALL keep the last data, SHALL show the time of the last
  successful refresh and SHALL state that the data is not current.

#### Scenario: Sessions are shown under their project and change
- **WHEN** the read model returns two sessions for project `agentic-coding-tools` and change `add-x`
- **THEN** the view SHALL show a group headed by that project and change with two session rows
- **AND** each row SHALL show the session's handle, stage and state

#### Scenario: Session that needs a person is listed first
- **WHEN** a group holds three sessions and the needs-human flag is true for one
- **THEN** that session's row SHALL be first in the group and SHALL carry a visible needs-human label

#### Scenario: Refresh fails
- **WHEN** a refresh request fails after an earlier one succeeded
- **THEN** the view SHALL still show the earlier sessions
- **AND** SHALL show the time of the last successful refresh and a statement that the data is not current

#### Scenario: No sessions
- **WHEN** the read model returns no project
- **THEN** the view SHALL state that no agent session is registered and SHALL name the hook setup guide

### Requirement: Message Composer and Thread View

The Agents view SHALL let a person send a message to a session with an `@` mention and read the
thread that follows.

- The composer SHALL complete handles after `@` from the sessions currently shown.
- Selecting a session row SHALL start a message addressed to that session.
- The composer SHALL send with the coordinator key and the board key, and SHALL be disabled,
  with a statement of what is missing, when no board key is stored.
- A sent message SHALL appear in its thread with the state of each delivery (`queued`,
  `delivered`, `acknowledged`, `held` or `undeliverable`), and the state SHALL update on
  refresh.
- When the coordinator rejects an unknown mention, the composer SHALL keep the text, show the
  rejection and offer the nearest handles returned.
- A held message SHALL be shown with its hold reason and a release action.
- When messaging is disabled on the coordinator, the composer SHALL be hidden and the Agents
  view SHALL still show sessions.

#### Scenario: Person sends a message to a session
- **WHEN** a person types `@claude-2 rebase onto main first` and sends it with a board key stored
- **THEN** the UI SHALL post the message with both keys
- **AND** the thread SHALL show the message with delivery state `queued` for `claude-2`

#### Scenario: Delivery state updates after the agent receives the message
- **WHEN** the session's hook has delivered the message and the view refreshes
- **THEN** the thread SHALL show delivery state `delivered` for `claude-2`

#### Scenario: Unknown mention is rejected
- **WHEN** a person sends `@cluade-2 rebase first` and the coordinator rejects it with nearest handle `claude-2`
- **THEN** the composer SHALL keep the typed text and show the rejection
- **AND** SHALL offer `claude-2` as a correction

#### Scenario: No board key stored
- **WHEN** the Agents view opens with no board key stored
- **THEN** the composer SHALL be disabled and SHALL state that a board key is needed to send
- **AND** the session list SHALL still be shown

#### Scenario: Messaging disabled on the coordinator
- **WHEN** the coordinator answers a messaging request with error `messaging_disabled`
- **THEN** the composer and thread panel SHALL be hidden
- **AND** the session list SHALL still be shown

## MODIFIED Requirements

### Requirement: Authentication Posture for Kanban UI

The Kanban UI SHALL authenticate against the coordinator using the existing API-key model (`X-Coordinator-API-Key` / `Authorization: Bearer` header) on every HTTP call. No JWTs SHALL be introduced except for the SSE handshake (design.md D2 / D11). No OAuth or SSO SHALL be introduced in v1. The only per-person credential SHALL be the board key, and it SHALL be used solely to post and release board messages.

The frontend SHALL obtain its API key from one of three sources:

- Local dev: `VITE_COORDINATOR_API_KEY` baked at build time from a gitignored `.env.local`.
- Cloud-harness browser: manually pasted by the operator into a `localStorage` slot at first use (the harness's network-level auth wall is the primary defense; per-operator identity is deferred).
- Tauri shell: read from the OS keychain via a Tauri command.

The frontend SHALL obtain the board key from one of two sources, and SHALL send it in the `X-Board-Key` header on requests that post, release or read board messages and on no other request:

- Tauri shell: read from the OS keychain via a Tauri command.
- Browser: pasted by the person into a `localStorage` slot at first use.

The board key SHALL NOT be read from a build-time variable and SHALL NOT appear in a built bundle.

The SSE handshake (`POST /events/auth` → short-lived JWT) SHALL use the API-key bearer header on the mint call. The minted JWT SHALL:

- Carry `aud=events`, `exp ≤ 300s`, a fresh single-use `nonce` stored server-side, and the requested `change_ids` bound into the payload.
- Be passed as the `?token=<jwt>` query parameter on the `EventSource` URL (browser `EventSource` cannot attach headers).
- Be validated on every received event; mismatches on aud/exp/nonce/change_ids SHALL reject the stream.
- Be redacted from coordinator access logs as `token=<redacted>`.

The JWT signing key SHALL be sourced from the `COORDINATOR_SSE_SIGNING_KEY` environment variable in v1; integration with OpenBao is a follow-up.

#### Scenario: Frontend reads API key from VITE env at build time

**WHEN** the frontend is built locally with `VITE_COORDINATOR_API_KEY=dev-key-001` in `.env.local`
**THEN** the built bundle SHALL include the key as a build-time constant
**AND** all coordinator calls (except `EventSource` URLs) SHALL include `Authorization: Bearer dev-key-001`

#### Scenario: SSE token signing key absent fails closed

**WHEN** the coordinator boots with `COORDINATOR_SSE_SIGNING_KEY` unset
**THEN** `POST /events/auth` SHALL respond 503 Service Unavailable with a clear error message
**AND** no JWT SHALL be minted
**AND** the `GET /events/work` endpoint SHALL also respond 503 on every request

#### Scenario: Audit identity in v1 is the API-key identity

**WHEN** the operator triggers a UI write action (drag-to-Ready, save-view, force-release lock, kick agent)
**THEN** the resulting `audit_log.agent_id` SHALL be the identity bound to the API key per `COORDINATION_API_KEY_IDENTITIES`
**AND** there SHALL be no per-human identity captured (deferred to a follow-up)

#### Scenario: Board key is sent only on board-message requests

**WHEN** the UI posts a board message with a board key stored
**THEN** the request SHALL carry the API key and the `X-Board-Key` header
**AND** a request that reads a thread or the held messages SHALL carry the `X-Board-Key` header
**AND** a request that reads session status SHALL NOT carry the `X-Board-Key` header

#### Scenario: Board key is absent from the built bundle

**WHEN** the frontend is built with a variable named `VITE_BOARD_KEY` set in `.env.local`
**THEN** the built bundle SHALL NOT contain that variable's value
