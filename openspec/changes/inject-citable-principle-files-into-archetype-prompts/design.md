# Design: Inject citable principle files into archetype prompts

## Context

ri-05 added `docs/enforcement/rules.yaml`, `scripts/enforcement_registry.py`
(check, render, waivers, prove), and a generated rule table in AGENTS.md.
ri-06 adds the layer above that registry. Each principle is one small file with a
trigger and a checkable bar. Archetype prompts carry a pointer to the file plus
the bar, and session-log decisions can cite principles by id.

Capabilities:
- `principle-files` (new): the file format, the linter, the AGENTS.md index, and
  citation validation.
- `agent-archetypes` (existing): the `principles:` field and the injection.

## Goals

- Each principle states when it applies and a bar that a reviewer or a script can
  check in a diff.
- Prompt text added by principles is small and bounded by a tested budget.
- Every citation can be checked: the id must exist, and, given a transcript, the
  file must have been read in that session.

## Non-Goals

- Relocating AGENTS.md guides or `docs/lessons-learned.md` into principle files.
- New rows in `docs/enforcement/rules.yaml`. The sibling ri-07 also edits that
  file, so this change leaves it alone.
- Enforcing citations at write time inside `PhaseRecord.write_both`, or mining
  transcripts for principles that were applied but not cited.
- A new API field on `/archetypes/resolve_for_phase`.

## Decisions

### D1: Principle file format: YAML frontmatter plus a short body

```markdown
---
id: fix-root-causes            # equals the file stem; kebab-case (enforcement_registry.ID_RE)
title: Fix root causes
applies_when: <one sentence: the situation that triggers the principle>
bar: <one sentence, <= 200 chars: what a reviewer or script checks in the diff>
rule: <optional rules.yaml id>
---

# Fix root causes

## When it applies
## The bar
## How to check
## Why
```

- The frontmatter keys are a closed set: `id`, `title`, `applies_when`, `bar`,
  `rule`. Any other key is rejected, because unknown keys are how a format
  quietly grows a second data store. ri-05 rejects them for the same reason.
- The body headings are guidance. The linter does not require them.
- The bar has a 200-character cap (`BAR_MAX_CHARS`). That keeps the injected
  block small, and it forces the bar to be a check, not an essay.

### D2: One linter module, `scripts/principle_files.py`, beside the registry

- Subcommands:
  - `check`: validates the format.
  - `render [--check|--write]`: prints, checks, or writes the AGENTS.md index.
  - `citations <session-log> [--phase NAME] [--transcript JSONL]`, and
    `citations --all`.
- Exit codes match ri-05: 0 clean, 1 violations, 2 usage error.
- The module imports `enforcement_registry` by file path, the same way ri-05's
  tests load it. It reuses `ID_RE`, `load_registry` and `rules_of`, so a rule
  link resolves against exactly what ri-05 validates.
- Tests live in `skills/tests/principles/` and load the module by path through a
  conftest, as ri-05 does.
- The tree is added to `skills/pyproject.toml` testpaths, which satisfies the
  ci-test-coverage guard.

### D3: AGENTS.md index is one generated line inside Rule Enforcement

- AGENTS.md is capped at 120 lines by `test_claude_md_restructure.py`. It has
  116 today, and ri-07 adds table rows in parallel.
- The index therefore costs two lines, placed after the Rule Enforcement
  section's "See ..." line:
  - a one-sentence description;
  - one line holding the inline markers
    `<!-- GENERATED: begin principles-index -->…<!-- GENERATED: end principles-index -->`
    around `·`-separated links.
- Placing it there keeps it away from the bottom of the enforcement table, where
  ri-07 inserts rows, so the two edits do not collide.
- A new section would cost four lines and leave ri-07 no headroom.

### D4: Archetype `principles:` list, resolved to bars at load time

- archetypes.yaml moves to `schema_version: 5`. Each archetype gets an optional
  `principles` field: an array of unique kebab-case strings.
- Both JSON schema copies are updated together:
  - `openspec/schemas/archetypes.schema.json`
  - `skills/autopilot/install_assets/...`
- `_parse_archetypes_file` resolves each id to its bar through a new module,
  `src/principle_pointers.py`, and stores
  `ArchetypeConfig.principles: tuple[PrinciplePointer, ...]`.
  `PrinciplePointer` holds `id` and `bar`.
- The load fails loudly, naming the archetype and the id, in two cases:
  - an id has no principle file;
  - the principles directory cannot be found while an archetype lists
    principles.
- The load fails the same way when the archetype's rendered block exceeds the
  budget (D5).
- A roster that lists no principles never touches the filesystem. Every existing
  test roster and consumer roster keeps working unchanged.
- The principles directory is found in this order:
  1. the `COORDINATOR_PRINCIPLES_DIR` environment variable;
  2. `<coordinator root>/docs/principles`, the parent of `src/`. In the container
     that is `/app/docs/principles`;
  3. `<coordinator root>/../docs/principles` (the repository).

  The lookup is relative to the coordinator module, not to the archetypes file,
  because the principles ship with the coordinator code. Tests in
  `test_agents_config.py` copy the real roster into `tmp_path` and load it from
  there. A lookup relative to the file would fail for them. This was found
  during PLAN_ITERATE.
- The Dockerfile adds `COPY docs/principles/ /app/docs/principles/`. The build
  context is the repository root, and no root `.dockerignore` excludes `docs/`.
- A second frontmatter reader is needed because root `scripts/` is not in the
  image. The coordinator reader is deliberately minimal: it reads only `id` and
  `bar`, and `scripts/principle_files.py check` remains the authority on the
  format.

### D5: Injection at the procedure-mode composition point, with a budget

The text is appended in `_resolve_archetype_for_phase_static`, right after the
procedure-mode sentence. Nothing else appends it, so adaptive routing (which
copies `static.system_prompt`) and every caller get the same text. The block:

```
Principles (read docs/principles/<id>.md before citing one as `principle: <id>` in a session-log decision):
- <id>: <bar>
```

- An archetype with no principles resolves byte-identically to before.
- The block length is capped at `PRINCIPLES_BLOCK_BUDGET_CHARS = 1200`. That fits
  four principles at the 200-character bar cap, plus the header.
  `principles_block()` renders the block, and `principles_block_violation()`
  checks it.
- The size-budget test covers both directions:
  - every real archetype's added text is within the budget;
  - a synthetic over-budget roster fails the load.
- Seed assignment:
  - architect: attack-the-premise, subtract-before-you-add, build-the-lever
  - analyst: attack-the-premise
  - implementer: test-behaviour-not-wiring, fix-root-causes, build-the-lever,
    subtract-before-you-add
  - reviewer: test-behaviour-not-wiring, fix-root-causes, subtract-before-you-add
  - validator: test-behaviour-not-wiring
  - runner, documenter, supervisor, gatekeeper: none. The runner is verbatim and
    economy tier, and an existing test asserts that its prompt ends with the
    procedure sentence.

### D6: Citations are `principle:` tag spans on Decision lines

- Syntax: `` `principle: <id>` ``, one span per id. It goes after the title,
  alongside `architectural:` and `supersedes:`. The existing `_DECISION_LINE_RE`
  and `_TAG_SPAN_RE` already accept it.
- `Decision` gains `principles: list[str]`. Rendering emits the spans after the
  existing tags, and parsing collects them, so the markdown round trip holds.
- `to_handoff_payload` omits the key when the list is empty, so existing handoff
  payloads and fixtures are unchanged. `from_handoff_payload` accepts the key.
- The phase-record schema's `Decision` gets an optional `principles` array of
  kebab-case strings, and keeps `additionalProperties: false`.

### D7: Citation validation, existence always and read-in-session when a transcript is given

`citations` parses every `## Phase:` entry, or one entry with `--phase`. It
collects the `principle:` spans on Decision lines and fails in two cases:

- **Unknown id.** No `docs/principles/<id>.md` exists. This check always runs.
  It covers acceptance outcome 3, and `--all` runs it in CI over every
  `openspec/changes/**/session-log.md`.
- **Not read.** With `--transcript <jsonl>`, the session never read the file. A
  read is a tool-call event whose input mentions `docs/principles/<id>.md`.
  - Events counted: Claude Code `tool_use` blocks, Codex `function_call` and
    `custom_tool_call` items, and normalized `tool_use` content blocks.
  - The bar in the system prompt does not count. The prompt tells the agent to
    read the file before citing it.

Without a transcript, the command prints that the read check was not evaluated,
so a pass never implies a read check that did not run. CI has no transcripts, so
the read check is a local and agent-run gate. This limit is recorded as an open
question, not hidden.

### D8: Principle-to-rule links

- Only `test-behaviour-not-wiring` links a rule: `vacuous-worker-result-rejected`.
  A work-package result whose verification is empty proves nothing, which is the
  same failure as a test that would pass with stubbed imports.
- The other four principles have no registry-backed enforcer today. Their files
  say so, and promoting one is left to the registry's escalation interface.

## Risks

- **Container drift.** If the image omitted `docs/principles/`, the coordinator
  would fail to load archetypes.yaml. `test_archetype_principles.py` asserts the Dockerfile
  COPY line, and the load error names the directories it searched.
- **Merge order with ri-07.** The two changes touch disjoint AGENTS.md hunks, and
  ri-06 adds no rules.yaml rows. If ri-07 lands first and pushes AGENTS.md past
  120 lines, the second change to land compacts it.
- **Unread citations slipping past CI.** CI checks existence only. The read check
  depends on the agent running `citations --transcript`, so the session-log
  SKILL.md documents that step.
