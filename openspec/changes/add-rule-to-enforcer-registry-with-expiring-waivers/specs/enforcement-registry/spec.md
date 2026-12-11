## ADDED Requirements

### Requirement: Rule registry

The repository SHALL keep a rule registry at `docs/enforcement/rules.yaml` with
`schema_version: 1` and one row per project rule. Each row MUST carry exactly the
keys `id`, `statement`, `level`, `enforcer`, `proven_failing_commit`, `source`,
and optionally `prove`. `id` MUST be unique kebab-case. `level` MUST be one of
`architecture`, `types`, `lint`, `test`, `docs`. `source` MUST name an existing
repository file.

#### Scenario: Valid registry passes the guard

- **WHEN** every row has the required keys, a known level, a unique kebab-case id and an existing source
- **THEN** the registry guard reports no violations

#### Scenario: Unknown key is rejected

- **WHEN** a row carries a key outside the closed set, such as `corrections`
- **THEN** the registry guard reports a violation naming the row and the key

#### Scenario: Duplicate id is rejected

- **WHEN** two rows share an `id`
- **THEN** the registry guard reports a duplicate-id violation

### Requirement: Registry-backed rows name a real enforcer and failing commit

For every row whose level is not `docs`, the registry guard SHALL fail when the
`enforcer` path does not exist in the repository or when `proven_failing_commit`
is missing or is not a full 40-character hexadecimal SHA. The guard MUST ship
with a self-test that feeds it a violating registry and asserts the violation is
reported.

#### Scenario: Missing enforcer path fails the guard

- **WHEN** a `test`-level row names an enforcer file that does not exist
- **THEN** the registry guard reports a violation naming the row and the path

#### Scenario: Missing failing commit fails the guard

- **WHEN** a `lint`-level row has no `proven_failing_commit`
- **THEN** the registry guard reports a violation naming the row

#### Scenario: Docs-level row needs no enforcer

- **WHEN** a `docs`-level row has a null enforcer and a null failing commit
- **THEN** the registry guard reports no violation for that row

### Requirement: Prove an enforcer fails on its recorded commit

The repository SHALL provide `prove_enforcer <rule-id>` (and `--all`), which
exports the row's `proven_failing_commit` into a scratch directory without
creating a worktree, overlays the current enforcer and the row's declared support
files, and runs the enforcer with pytest. The proof MUST pass only when pytest
exits with code 1 and, when the row declares `prove.expect`, that text appears in
the output. A pass, a collection error, no collected tests, or a commit absent
from the local history MUST be reported as a failed proof.

#### Scenario: Enforcer fails on the recorded commit

- **WHEN** `prove_enforcer` runs for a rule whose enforcer fails on the recorded commit with the expected text
- **THEN** the proof succeeds and the command exits 0

#### Scenario: Enforcer passes on the recorded commit

- **WHEN** the enforcer passes on the recorded commit
- **THEN** the proof fails and the command exits non-zero

#### Scenario: Enforcer cannot be collected

- **WHEN** pytest exits with a collection or usage error on the recorded commit
- **THEN** the proof fails rather than counting the error as detection

#### Scenario: Every seeded rule is proven

- **WHEN** `prove_enforcer --all` runs with full history
- **THEN** every non-docs row, including openspec-path-stability, ci-test-coverage and skill-loader-frontmatter, is proven to fail on its recorded commit

### Requirement: Generated rule table in AGENTS.md

`AGENTS.md` SHALL contain a rule-to-enforcer table between
`<!-- GENERATED: begin enforcement-rules -->` and
`<!-- GENERATED: end enforcement-rules -->`, rendered from the registry with one
row per rule. A drift check MUST fail when the block differs from a fresh render.

#### Scenario: Table matches the registry

- **WHEN** the block equals the render of the current registry
- **THEN** the drift check passes

#### Scenario: Table drifts from the registry

- **WHEN** a registry row is added, removed or edited without regenerating the block
- **THEN** the drift check fails and names the regeneration command

### Requirement: Line-level waivers with expiry

The repository SHALL accept line-level waivers of the form
`enforcement-waiver: rule=<id> expires=<YYYY-MM-DD> approver=<who> reason=<text>`.
A waiver SHALL cover its own line, or the next line when the comment stands alone.
The waiver guard MUST fail on any waiver whose expiry date is before today, whose
expiry is missing or malformed, whose `reason` or `approver` is missing or empty,
or whose rule id is not in the registry. An invalid waiver MUST NOT suppress any
finding.

#### Scenario: Expired waiver fails the guard

- **WHEN** a waiver's `expires` date is before today
- **THEN** the waiver guard reports it as expired

#### Scenario: Waiver without a reason fails the guard

- **WHEN** a waiver omits `reason` or leaves it empty
- **THEN** the waiver guard reports the missing reason

#### Scenario: Waiver without an approver fails the guard

- **WHEN** a waiver omits `approver`
- **THEN** the waiver guard reports the missing approver

#### Scenario: Valid waiver suppresses one finding

- **WHEN** the openspec-path-stability guard finds a pinned change path on a line covered by a valid waiver for that rule
- **THEN** the guard does not report that line, and still reports unwaived lines

### Requirement: Escalation interface without a correction store

The registry SHALL document the escalation rule — a `docs`-level rule corrected
twice is flagged for promotion — as an interface that intervention records
consume by citing a rule `id`. The registry MUST NOT store corrections or mine
them; it MAY expose a pure predicate that takes a caller-supplied correction count.

#### Scenario: Escalation rule is declared

- **WHEN** the registry is loaded
- **THEN** it declares the escalation threshold of 2 for the `docs` level and the `rule_id` citation interface

#### Scenario: Promotion predicate

- **WHEN** a caller asks whether a docs-level rule with 2 recorded corrections is due for promotion
- **THEN** the predicate answers yes, and answers no for 1 correction or for a non-docs rule

#### Scenario: Registry rejects a correction store

- **WHEN** a row or the top level gains a corrections field
- **THEN** the registry guard rejects it as an unknown key
