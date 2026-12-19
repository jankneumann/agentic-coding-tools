# agent-identity Specification (delta)

## ADDED Requirements

### Requirement: Board Key Bound To A Human Principal

The coordinator SHALL identify a person on board messaging routes by a board key that is bound
to one configured human principal.

- `COORDINATION_BOARD_KEYS` SHALL map a human principal id to the SHA-256 digest of that
  person's board key. The coordinator SHALL NOT store or log a board key in clear text.
- A board key SHALL be sent in the `X-Board-Key` header, in addition to a valid coordinator key.
  A board key alone SHALL NOT authenticate a request.
- A request that carries a board key matching a configured digest SHALL be treated as posted by
  that human. The comparison SHALL take constant time.
- A request that carries a board key matching no digest SHALL be refused with status 403. It
  SHALL NOT be processed as an agent request.
- A board key SHALL identify a person for board messaging routes only. It SHALL grant no access
  to any other route and SHALL NOT change the agent identity bound to the coordinator key.
- The coordinator SHALL refuse to start when `COORDINATION_BOARD_KEYS` names an id that is not a
  configured human principal.
- `coordination-cli board-key new --human <id>` SHALL generate a key, print it once and print
  the digest entry to add to the configuration.
- The command line SHALL read the board key from a file and SHALL refuse a key file that is
  readable by group or others. It SHALL NOT read the board key from the value of an environment
  variable.
- A human principal SHALL remain outside agent runtime state: a board key SHALL NOT appear in
  any agent profile, generated agent environment or API-key identity map.

#### Scenario: Valid board key identifies the person
- **WHEN** a request to post a message carries a valid coordinator key and the board key configured for `jan`
- **THEN** the stored message's sender SHALL be human `jan`

#### Scenario: Unknown board key is refused, not downgraded
- **WHEN** a request to post a message carries a valid coordinator key and a board key that matches no configured digest
- **THEN** the coordinator SHALL respond with status 403
- **AND** SHALL store nothing

#### Scenario: Board key without a coordinator key
- **WHEN** a request carries a valid board key and no coordinator key
- **THEN** the coordinator SHALL respond with status 401

#### Scenario: Board key on another route grants nothing
- **WHEN** a request to a route outside board messaging carries a valid board key
- **THEN** the route SHALL authorize the request exactly as it would without the header

#### Scenario: Configuration names an unknown person
- **WHEN** the coordinator starts with `COORDINATION_BOARD_KEYS` naming `alex` and no human principal `alex` is configured
- **THEN** startup SHALL fail with an error that names `alex`

#### Scenario: Key file readable by others is refused
- **WHEN** a person runs `coordination-cli msg send` and the board key file has mode 0644
- **THEN** the command SHALL exit with a non-zero status, state that the file's permissions are too open, and send nothing

#### Scenario: Agent environment carries no board key
- **WHEN** the agent environment for any configured agent is generated
- **THEN** the output SHALL contain no board key and no board key digest

### Requirement: Session Handles Share The Principal Namespace

A session handle SHALL NOT collide with the name of a configured principal.

- The coordinator SHALL NOT assign a handle equal to a configured human principal id or a
  configured agent name.
- A mention SHALL resolve to at most one recipient: a live session's handle or a human
  principal id.

#### Scenario: Generated handle skips a configured name
- **WHEN** an agent named `claude-1` is configured and the first `claude_code` session registers
- **THEN** the session's handle SHALL NOT be `claude-1`

#### Scenario: Mention of a human id resolves to the person
- **WHEN** `jan` is a configured human principal and a session posts `@jan the migration is ready for review`
- **THEN** the message SHALL have exactly one delivery, to human `jan`
