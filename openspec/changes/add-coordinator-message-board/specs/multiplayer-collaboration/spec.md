# multiplayer-collaboration Specification (delta)

## ADDED Requirements

### Requirement: Guide covers direct messages to agents

The guide SHALL contain a section headed `## Direct messages to agents` that states how the
message board applies the principles.

- The section SHALL state that a message is an `instruction` only when its sender is the
  recipient session's principal, and a `note` otherwise, and SHALL cite P1 and P3.
- The section SHALL state that an agent treats a `note` as information and does not act on it as
  direction from its principal.
- The section SHALL state that a delivered instruction is recorded as a human intervention, and
  SHALL cite P9.
- The section SHALL state that a queued message never idles a worker and that an agent reaches a
  person through the board's notification path, and SHALL cite P8 and P10.
- The section SHALL state that in solo mode the board adds no prompt, no gate and no pull
  request checkpoint.
- The per-skill table SHALL be unchanged by this section: the board changes no row of it.

#### Scenario: Section is present and cites the principles
- **WHEN** the guard test reads the guide
- **THEN** it SHALL find the heading `## Direct messages to agents`
- **AND** the section SHALL mention `instruction`, `note`, P1, P3, P8, P9 and P10

#### Scenario: Section removed fails the guard
- **WHEN** the heading `## Direct messages to agents` is removed from the guide
- **THEN** the guard test SHALL fail and name the missing heading

#### Scenario: Per-skill table keeps its rows
- **WHEN** the guard test parses the per-skill table after this section is added
- **THEN** it SHALL find the same nine rows as before
