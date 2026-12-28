## MODIFIED Requirements

### Requirement: Missing Validation Report Blocks Readiness

The expedite readiness check SHALL report the `validation_report` check as `fail`
when no `validation-report.md` exists at any probed path, and the overall verdict
SHALL be BLOCKED (exit code 1). The probed paths are, in order,
`openspec/changes/<change-id>/validation-report.md`,
`openspec/changes/<change-id>/reports/validation-report.md`, and
`.git-worktrees/<change-id>/openspec/changes/<change-id>/validation-report.md` (where
`/validate-feature` writes the report inside the change's worktree), each relative to
the repo root. The failing check's `detail` MUST name every path
that was probed, and its `action` MUST direct the operator to run `/validate-feature`.
A `skip` status MUST NOT be produced for the `validation_report` check.

Each probed path SHALL be classified exactly once, through the shared report reader,
as missing, unreadable, or readable. A path is missing only when nothing exists there,
not even a symbolic link. A symbolic link SHALL be followed when it ends at a regular
file. A validation report that exists but cannot be read or evaluated as a regular
text file (for example, it is not valid UTF-8, the path is a directory, a FIFO or a
device, a dangling or looping symbolic link, larger than the size cap, or permission
is denied) SHALL be unreadable, which is present and not missing, and SHALL make the
`validation_report` check `fail`, with a `detail` that names the reason. The first
probed path that is not missing SHALL be the one evaluated; a later path MUST NOT be
substituted for an unreadable earlier one. Reaching a verdict on a non-regular file
MUST NOT block on that file: the check SHALL complete without reading from a FIFO or
device. The report text evaluated by the pre-merge gate SHALL be the text read by
that single classification, so a file replaced after the probe cannot change the
verdict.

The rework report SHALL be probed the same way. The `rework_report` check SHALL be
`skip` only when the rework report is missing; a rework report that is unreadable
SHALL make the check `fail`. The
verdict SHALL still be emitted (including the JSON verdict under `--json`) and the
process SHALL exit 1; an uncaught exception MUST NOT replace the verdict.

The change directory passed to the pre-merge gate SHALL be derived from the change
id as `<repo-root>/openspec/changes/<change-id>`, not from the location of the
report file, so that a report found under `reports/` or in a worktree is evaluated
with the change's declared metadata. When that directory does not exist, the
pre-merge gate SHALL be invoked with no change directory, so no declared metadata
is applied.

<!-- Scenario ID: expedite.missing-report-blocks -->
#### Scenario: No validation report at any probed path

- **WHEN** `expedite.py <change-id>` runs and no `validation-report.md` exists at
  any of the three probed paths
- **THEN** the `validation_report` check status is `fail`
- **AND** its detail names each probed path
- **AND** its action contains `/validate-feature`
- **AND** the verdict is BLOCKED and the process exits 1

<!-- Scenario ID: expedite.explicit-path-missing -->
#### Scenario: An explicit report path that does not exist counts as missing

- **WHEN** `expedite.py <change-id> --validation-report <path>` runs and nothing
  exists at `<path>`
- **THEN** the `validation_report` check status is `fail`
- **AND** its action contains `/validate-feature`
- **AND** the verdict is BLOCKED and the process exits 1

<!-- Scenario ID: expedite.unreadable-report-fails -->
#### Scenario: A report that exists but cannot be read fails closed

- **WHEN** the validation report path exists but cannot be read as a report
  (for example it is a directory, or reading it raises), whether the path was
  given explicitly or found by the automatic probe
- **THEN** the `validation_report` check status is `fail`
- **AND** the verdict is BLOCKED and the process exits 1

<!-- Scenario ID: expedite.unreadable-report-blocks -->
#### Scenario: An unreadable report blocks and the verdict is still emitted

- **WHEN** `expedite.py <change-id> --json` runs and the probed `validation-report.md`
  is not valid UTF-8
- **THEN** stdout is a JSON verdict whose `ready` is false
- **AND** the `validation_report` check status is `fail`
- **AND** the process exits 1

<!-- Scenario ID: expedite.worktree-report-found -->
#### Scenario: A report written inside the change's worktree is found

- **WHEN** the only report is at
  `.git-worktrees/<change-id>/openspec/changes/<change-id>/validation-report.md`
- **THEN** that report is the one evaluated

<!-- Scenario ID: expedite.passing-report-ready -->
#### Scenario: A passing report is READY regardless of deployable surface

- **WHEN** a `validation-report.md` whose hard gates pass exists for the change
- **AND** no other check fails
- **THEN** the verdict is READY and the process exits 0

<!-- Scenario ID: expedite.change-dir-from-id -->
#### Scenario: Report found under reports/ still reads the change directory

- **WHEN** the only report is at `openspec/changes/<change-id>/reports/validation-report.md`
- **THEN** the pre-merge gate is invoked with `change_dir` equal to
  `openspec/changes/<change-id>`

<!-- Scenario ID: expedite.dangling-symlink-fails -->
#### Scenario: A dangling or looping symlink at a probed path fails, not missing

- **WHEN** the first probed `validation-report.md` path is a symbolic link whose target
  does not exist, or a link that loops back to itself
- **THEN** the `validation_report` check status is `fail`
- **AND** its detail names the link's path and says it is unreadable
- **AND** the verdict is BLOCKED and the process exits 1

<!-- Scenario ID: expedite.non-regular-report-fails-fast -->
#### Scenario: A FIFO or device report fails without hanging

- **WHEN** the validation report path is a FIFO with no writer, or a symbolic link to
  `/dev/zero`
- **THEN** `expedite()` returns within 2 seconds
- **AND** the `validation_report` check status is `fail`
- **AND** the verdict is not ready

<!-- Scenario ID: expedite.symlink-to-regular-followed -->
#### Scenario: A symlink to a passing regular report is followed

- **WHEN** the probed `validation-report.md` is a symbolic link to a regular file whose
  hard gates pass
- **AND** no other check fails
- **THEN** the verdict is READY and the process exits 0

<!-- Scenario ID: expedite.report-read-once -->
#### Scenario: The report is read once per evaluation

- **WHEN** `expedite()` evaluates a readable validation report whose change declares
  several required phases
- **THEN** the report file is opened exactly once
- **AND** replacing the file's contents after that open does not change the verdict

<!-- Scenario ID: expedite.unreadable-rework-report-fails -->
#### Scenario: An unreadable rework report fails instead of skipping

- **WHEN** `rework-report.json` at the probed path is a dangling symbolic link, a
  directory, or a FIFO
- **THEN** the `rework_report` check status is `fail`, not `skip`
- **AND** the verdict is not ready

### Requirement: Recorded Override for a Missing Validation Report

The expedite readiness check SHALL accept `--accept-missing-validation "<reason>"`.
When the flag is given and no validation report exists, the `validation_report`
check SHALL report `pass` with a detail that begins
`OVERRIDE — no validation report accepted: ` followed by the reason, and the JSON
verdict SHALL include an `overrides` list whose entries name the overridden check
and carry the reason. The JSON verdict MUST always include the `overrides` key,
empty when no override applied. An empty or whitespace-only reason MUST be rejected
with exit code 2 before any check runs. When `expedite()` or
`check_validation_report` is called directly, an empty or whitespace-only reason
SHALL be treated as no override: the missing report fails the check and no
`overrides` entry is recorded. The text verdict SHALL print the
override detail, so `OVERRIDE` is visible without `--json`. When a validation report does exist, the
flag MUST NOT change the check's outcome and MUST NOT add an `overrides` entry.
A report that is unreadable, including a dangling or looping symbolic link and a
non-regular file, exists for this purpose: the flag MUST NOT apply to it.

<!-- Scenario ID: expedite.override-records-reason -->
#### Scenario: Override with a reason makes the missing report pass visibly

- **WHEN** `expedite.py <change-id> --accept-missing-validation "docs-only change" --json`
  runs and no validation report exists
- **THEN** the process exits 0 (assuming no other check fails)
- **AND** the `validation_report` detail begins with `OVERRIDE — no validation report accepted: docs-only change`
- **AND** `overrides` contains one entry with `check` equal to `validation_report`
  and `reason` equal to `docs-only change`
- **AND** the text (non-JSON) verdict for the same invocation contains `OVERRIDE`

<!-- Scenario ID: expedite.explicit-missing-path-is-missing -->
#### Scenario: An explicit validation-report path that does not exist counts as missing

- **WHEN** `expedite.py <change-id> --validation-report <path>` runs and nothing exists at `<path>`
- **THEN** the `validation_report` check status is `fail` and its detail names `<path>`
- **AND** with `--accept-missing-validation "docs-only change"` added, the check passes
  with the `OVERRIDE —` detail and `overrides` records the reason, exactly as for a
  report missing from every probed path

<!-- Scenario ID: expedite.overrides-key-always-present -->
#### Scenario: JSON verdict carries an empty overrides list without the flag

- **WHEN** `expedite.py <change-id> --json` runs without `--accept-missing-validation`
- **THEN** the JSON verdict contains `"overrides": []`

<!-- Scenario ID: expedite.override-empty-reason-rejected -->
#### Scenario: Empty override reason is rejected

- **WHEN** `expedite.py <change-id> --accept-missing-validation "  "` runs
- **THEN** the process exits 2
- **AND** no verdict is printed

<!-- Scenario ID: expedite.override-explicit-missing-path -->
#### Scenario: Override applies to an explicit path that does not exist

- **WHEN** `--validation-report <path>` names nothing that exists
- **AND** `--accept-missing-validation "<reason>"` is given
- **THEN** the `validation_report` check status is `pass` with the `OVERRIDE —` detail
- **AND** `overrides` contains one `validation_report` entry

<!-- Scenario ID: expedite.override-not-applied-to-unreadable-report -->
#### Scenario: Override does not mask an unreadable report

- **WHEN** the validation report path exists but cannot be read as a report
- **AND** `--accept-missing-validation "<reason>"` is given
- **THEN** the `validation_report` check status is `fail`
- **AND** `overrides` is empty

<!-- Scenario ID: expedite.override-blank-reason-library -->
#### Scenario: A blank reason passed to the library is no override

- **WHEN** `expedite(<change-id>, repo_root, accept_missing_validation="   ")` is called
  and no validation report exists
- **THEN** the `validation_report` check status is `fail`
- **AND** `overrides` is empty
- **AND** the verdict is not ready

<!-- Scenario ID: expedite.override-ignored-when-report-exists -->
#### Scenario: Override does not mask a failing report

- **WHEN** a validation report exists whose hard gates fail
- **AND** `--accept-missing-validation "<reason>"` is given
- **THEN** the `validation_report` check status is `fail`
- **AND** `overrides` is empty

<!-- Scenario ID: expedite.override-not-applied-to-dangling-symlink -->
#### Scenario: Override does not mask a dangling symlink

- **WHEN** the validation report path is a dangling symbolic link
- **AND** `--accept-missing-validation "<reason>"` is given
- **THEN** the `validation_report` check status is `fail`
- **AND** `overrides` is empty

### Requirement: Documented Status Table Matches the Code

The expedite SKILL.md status table SHALL list, for each check, the conditions
under which it fails, and a test MUST fail when the table and the code's
check-to-status mapping disagree. The SKILL.md MUST NOT state that a missing
validation report is non-blocking, and `skip` SHALL be documented as reachable
only for the rework-report check. The test that pins
`skip` to the rework-report check SHALL find a `skip` status however it is written:
as a keyword or positional argument, through a named constant or a `**` mapping, by
assignment to a `status` attribute or through `setattr`, and in a synchronous
function, an async function, a lambda, or module-level code.

<!-- Scenario ID: expedite.skill-table-drift -->
#### Scenario: Drift between the SKILL table and the code fails a test

- **WHEN** the drift test parses the SKILL.md status table
- **THEN** every check name it lists is a check `expedite()` emits
- **AND** every check `expedite()` emits has at least one row in the table
- **AND** every row's (check, condition) pair is a condition under which the code
  returns `fail` for that check, and every such condition has exactly one row
- **AND** the `validation_report` (no file) row is present
- **AND** the only check for which the code can return `skip` is `rework_report`
- **AND** no SKILL.md sentence describes a missing validation report as non-blocking

<!-- Scenario ID: expedite.skip-guard-catches-indirect-forms -->
#### Scenario: The skip guard catches an indirect skip status

- **WHEN** the guard is run over a source fixture that produces a `skip` status outside
  `check_rework_report` in any one of these ways: a positional argument, a named
  constant, a `**{"status": "skip"}` mapping, `result.status = "skip"`,
  `setattr(result, "status", "skip")`, inside an async function, or at module level
- **THEN** the guard reports that fixture as a violation
- **AND** the guard reports no violation for the current `expedite.py`
