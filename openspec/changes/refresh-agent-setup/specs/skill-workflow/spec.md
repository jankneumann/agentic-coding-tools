## ADDED Requirements

### Requirement: Skill catalogue and inventory agree on visibility

The toolkit SHALL list each canonical skill once in the catalogue. Valid
definitions without explicit visibility SHALL default to public in the
generated inventory. Internal helpers SHALL carry both the toolkit and
Claude Code visibility flags.

#### Scenario: Public and internal discovery

- **WHEN** the catalogue and inventory are checked against canonical definitions
- **THEN** public skills include valid definitions with omitted visibility
- **AND** helpers have both visibility flags set to false and are marked internal

### Requirement: MCP registration has explicit scope

The Langfuse installer SHALL target the Claude project by default, register
user clients only when selected and reference credentials from the environment.
The coordinator registration SHALL work from another directory without echoing
a DSN. The profile switcher SHALL require an explicit server selection.

#### Scenario: Install the default template twice

- **WHEN** an operator reruns the installer without client flags
- **THEN** only the project Langfuse entry is updated and other servers remain intact
- **AND** the stored credential reference contains no resolved key

#### Scenario: Select additional clients

- **WHEN** the operator selects Codex or Grok
- **THEN** each selected CLI receives an environment reference and the chosen endpoint

#### Scenario: Register or switch a coordinator client

- **WHEN** an operator registers a local coordinator through the Makefile
- **THEN** the selected client receives an absolute launcher path without printing the DSN
- **AND** a profile switch with no target fails before replacing any server

### Requirement: Session tracing requires explicit opt-in

The Langfuse Stop wrapper SHALL check the tracing toggle before retrieving
credentials or invoking the tracer.

#### Scenario: Keys present with tracing disabled

- **WHEN** the variable LANGFUSE_ENABLED is unset or false
- **THEN** the wrapper exits successfully without fetching credentials or tracing
- **AND** an explicit true setting permits tracing with configured credentials
