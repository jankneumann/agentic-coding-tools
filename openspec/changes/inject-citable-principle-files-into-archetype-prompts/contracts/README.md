# Contracts: inject-citable-principle-files-into-archetype-prompts

None of the contract sub-types apply to this change:

- **OpenAPI:** none. `/archetypes/resolve_for_phase` keeps its response shape.
  Principles arrive inside the existing `system_prompt` string.
- **Database:** none.
- **Events:** none.

This change introduces four interfaces:

- the principle-file frontmatter: closed keys `id`, `title`, `applies_when`, `bar`,
  and `rule`
- the `principles:` field in archetypes.yaml (schema version 5)
- the `` `principle: <id>` `` session-log tag span, with its optional
  `Decision.principles` schema property
- the `scripts/principle_files.py` CLI

They are specified in `specs/principle-files/spec.md` and
`specs/agent-archetypes/spec.md`. Readers will find them documented in
`docs/principles/README.md`. They are pinned by `skills/tests/principles/` and
`agent-coordinator/tests/test_archetype_principles.py`. The two machine-readable
schemas affected already exist and are amended in place:
`openspec/schemas/archetypes.schema.json` and
`openspec/contracts/phase-record/schemas/phase-record.schema.json`.
