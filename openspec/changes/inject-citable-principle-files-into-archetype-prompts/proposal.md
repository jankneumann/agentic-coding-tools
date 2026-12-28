# Inject citable principle files into archetype prompts

> Parent roadmap: `verification-enforcement-discipline` (item `ri-06`)
> Change ID: `inject-citable-principle-files-into-archetype-prompts`
> Effort: M · Priority: 3 · Depends on: `ri-05` (merged)

## Why

Agents in this repository are told to "test behaviour", "fix the root cause" or
"keep it simple" in prose spread across skills, guides and
`docs/lessons-learned.md`. None of those maxims says when it applies or what a
reviewer could check in a diff to see whether it was followed. An agent cannot
show it applied one, and a reviewer cannot show it did not. The roadmap's thread is
"the absence of evidence is not a pass", and a principle with no checkable bar is
exactly that kind of absence.

ri-05 gave the repository a rule registry (`docs/enforcement/rules.yaml`) that
records which rules are enforced, and by what. Principles are the layer above it.
They are judgement calls that no single test can hold. But they can still have a
bar that is concrete enough to check, and a link to the registry row that partly
enforces them.

## What Changes

- **Principle files.** Add `docs/principles/<id>.md`, one file per principle. Each
  file has YAML frontmatter with `id` (equal to the file name), `title`,
  `applies_when` (the trigger) and `bar` (the checkable bar, at most 200
  characters). It may also have `rule`, a rules.yaml id. Below the frontmatter, a
  short body covers how to check the bar and why it exists.
  `docs/principles/README.md` documents the format. There are five seeds:
  `test-behaviour-not-wiring`, `build-the-lever`, `attack-the-premise`,
  `fix-root-causes` and `subtract-before-you-add`.
- **Principle linter.** Add `scripts/principle_files.py`. Its `check` command
  rejects a file in any of these cases:
  - a missing or empty trigger or bar;
  - a bar over the length cap;
  - an id that differs from the file name;
  - an unknown frontmatter key;
  - a malformed rule link, or a rule link to an id that is not in
    `docs/enforcement/rules.yaml`. These links resolve through ri-05's
    `enforcement_registry.load_registry`.
- **AGENTS.md index.** Add a generated one-line index of the principle files,
  between `<!-- GENERATED: begin principles-index -->` markers, kept current with
  `render --write` and checked with `render --check`. AGENTS.md has a 120-line
  budget, so the index adds two lines to the existing Rule Enforcement section
  instead of adding a new section.
- **Archetype injection.** Archetypes in `agent-coordinator/archetypes.yaml`
  (schema version 5) can declare a `principles:` list. When the file loads, each
  id is resolved to its file's bar, and an unknown id fails the load, naming the
  archetype. `_resolve_archetype_for_phase_static` appends a compact block (a
  pointer and the bar for each principle) right after the procedure-mode
  sentence. That is the composition point PROCEDURE_MODE_SENTENCES already uses,
  and the block is not appended anywhere else. The block has a fixed character
  budget, enforced when the file loads and pinned by a size-budget test. The
  coordinator image copies `docs/principles/` so the container resolves the same
  bars.
- **Session-log citations.** A Decision can cite principles with an inline
  `` `principle: <id>` `` span. `phase_record.Decision` gains a `principles`
  field that survives a markdown round trip, and the phase-record JSON schema
  gains a matching optional property. The `scripts/principle_files.py citations`
  command fails when a cited id has no principle file. When it is given the
  session's transcript, it also fails when the session never read the cited file.
  CI runs `check`, `render --check` and `citations --all` in the existing
  `enforcement-proofs` job.

## Approaches Considered

### Approach 1: Markdown files with frontmatter, a root-scripts linter, bars resolved when the coordinator loads (Recommended)

Principle files are markdown with YAML frontmatter, so people read them and
scripts parse them. The linter, the AGENTS.md index renderer and the citation
validator share one module under `scripts/`, next to ri-05's registry module.
The coordinator resolves each archetype's principle ids to bars once, when it
loads archetypes.yaml, and the static resolver only concatenates text.

- **Pros**: one source of truth per principle. The roster fails loudly on a
  typo. Resolution adds no file I/O. It follows ri-05's layout (CLI module plus
  tests under `skills/tests/`, CI job), so nothing new is shipped to consumer
  installs.
- **Cons**: the container must copy `docs/principles/`. The coordinator needs a
  small second frontmatter reader, because it cannot import root `scripts/`.
- **Effort**: M

### Approach 2: Bars inlined in archetypes.yaml

Write each principle's id and bar directly into archetypes.yaml, and keep the
markdown files as prose only.

- **Pros**: no change to the image. The coordinator stays self-contained.
- **Cons**: every bar is stored twice, once in the file and once in the roster,
  so a drift test is needed to keep them in step. Editing a principle means
  editing two files.
- **Effort**: S

### Approach 3: A principles registry in YAML (`docs/principles/principles.yaml`)

Keep one YAML list of principles, and use markdown files only for the long
prose.

- **Pros**: one parse. It mirrors rules.yaml.
- **Cons**: the roadmap names `docs/principles/<id>.md` as the citable unit.
  Splitting each principle across two files invites the same drift as
  Approach 2.
- **Effort**: S

### Recommended

Approach 1. The bar lives once, in the file an agent is told to read. The cost is
one Dockerfile COPY line and a 40-line frontmatter reader.

### Selected Approach

Approach 1, selected under the operator's roadmap-altitude approval
(`gate-decision:e1406a51-919f-4024-9139-8e6ab599cd57`), which covers Gate 1 for
this item. No modifications requested.

## Impact

- **New**:
  - `docs/principles/README.md`, plus five `docs/principles/<id>.md` files.
  - `scripts/principle_files.py`.
  - `agent-coordinator/src/principle_pointers.py`.
  - `skills/tests/principles/`.
  - `agent-coordinator/tests/test_archetype_principles.py`.
- **Modified**:
  - `agent-coordinator/archetypes.yaml` (schema 5, `principles:` lists).
  - `agent-coordinator/src/agents_config.py` (schema, loader, the one injection
    point).
  - `agent-coordinator/Dockerfile` (COPY `docs/principles/`).
  - Both copies of `archetypes.schema.json`.
  - `skills/session-log/scripts/phase_record.py` and `skills/session-log/SKILL.md`.
  - `openspec/contracts/phase-record/schemas/phase-record.schema.json`.
  - `AGENTS.md`, adding two lines to Rule Enforcement.
  - `skills/pyproject.toml` (testpaths).
  - `.github/workflows/ci.yml`, adding three steps in `enforcement-proofs`.
- **Unchanged on purpose**:
  - `docs/enforcement/rules.yaml`. No new rows, which keeps the sibling ri-07
    merge small. Principle links point only at existing rows.
  - The `/archetypes/resolve_for_phase` response shape. Principles arrive inside
    `system_prompt`, and no new field is added.
- **Out of scope**:
  - Moving AGENTS.md's linked guides into principle files.
  - A write-time hook in `PhaseRecord.write_both`.
  - Mining transcripts for uncited principle use.
  - Registry rows for this change's own guards. Their failing commits would be
    branch SHAs that the rebase merge rewrites; this is a follow-up.

## Acceptance Outcomes

- A test enforces that each principle file has its trigger, checkable bar and well-formed optional rule link, rejects one with no checkable bar, and rejects a rule link to an id not in docs/enforcement/rules.yaml.
- Resolving an archetype with a principles list yields a system prompt containing each principle's id and bar, and a size-budget test bounds the added text.
- A session-log decision citing a non-existent principle id fails validation.
- AGENTS.md indexes the principle files.
