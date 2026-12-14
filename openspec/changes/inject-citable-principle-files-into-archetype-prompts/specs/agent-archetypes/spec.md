## ADDED Requirements

### Requirement: Archetype principle injection

An archetype in `agent-coordinator/archetypes.yaml` (schema version 5) MAY
declare a `principles` list of unique principle ids.

When the coordinator loads archetypes, it SHALL resolve each id to the `bar` of
`docs/principles/<id>.md`. The load MUST fail, naming the archetype and the id,
when a listed id has no principle file.

Phase-archetype resolution SHALL append a principles block to the resolved
system prompt. The block goes immediately after the procedure-mode sentence, at
the same composition point, and nowhere else. It names each principle's id and
bar, and it tells the agent to read `docs/principles/<id>.md` before citing the
principle. An archetype without principles SHALL resolve to the same system
prompt as before this change.

#### Scenario: Resolved prompt carries each principle's id and bar

- **WHEN** a phase that maps to an archetype with a principles list is resolved
- **THEN** the resolved `system_prompt` contains, for each listed principle, its id and the bar text from its file
- **AND** the principles block follows the procedure-mode sentence

#### Scenario: Archetype without principles is unchanged

- **WHEN** a phase that maps to an archetype with no principles list is resolved
- **THEN** the resolved `system_prompt` equals the archetype's system prompt plus its procedure-mode sentence, with no principles block

#### Scenario: Unknown principle id fails the load

- **WHEN** archetypes.yaml lists a principle id with no `docs/principles/<id>.md`
- **THEN** loading the archetypes file raises an error naming the archetype and the id

### Requirement: Principles block size budget

The principles block appended to any archetype's resolved prompt SHALL be at
most 1200 characters (`PRINCIPLES_BLOCK_BUDGET_CHARS`). Loading an
archetypes file in which any archetype's block exceeds the budget MUST fail,
naming the archetype.

#### Scenario: Shipped roster stays within the budget

- **WHEN** every phase in the shipped archetypes.yaml is resolved
- **THEN** the text that principles add to each resolved prompt is at most 1200 characters

#### Scenario: Over-budget roster is rejected

- **WHEN** an archetype lists principles whose rendered block exceeds 1200 characters
- **THEN** loading the archetypes file raises an error naming the archetype and the budget
