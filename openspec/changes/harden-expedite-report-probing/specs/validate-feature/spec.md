## ADDED Requirements

### Requirement: Report Reads Fail Closed

The validate-feature scripts SHALL provide one shared report reader,
`report_io.read_report(path, *, max_bytes)`, and every read of a validation report or
rework report by `gate_logic`, `rework_report`, the expedite readiness check, and the
autopilot goal gate SHALL go through it. The reader SHALL return exactly one of three
results:

- **missing**: nothing exists at the path, not even a symbolic link;
- **unreadable**, with a reason: something exists at the path but cannot be read as a
  regular text file. This SHALL include a dangling symbolic link, a looping symbolic
  link, a directory, a FIFO, a socket, a device, a permission error, a file larger than
  `max_bytes`, and content that is not valid UTF-8;
- **ok**, with the text: the path is a regular file, or a symbolic link that ends at a
  regular file, and its content was read and decoded.

The reader SHALL decide that a path is a regular file from the open file descriptor,
not from a check made on the path before opening it, and SHALL open without blocking,
so that a FIFO with no writer cannot block it. It MUST NOT raise for any of the cases
above. The default size cap SHALL be 8 MiB.

<!-- Scenario ID: validate-feature.reader-missing-only-when-absent -->
#### Scenario: Only an absent path is missing

- **WHEN** `read_report` is called on a path where nothing exists
- **THEN** the result is missing
- **AND** when called on a dangling or looping symbolic link, the result is unreadable

<!-- Scenario ID: validate-feature.reader-rejects-non-regular -->
#### Scenario: Non-regular files are unreadable without blocking

- **WHEN** `read_report` is called on a directory, a FIFO with no writer, or a symbolic
  link to `/dev/zero`
- **THEN** each result is unreadable with a reason naming the file kind
- **AND** each call returns within 2 seconds

<!-- Scenario ID: validate-feature.reader-errors-are-unreadable -->
#### Scenario: Permission, size, and decode errors are unreadable

- **WHEN** `read_report` is called on a regular file with mode 000 (as a non-root
  user), a file larger than `max_bytes`, or a file that is not valid UTF-8
- **THEN** each result is unreadable with a reason
- **AND** no exception is raised

<!-- Scenario ID: validate-feature.reader-follows-good-symlink -->
#### Scenario: A symlink to a regular file is read

- **WHEN** `read_report` is called on a symbolic link to a regular UTF-8 file
- **THEN** the result is ok with the target file's text

### Requirement: Unreadable Phase Status

`gate_logic.check_phase_status` SHALL return the status `unreadable` when the report
is unreadable, and `missing` only when the report is missing. It MUST NOT raise or
block for an unreadable report. `pre_merge_gate` SHALL read the report once and
evaluate every required phase from that one text, and SHALL treat `unreadable` as a
failing status that `--force` does not turn into a missing-report outcome. The
`gate_logic` command line SHALL exit 1 with a halt reason that names the report path
and the reason it is unreadable, and MUST NOT print a traceback.
`rework_report.load_rework_report` SHALL raise `FileNotFoundError` only for a missing
report, and a single `ReworkReportUnreadable` error, carrying the reason, for an
unreadable one.

<!-- Scenario ID: validate-feature.phase-status-unreadable -->
#### Scenario: check_phase_status reports unreadable

- **WHEN** `check_phase_status` is called on a dangling symbolic link, a directory, a
  FIFO, or a file that is not valid UTF-8
- **THEN** it returns `unreadable`
- **AND** on a path where nothing exists it returns `missing`

<!-- Scenario ID: validate-feature.gate-cli-halts-cleanly -->
#### Scenario: The gate CLI halts with a reason

- **WHEN** `gate_logic.py <report>` runs and `<report>` is unreadable
- **THEN** the process exits 1
- **AND** stderr or stdout names the path and the unreadable reason
- **AND** the output contains no `Traceback`

<!-- Scenario ID: validate-feature.gate-reads-once -->
#### Scenario: pre_merge_gate reads the report once

- **WHEN** `pre_merge_gate` evaluates a readable report with three required phases
- **THEN** the report file is opened exactly once

<!-- Scenario ID: validate-feature.rework-unreadable-error -->
#### Scenario: load_rework_report distinguishes missing from unreadable

- **WHEN** `load_rework_report` is called on a path where nothing exists
- **THEN** it raises `FileNotFoundError`
- **AND** when called on a dangling symbolic link or a FIFO, it raises
  `ReworkReportUnreadable` and does not block
