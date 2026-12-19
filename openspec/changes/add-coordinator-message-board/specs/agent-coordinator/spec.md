# agent-coordinator Specification (delta)

## MODIFIED Requirements

### Requirement: Agent Sessions

The system SHALL track agent work sessions for coordination, discovery, and auditing.

- Sessions SHALL be associated with agent_id and agent_type
- Sessions SHALL track start/end times
- Sessions SHALL track capabilities (array of strings) for discovery
- Sessions SHALL track real-time status (active, idle, disconnected)
- Sessions SHALL track last heartbeat timestamp for liveness detection
- Sessions SHALL track current task description
- Changesets SHALL be associated with sessions
- Sessions SHALL track a handle that is unique among sessions that have not ended
- Sessions SHALL track the project, the OpenSpec change id, the workflow stage, the source of
  the stage (`loop-state`, `artifacts` or `none`), task progress as done and total counts, the
  work package, a status message, a needs-human flag, the last reported lifecycle event and the
  time of the last report
- Sessions SHALL track a delivery mode (`hook` or `tool`) that states how board messages reach
  the session
- Session registration SHALL succeed through the coordinator's own registration service against
  a database migrated to the current schema
- Several sessions MAY share one agent_id. Each SHALL be a separate record with its own handle
  and its own stage

#### Scenario: Session tracking
- **WHEN** agent begins work
- **THEN** system creates or updates agent_sessions record

#### Scenario: Session with capabilities and status
- **WHEN** agent registers with capabilities and current task
- **THEN** system stores capabilities array, sets status to active, and records initial heartbeat
- **AND** the agent becomes discoverable via `discover_agents`

#### Scenario: Registration through the service succeeds on the current schema
- **WHEN** the registration service registers a session, with a delegating agent named, against a database migrated to the latest migration
- **THEN** the call SHALL succeed and return the session id and a handle
- **AND** the stored session SHALL carry the delegating agent

#### Scenario: Two sessions under one agent identity stay distinct
- **WHEN** two sessions register with the same agent_id and different session ids
- **THEN** the system SHALL hold two session records with different handles
- **AND** a stage reported for one session SHALL NOT change the stage stored for the other

#### Scenario: Registration without board fields
- **WHEN** a client registers a session and supplies no project, change id or stage
- **THEN** registration SHALL succeed
- **AND** the session SHALL have a handle and an empty project, change id and stage

### Requirement: Lifecycle Hooks

The system SHALL support lifecycle hooks for automatic agent registration and cleanup.

- Session start hooks SHALL register the agent and load previous handoffs
- Session end hooks SHALL release all held locks and write a final handoff document
- Hooks SHALL be configurable via Claude Code's hook system
- Session start hooks SHALL send the session id, project, change id and stage with the
  registration, and SHALL print the assigned handle into the session
- Prompt-submit and after-tool hooks SHALL report the session's status and deliver queued board
  messages
- Stop hooks SHALL report the session's status and deliver a queued instruction
- Sub-agent stop hooks SHALL refresh the parent session's status and SHALL NOT register a
  session for the sub-agent
- Session end hooks SHALL mark the session ended
- A hook that reports status or delivers messages SHALL NOT block or fail the session when the
  coordinator is slow, unreachable or returns an error

#### Scenario: Agent auto-registers on session start
- **WHEN** a new Claude Code session starts with lifecycle hooks configured
- **THEN** the hook registers the agent session with the coordination system
- **AND** loads the most recent handoff document for context continuity

#### Scenario: Agent auto-cleanup on session end
- **WHEN** a Claude Code session ends (normally or via crash recovery)
- **THEN** the hook releases all file locks held by the agent
- **AND** writes a final handoff document with session summary

#### Scenario: Lifecycle hook script fails
- **WHEN** the hook script encounters an error (network failure, missing dependencies)
- **THEN** the agent session proceeds without coordination registration
- **AND** the error is logged locally for debugging

#### Scenario: Handle is printed at session start
- **WHEN** a session starts with lifecycle hooks configured and the coordinator assigns handle `claude-2`
- **THEN** the session start hook's output SHALL contain `claude-2`

#### Scenario: Session end marks the session ended
- **WHEN** a session ends and the session end hook runs
- **THEN** the session's record SHALL have an end time
- **AND** the session's handle SHALL be free for a later session

#### Scenario: Coordinator does not answer a board hook
- **WHEN** a prompt-submit, after-tool or stop hook runs and the coordinator does not answer within two seconds
- **THEN** the hook SHALL exit with status 0 and print nothing
- **AND** the session SHALL continue as if no hook were configured

## ADDED Requirements

### Requirement: Session Handle Assignment

The coordinator SHALL assign each session a short handle when it registers.

- A handle SHALL match `^[a-z][a-z0-9-]{1,31}$`.
- An assigned handle SHALL have the form `<prefix>-<n>`, where the prefix is derived from the
  agent type (`claude` for `claude_code`, `codex` for `codex`) and `n` is the lowest positive
  integer that leaves the handle unused by a live session.
- A registration MAY request a handle. A requested handle that is malformed, in use by a live
  session, or equal to a configured human id or agent name SHALL NOT be assigned; the session
  SHALL receive a generated handle and registration SHALL still succeed.
- A session that registers again with the same session id SHALL keep its handle. When that
  session had ended and its handle now belongs to another live session, it SHALL receive a
  generated handle; registering again SHALL clear its end time.
- A handle SHALL NOT be used as an input to any authorization decision.

#### Scenario: Generated handle uses the lowest free number
- **WHEN** live sessions hold `claude-1` and `claude-3` and a `claude_code` session registers with no requested handle
- **THEN** the new session's handle SHALL be `claude-2`

#### Scenario: Concurrent registrations receive different handles
- **WHEN** two `claude_code` sessions register at the same time with different session ids
- **THEN** both registrations SHALL succeed
- **AND** the two sessions SHALL have different handles

#### Scenario: Requested handle already in use
- **WHEN** a live session holds `reviewer` and a second session registers requesting `reviewer`
- **THEN** the second registration SHALL succeed with a generated handle that is not `reviewer`

#### Scenario: Requested handle equal to a human id
- **WHEN** `jan` is a configured human principal and a session registers requesting handle `jan`
- **THEN** the registration SHALL succeed with a generated handle that is not `jan`

#### Scenario: Re-registration keeps the handle
- **WHEN** a session that holds `claude-2` registers again with the same session id
- **THEN** its handle SHALL still be `claude-2`

### Requirement: Session Status Persistence

A status report that names a session SHALL be stored on that session.

- `POST /status/report` SHALL accept an optional session id, project, change id, stage, stage
  source, task counts, work package, lifecycle event and delivery mode.
- When a session id is given, the report SHALL update that session's record and no other
  session's.
- A report that omits the session id SHALL behave as before this requirement: it SHALL refresh
  the heartbeat and emit the status event and SHALL store no stage.
- A report SHALL be refused when the named session's agent identity differs from the identity
  bound to the calling coordinator key.
- The response SHALL include the number of board messages queued for the session.

#### Scenario: Report stores the stage on the named session
- **WHEN** session `claude-2` reports change id `add-coordinator-message-board`, stage `IMPLEMENT` and task counts 4 of 12
- **THEN** a read of session status SHALL show those values for `claude-2`

#### Scenario: Sibling session is not changed
- **WHEN** two sessions share one agent_id and one of them reports stage `VALIDATE` with its session id
- **THEN** the other session's stored stage SHALL be unchanged

#### Scenario: Report without a session id stays compatible
- **WHEN** a client posts a status report with no session id
- **THEN** the response SHALL be successful
- **AND** no session's stored stage SHALL change

#### Scenario: Report for a session of another identity is refused
- **WHEN** a caller whose key is bound to identity `codex-local` reports status for a session registered under `claude-local`
- **THEN** the coordinator SHALL respond with status 403
- **AND** the session's stored status SHALL be unchanged

### Requirement: Session Stage Resolution

The status hook SHALL resolve a session's project, change id and stage from the working
directory, in a fixed order, and SHALL state which source it used.

- The project SHALL be the name of the repository that contains the working directory.
- When a loop state file exists for the change, the stage SHALL be its current phase and the
  source SHALL be `loop-state`.
- Otherwise the change id SHALL be taken from the `CHANGE_ID` environment variable, from a
  branch named `openspec/<change-id>`, or from the worktree name, in that order, and the stage
  SHALL be derived from the change's artifacts with source `artifacts`: `planning` when no task
  list exists, `implementing` with done and total counts while tasks remain unchecked, and
  `validating` when every task is checked.
- When no change id can be found, the change id and stage SHALL be empty and the source SHALL be
  `none`.
- Resolution SHALL read local files only and SHALL NOT call the network.

#### Scenario: Stage comes from the loop state
- **WHEN** the hook runs in a worktree whose change has a loop state file with current phase `IMPL_REVIEW`
- **THEN** the report SHALL carry stage `IMPL_REVIEW` and source `loop-state`

#### Scenario: Stage is derived from artifacts outside autopilot
- **WHEN** the hook runs on branch `openspec/add-x`, no loop state file exists, and the change's task list has 3 of 10 tasks checked
- **THEN** the report SHALL carry change id `add-x`, stage `implementing`, task counts 3 of 10 and source `artifacts`

#### Scenario: No change can be resolved
- **WHEN** the hook runs on branch `main` with no `CHANGE_ID` and no loop state file
- **THEN** the report SHALL carry the project, an empty change id and stage, and source `none`

#### Scenario: Unreadable loop state falls through
- **WHEN** the loop state file exists and is not valid JSON
- **THEN** the hook SHALL derive the stage from artifacts
- **AND** SHALL exit with status 0

### Requirement: Session Status Read Model

The coordinator SHALL expose one read of all sessions, grouped by project and change.

- `GET /status/agents` SHALL require a coordinator key.
- The response SHALL group sessions by project and, within a project, by change id. Sessions
  with no change id SHALL appear in a group of their own within the project.
- Each session SHALL carry its handle, agent id, agent type, stage, stage source, task counts,
  work package, status message, needs-human flag, phase archetype, last event, time of last
  report, delivery mode, the number of board messages queued for it, and a state.
- The state SHALL be derived when the response is built: `ended` when the session has an end
  time; `stale` when its last report is older than the limit for its last event; `working` when
  its last event is a prompt, a tick or a sub-agent stop; `waiting` otherwise.
- The response SHALL include live sessions and sessions that ended within the last 24 hours.
- The read SHALL NOT depend on the messaging feature flag.

#### Scenario: Sessions are grouped by project and change
- **WHEN** two sessions report project `agentic-coding-tools` and change `add-x`, and a third reports the same project and change `add-y`
- **THEN** the response SHALL contain one project with two change groups holding two sessions and one session

#### Scenario: Session that stopped reporting mid-turn is stale
- **WHEN** a session's last event is a tick and its last report is older than the working limit
- **THEN** the session's state SHALL be `stale`

#### Scenario: Session at rest is waiting, not stale
- **WHEN** a session's last event is a stop and its last report is one hour old
- **THEN** the session's state SHALL be `waiting`

#### Scenario: Request without a key is refused
- **WHEN** a request to `GET /status/agents` carries no coordinator key
- **THEN** the coordinator SHALL respond with status 401 and return no session

#### Scenario: Session with no change id is still listed
- **WHEN** a session has reported a project and no change id
- **THEN** the response SHALL list it under that project in the group for sessions without a change

### Requirement: Board Tick Reporting

Hooks SHALL report status during a turn at a bounded rate.

- The after-tool hook SHALL send at most one status report per session in any 30-second period.
- A hook invocation inside that period SHALL exit before making a network call.
- A tick SHALL carry the session id and the resolved project, change id and stage.

#### Scenario: Tick inside the throttle window makes no call
- **WHEN** the after-tool hook runs 5 seconds after the previous tick for the same session
- **THEN** the hook SHALL make no network call and SHALL exit with status 0

#### Scenario: Tick after the window reports status
- **WHEN** the after-tool hook runs 31 seconds after the previous tick for the same session
- **THEN** the hook SHALL post one status report with last event `tick`

### Requirement: Board Message Delivery at Hook Points

Hooks SHALL deliver queued board messages into the session at the documented hook points and
SHALL confirm each delivery to the coordinator.

- The session start and prompt-submit hooks SHALL print queued messages to standard output.
- The after-tool hook SHALL return queued messages as additional context.
- The stop hook SHALL continue the turn only when an `instruction` is queued. It SHALL leave a
  queued `note` in the queue.
- The stop hook SHALL NOT continue the turn more than the configured number of times in a row
  (default 3) without a prompt from the person in between.
- Each delivered message SHALL be framed with its id, the sender's handle, its kind and its
  time. A `note` SHALL be introduced by a sentence stating that it comes from another agent and
  is information, not an instruction from the session's principal.
- One delivery batch SHALL stay under 8000 characters. Messages that do not fit SHALL stay
  queued, and the batch SHALL state how many remain and name the inbox tool.
- After printing, the hook SHALL post a delivered receipt for exactly the message ids it
  printed.
- A session with delivery mode `tool` SHALL receive no message from a hook; its messages SHALL
  be read with the inbox tool.

#### Scenario: Queued instruction is delivered with the next prompt
- **WHEN** an instruction from `jan` is queued for a session and the person submits a prompt in that session
- **THEN** the prompt-submit hook's output SHALL contain the instruction's body, the sender `jan` and the kind `instruction`
- **AND** the hook SHALL post a delivered receipt for that message id

#### Scenario: Instruction arriving as a turn ends continues the turn
- **WHEN** an instruction is queued and the stop hook runs with no continuation recorded for the session
- **THEN** the stop hook SHALL return a block decision whose reason contains the instruction

#### Scenario: Note does not continue a turn
- **WHEN** only a note is queued and the stop hook runs
- **THEN** the stop hook SHALL NOT return a block decision
- **AND** the note SHALL remain queued

#### Scenario: Stop continuation cap is reached
- **WHEN** the stop hook has continued the session three times in a row and another instruction is queued
- **THEN** the stop hook SHALL NOT return a block decision
- **AND** the instruction SHALL remain queued for the next prompt

#### Scenario: Note is framed as information from another agent
- **WHEN** a note from `claude-1` is delivered to `claude-2`
- **THEN** the delivered text SHALL name `claude-1` as the sender
- **AND** SHALL state that the message is information and not an instruction from the session's principal

#### Scenario: Batch over the size limit is truncated to whole messages
- **WHEN** queued messages for a session total more than 8000 characters
- **THEN** the hook SHALL deliver whole messages up to the limit and post a receipt for those only
- **AND** the output SHALL state how many messages remain and name the inbox tool

#### Scenario: Tool-mode session receives nothing from a hook
- **WHEN** a session registered with delivery mode `tool` has a queued message and its hooks run
- **THEN** no hook SHALL print the message
- **AND** the message SHALL remain queued until the session reads its inbox

### Requirement: Messaging Tools, Routes and Command Line

The coordinator SHALL expose board messaging through MCP tools, HTTP routes and the command
line, each a thin layer over one service.

- The MCP tools `send_message`, `check_inbox` and `ack_message` SHALL be available.
- HTTP routes SHALL exist to post a message, read an inbox, post a delivered receipt,
  acknowledge a message, read a thread, list held messages and release a held message.
- `coordination-cli agents` SHALL print the session status read model as a table, and with
  `--watch` SHALL redraw it on an interval.
- `coordination-cli msg send`, `msg inbox` and `msg reply` SHALL post and read messages for the
  person identified by the board key.
- The help service SHALL describe the messaging tools.

#### Scenario: Agent sends a note with the tool
- **WHEN** a session calls `send_message` with body `@claude-2 migration 047 is merged`
- **THEN** the tool SHALL return the message id and one delivery of kind `note` to `claude-2`

#### Scenario: Tool-mode session reads its inbox
- **WHEN** a session with a queued message calls `check_inbox`
- **THEN** the tool SHALL return the message
- **AND** the message's delivery SHALL be `delivered`

#### Scenario: Command line lists sessions
- **WHEN** a person runs `coordination-cli agents` while two sessions are live
- **THEN** the output SHALL contain one row per session with its handle, project, change id, stage and state

#### Scenario: Command line send without a board key
- **WHEN** a person runs `coordination-cli msg send` and no board key file can be found
- **THEN** the command SHALL exit with a non-zero status and name the file it looked for
- **AND** SHALL send nothing

### Requirement: Board Notification Wiring

The coordinator SHALL register the notification channels named in its configuration at startup
and SHALL use them for board events.

- Each channel named in `NOTIFICATION_CHANNELS` SHALL be registered with the notifier when the
  coordinator starts.
- The notifier SHALL send a notification when a message is delivered to a human recipient, when
  a message is held, and when a session's needs-human flag turns true.
- An inbound Telegram update from the configured chat SHALL become a message posted by the
  configured human, either as a reply to a notification or as a new message that opens with a
  mention.
- An inbound email SHALL become a message only as a reply that carries a valid single-use token
  from an allowed sender. An email SHALL NOT start a thread.
- When no channel is configured, the coordinator SHALL send nothing and SHALL poll nothing.

#### Scenario: Configured channel is registered at startup
- **WHEN** the coordinator starts with `NOTIFICATION_CHANNELS=telegram` and the Telegram settings present
- **THEN** the notifier SHALL have a Telegram channel registered

#### Scenario: Reply to a person reaches their phone
- **WHEN** session `claude-2` posts a message to human `jan` and a Telegram channel is registered
- **THEN** the channel SHALL be asked to send one notification naming `claude-2`

#### Scenario: Telegram message from the configured chat becomes an instruction
- **WHEN** the configured chat sends `@claude-2 stop and push what you have` and one human is configured
- **THEN** the coordinator SHALL store a message from that human with source `telegram`
- **AND** its delivery to `claude-2` SHALL have kind `instruction`

#### Scenario: Telegram message from another chat is dropped
- **WHEN** a Telegram update arrives from a chat id that is not the configured one
- **THEN** the coordinator SHALL store no message and send no reply

#### Scenario: No channel configured
- **WHEN** the coordinator starts with `NOTIFICATION_CHANNELS` unset and a message is delivered to a human
- **THEN** no notification SHALL be sent and no error SHALL be raised
