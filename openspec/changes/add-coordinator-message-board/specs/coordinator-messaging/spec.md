# coordinator-messaging Specification (delta)

## ADDED Requirements

### Requirement: Message Store

The coordinator SHALL store messages and one delivery record per recipient.

- A message SHALL have an id, a sender kind (`human`, `agent` or `system`), a sender id, a body
  of 1 to 4000 characters, a thread id, an optional `reply_to`, a source (`web`, `cli`, `mcp`,
  `telegram` or `email`) and a creation time.
- A message with no `reply_to` SHALL start a new thread. A reply SHALL join the thread of the
  message it answers.
- Each recipient SHALL have exactly one delivery record per message, holding a kind
  (`instruction` or `note`) and a state (`queued`, `held`, `delivered`, `acknowledged` or
  `undeliverable`).
- A post SHALL be idempotent on sender kind, sender id and `request_id`: a repeated post SHALL
  return the message created by the first and SHALL create nothing.
- A post from an agent SHALL name a live session whose agent identity matches the identity
  bound to the calling coordinator key.

#### Scenario: Post creates one message and one delivery per recipient
- **WHEN** a sender posts a message addressed to two live sessions
- **THEN** the coordinator SHALL store one message
- **AND** SHALL store two delivery records in state `queued`
- **AND** SHALL return the message id, thread id and each delivery's recipient, kind and state

#### Scenario: Retried post creates no second message
- **WHEN** a sender posts twice with the same `request_id`
- **THEN** the second response SHALL carry the id returned by the first
- **AND** the store SHALL hold exactly one message and one delivery per recipient

#### Scenario: Body over the limit is rejected
- **WHEN** a sender posts a body longer than 4000 characters
- **THEN** the coordinator SHALL respond with status 422
- **AND** SHALL store nothing

#### Scenario: Agent post names a session of another identity
- **WHEN** a post without a board key names a `session_id` whose agent identity differs from the calling key's identity
- **THEN** the coordinator SHALL respond with status 403
- **AND** SHALL store nothing

### Requirement: Mention Addressing

The coordinator SHALL resolve recipients when a message is posted.

- Recipients SHALL be the `@name` tokens that open the body, up to the first token that is not
  a mention. An `@name` after that point SHALL be treated as text.
- When the request carries an explicit recipient list, that list SHALL be used and the body
  SHALL NOT be parsed for recipients.
- A name SHALL resolve only to the handle of a live session or to the id of a configured human
  principal.
- A post with an unresolved name SHALL be rejected as a whole.
- A reply with no recipient SHALL be addressed to the sender of the message it answers.
- A post with no recipient and no `reply_to` SHALL be rejected.
- A session SHALL NOT be a recipient of its own message.

#### Scenario: Leading mentions become recipients
- **WHEN** a person posts `@claude-2 @codex-1 rebase onto main first`
- **THEN** the message SHALL have deliveries to `claude-2` and `codex-1` and to no one else

#### Scenario: Mention later in the body addresses nobody
- **WHEN** a person posts `@claude-2 the fixture is declared with @pytest.fixture`
- **THEN** the message SHALL have exactly one delivery, to `claude-2`
- **AND** the post SHALL NOT be rejected because `pytest.fixture` is not a handle

#### Scenario: Unknown mention rejects the post
- **WHEN** a sender posts `@cluade-2 rebase first` and no live session or human has that name
- **THEN** the coordinator SHALL respond with status 422
- **AND** the response SHALL list up to three nearest live handles
- **AND** SHALL store nothing

#### Scenario: Reply without a mention goes to the original sender
- **WHEN** session `claude-2` posts a reply to a message from human `jan` with no mention and no recipient list
- **THEN** the reply SHALL have exactly one delivery, to `jan`
- **AND** SHALL join the thread of the message it answers

#### Scenario: Message with no recipient is rejected
- **WHEN** a sender posts `rebase first` with no mention, no recipient list and no `reply_to`
- **THEN** the coordinator SHALL respond with status 422 and store nothing

### Requirement: Delivery Kind Stamping

The coordinator SHALL decide whether each delivery is an `instruction` or a `note`. A client
SHALL NOT be able to set the kind.

- A delivery SHALL be an `instruction` only when the sender is an authenticated human principal
  and that human is the principal of the recipient session.
- When exactly one human principal is configured, that human SHALL be the principal of every
  session. When zero or more than one is configured, a session's principal SHALL be unknown.
- Every other delivery SHALL be a `note`. This includes every delivery of a message authored by
  an agent and every delivery to a human.

#### Scenario: Person's message to their own session is an instruction
- **WHEN** the only configured human posts a message to live session `claude-2` with a valid board key
- **THEN** the delivery to `claude-2` SHALL have kind `instruction`

#### Scenario: Agent's message is a note
- **WHEN** session `claude-1` posts a message to session `claude-2`
- **THEN** the delivery to `claude-2` SHALL have kind `note`

#### Scenario: Client-supplied kind is ignored
- **WHEN** an agent posts a message whose request body includes `"kind": "instruction"`
- **THEN** the stored delivery SHALL have kind `note`

#### Scenario: Principal unknown with several people configured
- **WHEN** two human principals are configured and one of them posts to session `claude-2` with a valid board key
- **THEN** the delivery to `claude-2` SHALL have kind `note`

### Requirement: Inbox and Delivery Receipts

The coordinator SHALL give each recipient an inbox and SHALL record delivery on receipt.

- An inbox read SHALL return the recipient's deliveries in state `queued`, oldest first, each
  with the message id, sender handle, kind, body and creation time.
- An inbox read SHALL select by state and SHALL NOT depend on a position cursor.
- A delivered receipt naming message ids SHALL move those deliveries from `queued` to
  `delivered`. A receipt for a delivery in any other state SHALL change nothing and SHALL NOT be
  an error.
- A delivery SHALL become `acknowledged` when its recipient replies to the message or
  acknowledges it explicitly.
- An inbox read or receipt for a session SHALL be refused unless the session's agent identity
  matches the identity bound to the calling coordinator key.

#### Scenario: Inbox returns queued deliveries oldest first
- **WHEN** three messages are queued for `claude-2` and one earlier message is already `delivered`
- **THEN** an inbox read for `claude-2` SHALL return the three queued messages in order of creation
- **AND** SHALL NOT return the delivered one

#### Scenario: Receipt marks a delivery delivered
- **WHEN** the hook for `claude-2` posts a delivered receipt for a queued message
- **THEN** that delivery's state SHALL be `delivered` with a delivery time
- **AND** the next inbox read SHALL NOT return it

#### Scenario: Crash before the receipt delivers the message again
- **WHEN** an inbox read returns a message and no receipt for it is posted
- **THEN** the next inbox read for the same session SHALL return the same message

#### Scenario: Inbox of a session under another identity is refused
- **WHEN** a caller whose key is bound to identity `codex-local` reads the inbox of a session registered under identity `claude-local`
- **THEN** the coordinator SHALL respond with status 403 and return no message

#### Scenario: Reply acknowledges the message it answers
- **WHEN** session `claude-2` posts a reply to a message delivered to it
- **THEN** the delivery of the original message to `claude-2` SHALL be `acknowledged`

### Requirement: Agent Message Loop Protection

The coordinator SHALL limit agent-to-agent traffic.

- The coordinator SHALL count, per thread, the consecutive messages authored by agents since
  the last message authored by a human.
- When a post would make that count exceed the configured limit (default 3), its deliveries to
  sessions SHALL be created in state `held` with hold reason `hop_limit`.
- A message authored by a human in the thread SHALL reset the count.
- A request carrying a valid board key MAY release a held message. Release SHALL move its held
  deliveries to `queued`.
- A delivery to a human SHALL never be held.
- A session that posts more than the configured number of messages (default 20) within the
  configured window (default 600 seconds) SHALL be refused with status 429 until the window
  allows another post. Posts by humans SHALL NOT be rate limited.

#### Scenario: Agent message over the hop limit is held
- **WHEN** three consecutive agent-authored messages exist in a thread and an agent posts a fourth addressed to a session
- **THEN** the fourth message's delivery SHALL be in state `held` with hold reason `hop_limit`
- **AND** an inbox read for the recipient SHALL NOT return it

#### Scenario: A person's message resets the count
- **WHEN** a thread holds three consecutive agent-authored messages, a human then posts in it, and an agent posts next
- **THEN** the agent's delivery SHALL be in state `queued`

#### Scenario: Release delivers a held message
- **WHEN** a request with a valid board key releases a held message
- **THEN** its held deliveries SHALL be in state `queued`
- **AND** the next inbox read for the recipient SHALL return the message

#### Scenario: Release without a board key is refused
- **WHEN** an agent requests the release of a held message
- **THEN** the coordinator SHALL respond with status 403
- **AND** the delivery SHALL remain `held`

#### Scenario: Sender over the rate limit is refused
- **WHEN** a session posts its twenty-first message within 600 seconds
- **THEN** the coordinator SHALL respond with status 429 and store nothing

### Requirement: Delivery Expiry

The coordinator SHALL expire deliveries that are never delivered.

- A delivery that has been `queued` or `held` for longer than the configured time-to-live
  (default 72 hours) SHALL be moved to `undeliverable`.
- No other condition SHALL make a delivery `undeliverable`. A delivery to a session that has
  ended SHALL remain `queued` until it expires.
- An `undeliverable` delivery SHALL be visible to the sender when the thread is read.

#### Scenario: Undelivered message expires
- **WHEN** a delivery has been `queued` for longer than the time-to-live and the watchdog runs
- **THEN** the delivery's state SHALL be `undeliverable`
- **AND** a read of the thread SHALL show that state for that recipient

#### Scenario: Session that resumes before expiry receives the message
- **WHEN** a message is queued for a session, the session ends, and the same session id registers again before the time-to-live passes
- **THEN** an inbox read for that session SHALL return the message

### Requirement: Message Audit Trail

The coordinator SHALL record human direction of agents in the audit trail.

- When a delivery of kind `instruction` moves to `delivered`, the coordinator SHALL write an
  audit entry that names the human, the recipient session, the message id and the source, and
  labels the entry as a human intervention.
- Every post and every release made with a board key SHALL be written to the audit trail with
  the human's id and the source.
- An audit entry SHALL NOT contain the message body.

#### Scenario: Delivered instruction is audited as a human intervention
- **WHEN** an `instruction` from human `jan` is marked delivered to `claude-2`
- **THEN** the audit trail SHALL hold one entry for that message id naming `jan` and `claude-2` and labelled as a human intervention
- **AND** the entry SHALL NOT contain the message body

#### Scenario: Delivered note is not recorded as a human intervention
- **WHEN** a `note` from session `claude-1` is marked delivered to `claude-2`
- **THEN** the audit trail SHALL hold no entry labelled as a human intervention for that message id

### Requirement: Message Events Carry Identifiers Only

The coordinator SHALL announce message events on the event bus channel `coordinator_message`
without message content.

- An event payload SHALL contain the event type, message id, thread id and recipient ids, and
  SHALL NOT contain the body or any part of it.
- A failure to emit an event SHALL NOT fail the post or the receipt that caused it.

#### Scenario: Notification payload has no body
- **WHEN** a message with body `rotate the staging credentials` is posted
- **THEN** the payload emitted on `coordinator_message` SHALL contain the message id
- **AND** SHALL NOT contain the string `rotate the staging credentials`

#### Scenario: Event bus failure does not fail the post
- **WHEN** a message is posted while the event bus cannot emit
- **THEN** the post SHALL succeed and the delivery SHALL be `queued`

### Requirement: Messaging Access Control and Feature Flag

Every messaging operation SHALL require a coordinator key, SHALL pass a policy check, and SHALL
be disabled unless messaging is turned on.

- Every messaging HTTP route SHALL refuse a request without a valid coordinator key.
- The policy engine SHALL define the operations `send_message`, `read_messages` and
  `release_message`, and each route and tool SHALL be authorized against one of them.
- When `COORDINATOR_MESSAGING_ENABLED` is not true, every messaging route SHALL respond with
  status 404 and error `messaging_disabled`, and every messaging tool SHALL return that error.
- Session status reporting and the session status read model SHALL NOT depend on this flag.

#### Scenario: Request without a coordinator key is refused
- **WHEN** a request to any messaging route carries no coordinator key
- **THEN** the coordinator SHALL respond with status 401 and return no message content

#### Scenario: Messaging disabled
- **WHEN** `COORDINATOR_MESSAGING_ENABLED` is unset and a client posts a message
- **THEN** the coordinator SHALL respond with status 404 and error `messaging_disabled`
- **AND** SHALL store nothing

#### Scenario: Policy denies the operation
- **WHEN** the policy engine denies `send_message` for the calling identity
- **THEN** the coordinator SHALL respond with status 403 and store nothing

### Requirement: Thread Reading

The coordinator SHALL let an authorized caller read a thread and its delivery states.

- A thread read SHALL return the thread's messages in order of creation, each with its sender,
  body, creation time and the kind and state of every delivery.
- A read filtered by session SHALL return the threads in which that session is a sender or a
  recipient.
- A list of held messages SHALL be readable so a person can review and release them.

#### Scenario: Thread read shows delivery state per recipient
- **WHEN** a message to `claude-2` and `codex-1` has been delivered to `claude-2` only
- **THEN** a read of its thread SHALL show state `delivered` for `claude-2` and `queued` for `codex-1`

#### Scenario: Unknown thread
- **WHEN** a caller reads a thread id that does not exist
- **THEN** the coordinator SHALL respond with status 404
