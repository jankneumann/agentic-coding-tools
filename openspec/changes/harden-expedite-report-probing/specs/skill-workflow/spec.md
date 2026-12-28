## ADDED Requirements

### Requirement: Goal Gate Refuses an Unreadable Report

The autopilot goal gate SHALL read `validation-report.md` once through the shared
report reader and evaluate every required section from that one text. When the report
is missing it SHALL refuse with the existing missing-report reason. When the report is
unreadable, including a dangling or looping symbolic link and a non-regular file, it
SHALL refuse with a reason that names the report as unreadable and gives the reader's
reason. It MUST NOT raise and MUST NOT block on the report.

<!-- Scenario ID: skill-workflow.goal-gate-unreadable-refuses -->
#### Scenario: An unreadable report refuses the goal gate

- **WHEN** `check_goal_gate` runs and `validation-report.md` is a dangling symbolic
  link, a directory, a FIFO, or a file that is not valid UTF-8
- **THEN** the verdict is `refused` with a reason naming the report as unreadable
- **AND** the call returns within 2 seconds without raising

<!-- Scenario ID: skill-workflow.goal-gate-good-symlink-passes -->
#### Scenario: A symlink to a passing report can pass the goal gate

- **WHEN** `validation-report.md` is a symbolic link to a regular file whose required
  sections all pass
- **AND** a `VALIDATE: passed` history entry was recorded after it
- **THEN** the verdict is `passed`
