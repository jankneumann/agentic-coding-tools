## ADDED Requirements

### Requirement: Proposal Section Lint

The plan linter SHALL report a finding for every mandatory section that is
missing from, or empty in, a change's `proposal.md`. The mandatory sections
SHALL be `## Why`, `## What Changes` and `## Impact`, held in one list that
callers MAY extend with additional section names.

#### Scenario: Missing Impact section is reported

- **WHEN** the linter runs on a change whose `proposal.md` has `## Why` and
  `## What Changes` but no `## Impact` heading
- **THEN** it reports a `proposal-section` finding naming `Impact`
- **AND** it exits with status 1

#### Scenario: Caller-added section is enforced

- **WHEN** the linter runs with `--require-section "Non-Functional Requirements"`
  on a proposal that lacks that heading
- **THEN** it reports a `proposal-section` finding naming that section

### Requirement: Task Field Lint

The plan linter SHALL report a finding for every numbered task in `tasks.md`
that lacks a `**Files**` or `**Dependencies**` field, and for every verification
task (a task whose title names tests or verification) that lacks a
`**Spec scenarios**` field. Text inside HTML comments, generated blocks and fenced
code SHALL NOT be treated as tasks.

#### Scenario: Verification task without Spec scenarios is reported

- **WHEN** a task titled "Write tests for the parser" has `**Files**` and
  `**Dependencies**` but no `**Spec scenarios**` field
- **THEN** the linter reports a `task-field` finding for that task naming
  `Spec scenarios`, with the file and line of the task

#### Scenario: Task without Files is reported

- **WHEN** an implementation task has `**Dependencies**` but no `**Files**` field
- **THEN** the linter reports a `task-field` finding naming `Files`

#### Scenario: Template-shaped plan passes

- **WHEN** the linter runs on a change whose `proposal.md`, `tasks.md` and delta
  spec follow the `feature-workflow` templates with every placeholder filled
- **THEN** it reports no findings
- **AND** it exits with status 0

### Requirement: Reference Resolution

The plan linter SHALL resolve every reference a task makes. A scenario reference
`<capability>.<N>` SHALL name the N-th `#### Scenario:` (1-based, document order)
of `specs/<capability>/spec.md` in the same change; a dependency SHALL name a
numbered task in the same `tasks.md` or be `None`; a design reference `D<n>`
SHALL name a decision that appears in the change's `design.md`. Each reference
that does not resolve SHALL be reported.

#### Scenario: Unresolvable scenario reference is reported

- **WHEN** a task cites `**Spec scenarios**: parser.7` and the change's
  `specs/parser/spec.md` has three scenarios
- **THEN** the linter reports a `scenario-ref` finding naming `parser.7`

#### Scenario: Unknown dependency is reported

- **WHEN** a task declares `**Dependencies**: 4.2` and `tasks.md` has no task 4.2
- **THEN** the linter reports a `dependency-ref` finding naming `4.2`

#### Scenario: Unknown design decision is reported

- **WHEN** a task cites `**Design decisions**: D9` and `design.md` defines no D9
- **THEN** the linter reports a `design-ref` finding naming `D9`

### Requirement: Verification Task Per Requirement

The plan linter SHALL report every ADDED or MODIFIED requirement in the change's
delta specs for which no task cites at least one of that requirement's scenarios.

#### Scenario: Uncovered requirement is reported

- **WHEN** a delta spec has two requirements and the tasks cite scenarios of
  only the first
- **THEN** the linter reports a `requirement-coverage` finding naming the second
  requirement

### Requirement: Grandfather Baseline

When run over every active change, the plan linter SHALL treat findings in a
change listed in `docs/enforcement/plan-lint-baseline.txt` as warnings and all
other findings as blocking. The baseline SHALL only shrink: given a base
revision, an entry absent from the base revision's baseline SHALL be a blocking
finding. An entry naming a change that now passes or no longer exists SHALL be
reported as a warning.

#### Scenario: New failing change blocks

- **WHEN** the linter runs with `--all` and a change not in the baseline fails
- **THEN** it reports that change's findings as errors
- **AND** it exits with status 1

#### Scenario: Grandfathered failing change only warns

- **WHEN** the linter runs with `--all --github` and the only failing change is
  in the baseline
- **THEN** it prints `::warning` annotations for that change's findings
- **AND** it exits with status 0

#### Scenario: Baseline growth is rejected

- **WHEN** the linter runs with `--all --base-ref <rev>` and the baseline lists
  a change that the baseline at `<rev>` does not
- **THEN** it reports a `baseline-growth` finding naming that change
- **AND** it exits with status 1

#### Scenario: Stale baseline entry warns

- **WHEN** the baseline lists a change that passes the linter or does not exist
- **THEN** the linter reports a `baseline-stale` warning naming that entry
- **AND** the entry alone does not change the exit status

### Requirement: Planning Skills Run the Linter

`plan-feature` SHALL run the plan linter in its artifact-validation step and
`iterate-on-plan` SHALL run it in its baseline-validation and quality-check
steps, each surfacing the findings to the planner. Their `SKILL.md` edits SHALL
NOT change the line count of either file, guidance beyond the invocation SHALL
live in a `references/` file, and the Gate 1 and Gate 2 sections SHALL NOT
change.

#### Scenario: Skills invoke the installed linter

- **WHEN** a reader inspects `plan-feature` and `iterate-on-plan` `SKILL.md`
- **THEN** each invokes `plan_lint.py` through a `<skill-base-dir>`-relative path
- **AND** each links `references/plan-lint.md` for how to surface findings

#### Scenario: iterate-on-plan resolves its sibling dependency

- **WHEN** the install manifest is validated
- **THEN** `iterate-on-plan` declares `plan-feature` as a cross-skill dependency

### Requirement: Registry-Backed Plan Lint Enforcement

The enforcement registry SHALL contain a `plan-artifact-lint` row whose enforcer
is the repository gate test over active changes and whose
`proven_failing_commit` is a past commit on which `prove_enforcer.py` shows that
enforcer failing with the recorded text. The linter's tests SHALL locate change
directories through `change_dir()` and SHALL NOT pin an
`openspec/changes/<change-id>/` literal.

#### Scenario: The recorded commit is proven

- **WHEN** `scripts/prove_enforcer.py plan-artifact-lint` runs
- **THEN** it reports the rule as proven

#### Scenario: This change's own plan passes the linter

- **WHEN** the dogfood test resolves this change with `change_dir()` and lints it
- **THEN** the linter reports no findings
