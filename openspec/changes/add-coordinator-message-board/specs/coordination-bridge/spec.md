# coordination-bridge Specification (delta)

## ADDED Requirements

### Requirement: Messaging Bridge Helpers

The coordination bridge SHALL provide helpers for board messaging and a capability flag that
states whether messaging is available.

- The bridge SHALL define the capability flag `CAN_MESSAGE`. The flag SHALL be true only when
  the coordinator answers the messaging probe with a status other than 404.
- The bridge SHALL provide `try_send_message`, `try_check_inbox` and `try_ack_message`. Each
  SHALL return the bridge's uniform helper envelope.
- A helper SHALL return a skipped envelope, without raising, when the coordinator is
  unavailable, when `CAN_MESSAGE` is false, or when the request fails.
- The helpers SHALL NOT send a board key. A message sent through the bridge SHALL be an agent
  message.

#### Scenario: Messaging enabled on the coordinator
- **WHEN** the coordinator is reachable with messaging enabled and capabilities are detected
- **THEN** `CAN_MESSAGE` SHALL be true
- **AND** `try_send_message` with a body addressed to a live session SHALL return a success envelope carrying the message id

#### Scenario: Messaging disabled on the coordinator
- **WHEN** the coordinator answers the messaging probe with status 404
- **THEN** `CAN_MESSAGE` SHALL be false
- **AND** `try_send_message` SHALL return a skipped envelope without making a post

#### Scenario: Coordinator unreachable
- **WHEN** the coordinator cannot be reached and a skill calls `try_check_inbox`
- **THEN** the helper SHALL return a skipped envelope and SHALL NOT raise
