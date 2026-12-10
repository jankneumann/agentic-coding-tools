## ADDED Requirements

### Requirement: Cross-family choices auditor

The audit-choices driver SHALL compare the auditor's model family with the author's, using the shared cross-family rule in `skills/shared/model_independence.py`, before it reads evidence or writes a ledger. A same-family audit SHALL be refused and SHALL write nothing, unless it is declared as an inline fallback with a non-empty degraded reason, in which case the ledger SHALL record `auditor.independence: degraded` together with that reason. An audit for which either family cannot be determined SHALL be recorded as `independence: unverified` with the reason, and SHALL NOT be recorded as cross-family. The auditor's model SHALL be resolved from the `archetypes.yaml` tier of the auditor archetype, and no model identifier SHALL be hardcoded in the skill. The cross-family rule SHALL be exposed as one reusable function that other skills can call.

#### Scenario: Same-vendor auditor is refused

- **WHEN** the author vendor and the auditor vendor are both `claude_code` and the audit is not declared as an inline fallback
- **THEN** the driver returns `refused=True` with a reason naming the shared family
- **AND** neither `choices.json` nor `choices.md` is written
- **AND** the CLI prints an `audit-choices: WARNING` line and exits 0

#### Scenario: Same-family vendors other than the author's are refused

- **WHEN** the author vendor is `gemini` and the auditor vendor is `antigravity`
- **THEN** the audit is refused, because both resolve to the same model family

#### Scenario: Declared inline fallback is recorded as degraded

- **WHEN** the auditor shares the author's family, `dispatch_mode` is `inline-fallback`, and a degraded reason is supplied
- **THEN** the ledger is written with `auditor.independence` set to `degraded` and the reason in `auditor.degraded_reason`
- **AND** the rendered `choices.md` shows the degraded status and the reason

#### Scenario: Unknown identity is unverified, never independent

- **WHEN** no auditor identity or no author identity is supplied
- **THEN** the ledger records `auditor.independence` as `unverified` with a reason
- **AND** it never records `cross-family`

#### Scenario: Cross-family auditor model comes from the roster tier

- **WHEN** the author vendor is `claude_code` and the auditor is the `codex` vendor running the `reviewer` archetype
- **THEN** the ledger records `independence: cross-family`, the auditor tier from the archetype, and the model that `archetypes.yaml` maps that tier to for `codex`

#### Scenario: Auditor selection falls back with a reason

- **WHEN** `auditor_selection.py` is asked for an auditor and every available vendor shares the author's family
- **THEN** it returns `status: degraded` with `dispatch_mode: inline-fallback` and a non-empty `degraded_reason`
- **AND** when a vendor outside the author's family is available, it returns `status: cross-family` with that vendor and its tier model

### Requirement: Resolvable choices-ledger evidence

A choices-ledger entry MAY carry an `evidence` list. Each item SHALL be a resolvable pointer of the form `transcript:<event-id>`, `commit:<sha>`, or `file:<path>:<line>`. The driver SHALL drop any candidate whose `evidence` is not a non-empty list of pointers that each resolve to an event in the supplied transcript, a commit in the audited range, or an existing line of the file at the head commit. The ledger schema SHALL reject an evidence item that does not match the pointer pattern. All schema additions SHALL be optional, so a ledger written before this change still validates.

#### Scenario: Free-text evidence drops the entry

- **WHEN** a candidate's `evidence` holds a prose sentence
- **THEN** the candidate is dropped and counted in `dropped_count`
- **AND** the schema rejects the same entry if validated directly

#### Scenario: Pointers that do not resolve drop the entry

- **WHEN** a candidate cites a commit outside the audited range, a line past the end of a file, a file absent at head, or a transcript event id that is not in the supplied transcript
- **THEN** the candidate is dropped

#### Scenario: Resolvable evidence is kept and rendered

- **WHEN** every evidence pointer resolves
- **THEN** the entry is written with its `evidence` list, and `choices.md` lists the pointers under an Evidence heading

#### Scenario: Older ledgers remain valid

- **WHEN** a ledger without `evidence`, `transcript`, `trail_findings`, or the new auditor fields is validated
- **THEN** it passes schema validation

### Requirement: Decision trail compared with the session transcript

When a session transcript is supplied, either as normalized-event JSONL or as a raw harness session read through its `collect-transcripts` adapter, the audit SHALL compare the decisions the transcript states with the session-log `Decisions` bullets. A decision stated in the transcript and absent from the trail SHALL be recorded as a `missing-from-trail` finding that carries a `transcript:<event-id>` pointer. A trail decision that the transcript never discusses SHALL be recorded as a `missing-from-transcript` finding that carries its session-log reference. Decision text taken from a transcript SHALL pass through the session-log sanitizer. A transcript that was requested but cannot be read SHALL fail the run with `ok=False`, write nothing, and SHALL NOT be skipped silently.

#### Scenario: Decision missing from the trail is reported

- **WHEN** a fixture transcript has an assistant event stating "Decision: cache upstream tokens in a process-local dictionary" and the session-log has no such decision
- **THEN** `trail_findings` contains a `missing-from-trail` finding for it with evidence `transcript:<that event id>`
- **AND** a transcript decision that matches a session-log bullet is not reported

#### Scenario: Trail decision absent from the transcript is reported

- **WHEN** the session-log records a decision that no transcript text discusses
- **THEN** `trail_findings` contains a `missing-from-transcript` finding carrying that decision's `session_log_ref`

#### Scenario: Raw harness session through its adapter

- **WHEN** the transcript is given as `--transcript-harness claude_code_cli --transcript-session <id>` with a base directory
- **THEN** the session is normalized through the `collect-transcripts` adapter, and the author vendor is inferred from the harness when it was not supplied

#### Scenario: Unreadable transcript is an error

- **WHEN** a transcript path that does not exist is supplied
- **THEN** the driver returns `ok=False` with an error that starts with `transcript:`, and no ledger is written

### Requirement: Choices ledger Attention section

The rendered `choices.md` SHALL end with an `## Attention` section. The section SHALL name the reviewer (auditor vendor, model, family, and tier), state its independence from the author with any degraded reason, name the transcript compared or state that none was, list up to five `needs-user`, `unsound`, or low-confidence entries under "Read these first", and list the trail findings. The section SHALL appear even when the ledger has no entries.

#### Scenario: Attention closes the rendered ledger

- **WHEN** a cross-family audit writes a ledger that holds an `unsound`, low-confidence entry
- **THEN** the last `## ` heading in `choices.md` is `## Attention`
- **AND** the section names the auditor model resolved from the roster and lists that entry under "Read these first"

#### Scenario: Attention on an empty ledger

- **WHEN** an audit keeps no entries
- **THEN** `choices.md` still ends with `## Attention`, showing the independence status and "Nothing flagged"
