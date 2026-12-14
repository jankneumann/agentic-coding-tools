## ADDED Requirements

### Requirement: Principle file format

The repository SHALL keep each principle in its own file,
`docs/principles/<id>.md`. The file MUST open with YAML frontmatter carrying
exactly these keys: `id`, `title`, `applies_when`, `bar` and, optionally,
`rule`.

- `id` MUST be kebab-case and MUST equal the file stem.
- `applies_when` (the trigger) MUST be a non-empty string.
- `bar` (the checkable bar) MUST be a non-empty string of at most 200 characters.
- `rule`, when present, MUST be a kebab-case id of a row in
  `docs/enforcement/rules.yaml`.

`docs/principles/README.md` documents the format and is not itself a principle.

#### Scenario: Seeded principle files pass the linter

- **WHEN** `scripts/principle_files.py check` runs on the repository
- **THEN** it exits 0
- **AND** the files for `test-behaviour-not-wiring`, `build-the-lever`, `attack-the-premise`, `fix-root-causes` and `subtract-before-you-add` are among those checked

#### Scenario: File with no checkable bar is rejected

- **WHEN** a principle file's frontmatter has no `bar`, or an empty one
- **THEN** the linter exits 1
- **AND** it reports a violation naming the file and the missing bar

#### Scenario: File with no trigger is rejected

- **WHEN** a principle file's frontmatter has no `applies_when`, or an empty one
- **THEN** the linter exits 1
- **AND** it reports a violation naming the file and the missing trigger

#### Scenario: Rule link to an unknown registry id is rejected

- **WHEN** a principle file's `rule` names an id that has no row in `docs/enforcement/rules.yaml`
- **THEN** the linter exits 1
- **AND** it reports a violation naming the file and the unknown rule id

#### Scenario: Malformed rule link is rejected

- **WHEN** a principle file's `rule` is not a kebab-case string
- **THEN** the linter exits 1
- **AND** it reports a malformed-rule violation

#### Scenario: Id that differs from the file name is rejected

- **WHEN** `docs/principles/foo.md` declares `id: bar`
- **THEN** the linter exits 1
- **AND** it reports an id/file-name mismatch

#### Scenario: Unknown frontmatter key is rejected

- **WHEN** a principle file's frontmatter carries a key outside the closed set
- **THEN** the linter exits 1
- **AND** it reports a violation naming the key

### Requirement: AGENTS.md principle index

AGENTS.md SHALL carry a generated index that links every principle file. The
index sits between the markers `<!-- GENERATED: begin principles-index -->` and
`<!-- GENERATED: end principles-index -->`. `scripts/principle_files.py render
--write` regenerates it, and `render --check` exits 1 when the index differs from
what the principle files would generate.

#### Scenario: Index lists every principle file

- **WHEN** `render --check` runs on the repository
- **THEN** it exits 0
- **AND** the AGENTS.md block holds a link to `docs/principles/<id>.md` for every principle file, and none to a missing file

#### Scenario: Stale index is reported

- **WHEN** a principle file exists that the AGENTS.md index does not list
- **THEN** `render --check` exits 1
- **AND** it names AGENTS.md as out of date

### Requirement: Session-log principle citations

A session-log Decision MAY cite principles with inline tag spans of the form
`` `principle: <id>` ``. The phase-record `Decision` model SHALL carry the cited
ids in a `principles` list that survives a markdown render-then-parse round trip.

`scripts/principle_files.py citations` SHALL fail when a cited id has no
principle file. When it is given the session's transcript, it SHALL also fail
when no tool call in that transcript referenced `docs/principles/<id>.md`.
Without a transcript, the command SHALL report that the read check was not
evaluated.

#### Scenario: Citation of a non-existent principle fails validation

- **WHEN** a session-log Decision line carries `` `principle: no-such-principle` ``
- **THEN** `citations` exits 1
- **AND** it reports the phase, the decision title and the unknown id

#### Scenario: Citation of an existing principle passes the existence check

- **WHEN** a session-log Decision line carries `` `principle: fix-root-causes` ``
- **AND** no transcript is given
- **THEN** `citations` exits 0
- **AND** it reports that the read-in-session check was not evaluated

#### Scenario: Citation of a principle not read in the session fails

- **WHEN** a Decision cites `fix-root-causes`
- **AND** the given transcript has no tool call that references `docs/principles/fix-root-causes.md`
- **THEN** `citations` exits 1
- **AND** it reports the id as cited but not read

#### Scenario: Citation of a principle read in the session passes

- **WHEN** a Decision cites `fix-root-causes`
- **AND** the given transcript has a tool call whose input references `docs/principles/fix-root-causes.md`
- **THEN** `citations` exits 0

#### Scenario: Principles round-trip through the phase record

- **WHEN** a `PhaseRecord` whose Decision has `principles: ["fix-root-causes"]` is rendered to markdown and parsed back
- **THEN** the parsed Decision has `principles == ["fix-root-causes"]`
