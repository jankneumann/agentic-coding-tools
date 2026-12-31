## ADDED Requirements

### Requirement: Effects Journal Artifact

The system SHALL record irreversible or externally visible actions of a change in an
append-only JSONL file at `openspec/changes/<change-id>/effects.jsonl`, one JSON object per
line. `skills/shared/effects_journal.py` SHALL be the only writer. Existing lines MUST NOT
be rewritten, reordered or deleted by the module. The journal SHALL be authoritative for the
question "did this effect happen?" and for no other question; it MUST NOT be used to derive
the current phase, package status or roadmap position. An absent journal file SHALL be valid
and SHALL mean that no effect has been recorded. The journal path SHALL be injectable so a
caller can open a journal that is not under a change directory.

#### Scenario: First effect creates the journal

- **WHEN** `begin` is called for a change whose directory has no `effects.jsonl`
- **THEN** the file is created with exactly one line whose `event` is `started`
- **AND** the line is flushed with `fsync` before `begin` returns

#### Scenario: Absent journal reads as empty

- **WHEN** `lookup` or `resolve_interrupted` is called and `effects.jsonl` does not exist
- **THEN** the call succeeds and reports no effects
- **AND** no file is created

#### Scenario: Earlier lines are never modified

- **WHEN** any sequence of `request`, `begin`, `complete`, `fail`, `cancel`, `resolve_interrupted` and `release_quarantine` calls runs against a journal
- **THEN** the bytes of every line that existed before each call are unchanged after it

#### Scenario: Journal opened at an explicit path

- **WHEN** a journal is constructed with an explicit file path outside `openspec/changes/`
- **THEN** all lifecycle operations work against that path
- **AND** a later change of the working directory does not change the journal or its lock files

### Requirement: Deterministic Idempotency Keys

The system SHALL derive each effect's idempotency key as a SHA-256 over the canonical JSON
encoding of `(key_version, change_id, phase, transition_sequence, effect_kind, target,
operation_digest)`. `operation_digest` SHALL be a SHA-256 over the canonical JSON encoding
(sorted keys, compact separators, ASCII-escaped) of the effect's intended payload. The key
derivation MUST NOT read the clock, the process ID, the hostname, the working directory or
any random source. Payload values SHALL be limited to strings, integers, booleans, null,
lists and string-keyed objects; a floating-point value MUST be rejected. The payload itself
MUST NOT be written to the journal. `transition_sequence` SHALL be the loop state's
`total_iterations` value for the phase, the same value the work-queue projection key uses.

#### Scenario: Same inputs give the same key across runs

- **WHEN** the key is derived for identical inputs in two separate processes that differ in clock time, process ID and working directory
- **THEN** both processes produce the identical key

#### Scenario: Key path contains no wall-clock component

- **WHEN** the key and digest functions are inspected by the AST guard test
- **THEN** they reference no name from `time`, `datetime`, `uuid`, `random`, `os.getpid` or `socket`

#### Scenario: Distinct payloads on one target get distinct keys

- **WHEN** two `issue_comment` effects in the same phase and transition target the same issue with different comment bodies
- **THEN** their keys differ

#### Scenario: Successive pushes to one ref get distinct keys

- **WHEN** two `git_push` effects in the same phase and transition target the same ref with different commit SHAs in the payload
- **THEN** their keys differ

#### Scenario: Retry of the same effect reuses its key

- **WHEN** `begin` is called twice with the same scope, kind, target and payload
- **THEN** both calls resolve to the same key

#### Scenario: Floating-point payload is rejected

- **WHEN** a payload contains a floating-point value
- **THEN** the call raises a validation error and appends nothing

#### Scenario: Scope from loop state matches the projection key

- **WHEN** `EffectScope.from_loop_state` reads a loop state with `current_phase` `SUBMIT_PR` and `total_iterations` 7
- **THEN** the scope is phase `SUBMIT_PR` with transition sequence 7
- **AND** the loop state file is not modified

#### Scenario: Standalone scope for skills without loop state

- **WHEN** `EffectScope.standalone` is called with a change id and the skill name `cleanup-feature`
- **THEN** the scope is phase `skill:cleanup-feature` with transition sequence 0

### Requirement: Effect Lifecycle

The system SHALL expose `request`, `begin`, `complete`, `fail` and `cancel`. `begin` SHALL
append a `started` event before the caller executes the effect and SHALL return a decision
of `execute`, `skip`, `resolve_first`, `in_flight` or `blocked`. `complete` SHALL append a
`completed` event carrying the observable result. `fail` SHALL append a `failed` event with
an outcome of `not_performed` or `unknown`; an `unknown` outcome SHALL leave the effect
unresolved exactly as an interrupted `started` entry. `request` SHALL append a `requested`
event without starting the effect, and `cancel` SHALL be accepted only for an effect whose
state is `requested`. `complete` and `fail` SHALL be accepted only from the journal instance
that holds the effect lock for that key, and only while the `started` event that instance
appended is still the effect's open attempt. Every `completed`, `failed` and `quarantined` event
SHALL name the attempt it closes. An illegal transition MUST raise an error and append
nothing.

#### Scenario: Started is durable before execution

- **WHEN** `begin` returns the decision `execute`
- **THEN** the journal already contains the `started` line for that key on disk

#### Scenario: Begin on a completed effect skips

- **WHEN** `begin` is called for a key whose state is `completed`
- **THEN** the decision is `skip` and carries the recorded result
- **AND** no line is appended

#### Scenario: Begin on an unresolved effect requires resolution

- **WHEN** `begin` is called for a key whose state is `started` or `indeterminate` and no live process holds the effect lock
- **THEN** the decision is `resolve_first`
- **AND** no line is appended

#### Scenario: Definitive failure allows a retry

- **WHEN** `fail` records outcome `not_performed` and `begin` is then called for the same key
- **THEN** the decision is `execute` and the new `started` event has `attempt` 2

#### Scenario: Unknown failure stays unresolved

- **WHEN** `fail` records outcome `unknown`
- **THEN** the effect's state is `indeterminate`
- **AND** `resolve_interrupted` treats it as an interrupted effect

#### Scenario: Requested effect can be cancelled

- **WHEN** `request` is followed by `cancel` with a reason code
- **THEN** the effect's state is `cancelled`

#### Scenario: Cancel after start is refused

- **WHEN** `cancel` is called for a key whose state is `started`
- **THEN** an illegal-transition error is raised and nothing is appended

#### Scenario: Only the lock holder closes a running effect

- **WHEN** `complete` or `fail` is called for a `started` effect by a journal instance that does not hold its effect lock
- **THEN** an illegal-transition error is raised and nothing is appended

#### Scenario: Outcome of a replaced attempt is refused

- **WHEN** a merge or checkout replaces the open attempt while an instance executes the effect, and that instance then calls `complete` or `fail`
- **THEN** an illegal-transition error is raised and nothing is appended
- **AND** the instance no longer holds the effect lock

#### Scenario: Complete without start is refused

- **WHEN** `complete` is called for a key with no `started` event
- **THEN** an illegal-transition error is raised and nothing is appended

### Requirement: Replay Policy Registry

The system SHALL define three replay policies, ordered from least to most strict:
`replayable`, `verify_then_skip`, `never_replay`. Every effect kind SHALL map to exactly one
policy in a registry object passed to the journal. The default registry SHALL contain the
seed catalog `git_push`, `pr_create`, `pr_merge` (`verify_then_skip`), `pr_update`
(`replayable`), and `deploy`, `teardown`, `issue_comment`, `coordinator_mutation`,
`notification` (`never_replay`). `begin` and `request` for a kind that the registry does not
know MUST raise an error and append nothing. The policy in force at `begin` SHALL be
recorded on the `started` event. When resolving, the system SHALL apply the stricter of the
recorded policy and the registry's current policy, and SHALL treat a recorded kind that the
current registry does not know as `never_replay`.

#### Scenario: Unknown kind fails closed at begin

- **WHEN** `begin` is called with an effect kind absent from the registry
- **THEN** an unknown-kind error is raised and nothing is appended

#### Scenario: Seed catalog policies

- **WHEN** the default registry is queried for each seed kind
- **THEN** it returns the policy listed in this requirement for that kind

#### Scenario: Registering an additional kind

- **WHEN** a registry is extended with a new kind and policy and passed to a journal
- **THEN** `begin` accepts that kind and records its policy

#### Scenario: Stricter policy wins on resolve

- **WHEN** a `started` event recorded policy `replayable` and the current registry maps the kind to `never_replay`
- **THEN** `resolve_interrupted` applies `never_replay`

#### Scenario: Kind unknown at resolve time is never replayed

- **WHEN** an interrupted effect's kind is absent from the registry used for resolution
- **THEN** `resolve_interrupted` quarantines it with reason code `unknown_kind`

### Requirement: Interrupted Effect Resolution

The system SHALL expose `resolve_interrupted`, which examines every effect whose state is
`started` or `indeterminate` and returns one resolution per effect. `resolve_interrupted`
MUST NOT execute any effect itself. For `replayable` it SHALL return the action `rerun`.
For `verify_then_skip` it SHALL call the supplied probe: a `present` answer SHALL append
`completed` with resolution `verified` and the probed result; an `absent` answer SHALL
return `rerun`; an `unknown` answer, a raised probe or a missing probe SHALL quarantine the
effect. For `never_replay` it SHALL quarantine the effect. An effect whose lock is held by a
live process SHALL be reported as `in_flight` and left untouched. An effect whose `started`
count has reached the replay budget (default 3) SHALL be quarantined instead of re-run.
Resolution SHALL consider every unresolved effect in the journal regardless of the caller's
current phase or transition sequence, unless the caller filters explicitly.

A resolution SHALL be appended, and a `rerun` acted on, only while the journal still holds the
history it was decided on. When a merge or checkout changed the effect's history in between,
for example while a probe ran, the effect SHALL be resolved again as it is now. An effect that
is no longer interrupted by then SHALL have no resolution.

#### Scenario: Probe answer about a replaced attempt is discarded

- **WHEN** a probe answers `present` after a checkout replaced the probed attempt with one that is `never_replay`
- **THEN** no `completed` event is appended
- **AND** the attempt now in the journal is quarantined with reason code `never_replay_interrupted`

#### Scenario: Replayable effect is re-run once after a kill

- **WHEN** a process is killed with `SIGKILL` after `started` is durable and before `complete` for a `replayable` effect, and a new process calls `run_effect` for the same effect
- **THEN** the execute callable runs exactly once in the new process
- **AND** the journal ends with a `completed` event for that key

#### Scenario: Verify-then-skip finds the existing result

- **WHEN** a process is killed after performing a `verify_then_skip` effect and before `complete`, and a new process resolves it with a probe that answers `present` with a PR URL
- **THEN** a `completed` event with resolution `verified` and that PR URL is appended
- **AND** the execute callable is not invoked

#### Scenario: Verify-then-skip re-runs when the probe finds nothing

- **WHEN** an interrupted `verify_then_skip` effect is resolved with a probe that answers `absent`
- **THEN** the resolution action is `rerun`

#### Scenario: Inconclusive probe quarantines

- **WHEN** an interrupted `verify_then_skip` effect is resolved with a probe that answers `unknown`, raises, or is not supplied
- **THEN** a `quarantined` event is appended with reason code `probe_unknown` or `probe_missing`
- **AND** the execute callable is not invoked

#### Scenario: Never-replay effect is quarantined and nothing runs

- **WHEN** a process is killed between `started` and `complete` for a `never_replay` effect and a new process calls `run_effect` for the same effect
- **THEN** a `quarantined` event with reason code `never_replay_interrupted` is appended
- **AND** neither the execute callable nor any probe is invoked
- **AND** `run_effect` raises `EffectQuarantined` carrying the escalation

#### Scenario: Live effect is not resolved

- **WHEN** `resolve_interrupted` runs while another live process holds the lock for a `started` effect
- **THEN** that effect's resolution is `in_flight`
- **AND** nothing is appended for it

#### Scenario: Replay budget exhausted

- **WHEN** a `replayable` effect has three `started` events and is interrupted again
- **THEN** it is quarantined with reason code `replay_budget_exhausted`

#### Scenario: Old-scope effects are still resolved

- **WHEN** the loop state has advanced to a later transition sequence and the journal holds a `started` effect from an earlier one
- **THEN** `resolve_interrupted` called without a filter returns a resolution for that effect

### Requirement: Quarantine Escalation and Parking

A quarantined effect SHALL carry a named escalation `effect_quarantined` that states the
effect kind, the target, the first 12 characters of the key and a reason code. The
`quarantined` event SHALL be durable before any park hook is called. While an effect is
quarantined, `begin` for that key SHALL return `blocked` and `blocking_escalations` SHALL
list it. When `resolve_interrupted` or `run_effect` is called with a park hook and handles a
quarantined effect, it SHALL call the hook unless a `parked` event already acknowledges that
quarantine, also when an earlier call without a hook, or a process that died, quarantined the
effect. After the hook returned, the system SHALL append a `parked` event with the
`history_digest` of the quarantined effect. A hook failure MUST NOT remove or alter the
`quarantined` event, SHALL be reported as a warning and MUST NOT be acknowledged, so the next
call tries again. A park hook SHALL tolerate being called again for one quarantine: that happens
when a process dies between the hook and its `parked` event, when two processes handle the
effect at once, or when the journal has no room for the event. An effect that a merge anomaly
quarantined SHALL get one durable `quarantined` event the first time `resolve_interrupted` or
`run_effect` handles it, and is then parked like any other. The autopilot park
hook SHALL park the run through the existing `runner.py escalate` path with the escalation
text as the reason and MUST NOT write `loop-state.json` by any other path. A quarantine
SHALL be left only through `release_quarantine` with a verdict of `happened` or
`not_performed`, a non-empty `decided_by` and the `history_digest` of the effect record the
verdict was decided on. When the effect's history in the journal no longer has that digest,
the release SHALL be refused and nothing appended. While a live process holds the effect lock,
the release SHALL raise `EffectInFlight` and append nothing. A park hook SHALL NOT be called for
a `quarantined` event that is not durable yet, whichever process wrote it.

#### Scenario: Escalation names the effect

- **WHEN** a `deploy` effect targeting `staging` is quarantined
- **THEN** the escalation text contains `effect_quarantined`, `deploy`, `staging`, the 12-character key prefix and the reason code

#### Scenario: Quarantined effect blocks begin

- **WHEN** `begin` is called for a quarantined key
- **THEN** the decision is `blocked` and carries the escalation
- **AND** nothing is appended

#### Scenario: Autopilot park hook escalates the run

- **WHEN** an effect is quarantined for a change that has a loop state and the autopilot park hook is supplied
- **THEN** the loop state's `current_phase` becomes `ESCALATE` and `escalation_reason` equals the escalation text

#### Scenario: Park hook failure keeps the quarantine

- **WHEN** the park hook raises
- **THEN** the `quarantined` event remains in the journal
- **AND** the caller receives `EffectQuarantined` with the hook failure reported as a warning
- **AND** each later `run_effect` with a park hook calls it again until it succeeds, and not after that

#### Scenario: Process dies before the park hook ran

- **WHEN** a process is killed after the `quarantined` event is durable and before it called the park hook
- **THEN** the next `run_effect` or `resolve_interrupted` with a park hook calls it for that effect
- **AND** a `parked` event is appended

#### Scenario: Effect quarantined without a hook is parked later

- **WHEN** an effect was quarantined by a call without a park hook and `resolve_interrupted` is then called with one
- **THEN** the hook is called once for that effect and the effect is among the returned resolutions

#### Scenario: Merge anomaly is recorded and parked once

- **WHEN** `run_effect` is called twice with a park hook for a key that a merge anomaly quarantined
- **THEN** exactly one `quarantined` event with reason code `merge_anomaly` is appended
- **AND** the park hook is called exactly once, and one `parked` event is appended
- **AND** both calls raise `EffectQuarantined`

#### Scenario: Finished run cannot be parked

- **WHEN** an effect is quarantined with the autopilot park hook and the run's loop state is already DONE
- **THEN** the hook failure is reported as a warning and the `quarantined` event remains

#### Scenario: No loop state, no hook

- **WHEN** an effect is quarantined in a journal opened by a standalone skill with no park hook
- **THEN** `run_effect` raises `EffectQuarantined` and `blocking_escalations` lists the effect

#### Scenario: Operator cannot release an effect that is still running

- **WHEN** a merge quarantines an effect that a live process is executing, and `release_quarantine` is called for it
- **THEN** it raises `EffectInFlight` and nothing is appended

#### Scenario: Operator releases a quarantine as happened

- **WHEN** `release_quarantine` is called with verdict `happened`, a result and `decided_by`
- **THEN** a `completed` event with resolution `operator` is appended
- **AND** a later `begin` for that key returns `skip`

#### Scenario: Operator releases a quarantine as not performed

- **WHEN** `release_quarantine` is called with verdict `not_performed` and `decided_by`
- **THEN** a `failed` event with outcome `not_performed` and resolution `operator` is appended
- **AND** a later `begin` for that key returns `execute`

#### Scenario: Release without a decider is refused

- **WHEN** `release_quarantine` is called with an empty `decided_by`
- **THEN** a validation error is raised and nothing is appended

#### Scenario: Release decided on an older history is refused

- **WHEN** another branch's line for the effect arrives after the operator read its status and before the release
- **THEN** `release_quarantine` raises `IllegalTransition` and nothing is appended
- **AND** the effect stays quarantined

### Requirement: Bounded Entries Without Transcripts

Every journal line SHALL be at most 4096 bytes including its newline. `target` SHALL be a
single-line string of at most 256 characters. A `result` SHALL be a flat object of at most
8 entries whose keys match `^[a-z][a-z0-9_]{0,31}$` and whose values are single-line strings
of at most 512 characters, integers, booleans or null. No string SHALL contain a null
character. An `error` SHALL consist of a code
matching `^[a-z][a-z0-9_]{0,63}$` and an optional integer exit code, and MUST NOT carry
free-text output. Any string that contains URL userinfo (`scheme://user@host`) MUST be
rejected. A journal SHALL hold at most 2000 lines; an append that would exceed the limit
MUST raise `JournalFull` and append nothing. A `requested` or `started` event SHALL also be
refused with `JournalFull` unless room remains for every line needed to close all open
effects. An interrupted effect that policy would run again but whose next `started` event
does not fit SHALL be quarantined with reason code `journal_full`. A `quarantined` event that
records a merge anomaly SHALL be appended only if room remains for its operator release and
for every line needed to close all other open effects.

#### Scenario: Result stores observable identifiers

- **WHEN** `complete` is called with `{"url": "<pr url>", "commit_sha": "<sha>"}`
- **THEN** the `completed` line contains exactly those two result entries

#### Scenario: Multi-line result value is rejected

- **WHEN** `complete` is called with a result value containing a newline
- **THEN** a validation error is raised and nothing is appended

#### Scenario: Oversized entry is rejected

- **WHEN** an event would serialize to more than 4096 bytes
- **THEN** a validation error is raised and nothing is appended

#### Scenario: Credential-bearing URL is rejected

- **WHEN** a target or result value contains `https://user:secret@host/`
- **THEN** a validation error is raised and nothing is appended

#### Scenario: Payload is not stored

- **WHEN** an `issue_comment` effect is begun with a comment body in its payload
- **THEN** no journal line contains the comment body
- **AND** the `started` line contains the `operation_digest`

#### Scenario: Full journal fails closed

- **WHEN** an append is attempted on a journal that already holds 2000 lines
- **THEN** `JournalFull` is raised and the file is unchanged

#### Scenario: Interrupted effect with no room for another attempt

- **WHEN** a `replayable` effect started on the last lines the limit allows is interrupted and `run_effect` is called again
- **THEN** it is quarantined with reason code `journal_full` and the execute callable is not invoked
- **AND** an operator can release it

#### Scenario: A started effect can always be closed

- **WHEN** `begin` returned `execute` for the last effect that the line limit allowed
- **THEN** its outcome, a later quarantine and the operator release can all still be appended
- **AND** a `parked` event that would take one of those lines is not appended, which is reported as a `park_not_recorded` warning
- **AND** `begin` for a further new effect raises `JournalFull` before that effect runs

#### Scenario: Recording a merge anomaly leaves room for its release

- **WHEN** one free line is left, a merge anomaly is not recorded yet and `run_effect` is called for that effect
- **THEN** nothing is appended, the park hook is called and `EffectQuarantined` is raised with a `quarantine_not_recorded` warning
- **AND** an operator can release the effect

### Requirement: Coordinator Independence

The journal SHALL operate with the coordinator unreachable and MUST NOT import or call the
coordination bridge. The module SHALL accept an optional `on_append` observer that is
invoked after each line is durable. An observer failure MUST NOT fail the journal operation
and SHALL be reported as a warning on the operation's result. The module MUST NOT contain
any path that writes data received from an observer or from the coordinator into the
journal, and SHALL refuse a journal write that an observer makes while it is being notified.

#### Scenario: Journal works with no coordinator

- **WHEN** the full lifecycle runs in an environment where the coordinator URL is unreachable
- **THEN** every operation succeeds and the journal content is identical to a run with no observer

#### Scenario: Observer failure does not fail the append

- **WHEN** the `on_append` observer raises for every line
- **THEN** `begin`, `complete` and `resolve_interrupted` still succeed
- **AND** each `Decision` and `Resolution` carries an `observer_failed` warning, and `warnings()` lists every one, including those of calls that return nothing

#### Scenario: Observer cannot write to the journal

- **WHEN** the observer calls `complete` for the effect whose `failed` event it is being notified of
- **THEN** nothing is appended, the effect stays `indeterminate` and an `observer_failed` warning is reported

#### Scenario: Observer runs after durability

- **WHEN** the observer is invoked for a line
- **THEN** that line is already present in the file on disk

#### Scenario: Module has no coordinator dependency

- **WHEN** the import guard test parses `skills/shared/effects_journal.py`
- **THEN** every import resolves to the Python standard library

### Requirement: Corruption and Merge Handling

The system SHALL tolerate a torn final line (unparsable, shorter than 4096 bytes and without
a trailing newline) by skipping it and reporting a `torn_tail` warning. The next append SHALL
first cut the file back to the end of the last complete line, under the append lock, so the
fragment never becomes an interior line, and the instance that cut it SHALL keep reporting the
warning. A final line that lacks only its newline SHALL be
validated and folded like any other line, and the next append SHALL add the newline first.
Any other invalid line (unparsable JSON, schema violation, more than 4096 bytes with its
newline, or a key that does not match the line's identity fields) MUST raise `JournalCorrupt` naming the line number, MUST refuse all
writes, and MUST NOT be repaired from any other artifact. The repository SHALL declare
`merge=union` and LF line endings for `openspec/changes/**/effects.jsonl`. When folding, a duplicate identical
line SHALL be ignored, `completed` SHALL be absorbing, and an event sequence that is illegal
for a key SHALL resolve that key to `quarantined` with reason code `merge_anomaly`. A
`completed`, `failed` or `quarantined` event whose attempt is not the key's current attempt
SHALL count as illegal unless the key is already `completed`. A `failed` event with outcome
`not_performed` that is not an operator release SHALL count as illegal after a `failed` event
with outcome `unknown` for the same attempt. An operator release SHALL record in
`history_digest` the SHA-256 of the key's distinct earlier lines except `parked` ones, sorted
and joined by newlines, and SHALL count as illegal when the key's lines before it in the journal give a
different digest, unless the key is already `completed`. A quarantine that an illegal
operator release causes SHALL be recorded and parked like a new one. A `parked` event SHALL count
only for the quarantine whose `history_digest` it carries. Any other `parked` event SHALL be
ignored without a warning, unless the key has no earlier line, which is a merge anomaly. An
illegal event that follows an acknowledged quarantine SHALL withdraw the acknowledgement. The
attempt number of an illegal `started` event SHALL NOT be used for a later attempt. The writer
MUST NOT append a line identical to one already in the journal, and the journal file itself MUST
NOT be a symbolic link.

#### Scenario: Attempt number from an anomaly is not used again

- **WHEN** a merge leaves an illegal `started` event with attempt 1 and an operator releases the effect as `not_performed`
- **THEN** the next attempt is 2
- **AND** a later merged `failed` event for attempt 1 quarantines the effect instead of closing attempt 2

#### Scenario: Merged line after an acknowledgement parks again

- **WHEN** a merge adds a `started` event of the current attempt after the `parked` event of a quarantine
- **THEN** the next resolution with a park hook calls it with reason code `merge_anomaly`

#### Scenario: Late park acknowledgement is ignored

- **WHEN** a merge places a `parked` event after the operator release of the quarantine it acknowledges
- **THEN** the effect's state and history digest are unchanged and no warning is reported

#### Scenario: Torn tail is skipped

- **WHEN** the journal's last line is a truncated JSON fragment with no newline
- **THEN** reads succeed with a `torn_tail` warning
- **AND** the next append removes the fragment before writing
- **AND** a read after that append parses every line without `JournalCorrupt`

#### Scenario: Complete final line without a newline is kept

- **WHEN** the journal's last line is a valid `started` event for a `never_replay` effect and only its newline is missing
- **THEN** the effect's state is `started` and no `torn_tail` warning is reported
- **AND** the next append adds the newline before its own line

#### Scenario: Parsable but invalid final line fails closed

- **WHEN** the journal's last line is `{}` with no newline
- **THEN** every read and write raises `JournalCorrupt` naming that line

#### Scenario: Invalid interior line fails closed

- **WHEN** line 3 of a 5-line journal is not valid JSON
- **THEN** every read and write raises `JournalCorrupt` naming line 3

#### Scenario: Tampered identity is detected

- **WHEN** a line's `target` is edited so that its `key` no longer matches its identity fields
- **THEN** reads raise `JournalCorrupt` naming that line

#### Scenario: Oversized line is detected

- **WHEN** a merge or a hand edit adds a schema-valid line longer than 4096 bytes
- **THEN** reads raise `JournalCorrupt` naming that line

#### Scenario: Two branches append and merge cleanly

- **WHEN** two branches each append effects with different keys to the same journal and are merged with git
- **THEN** the merge completes without conflict
- **AND** the merged journal folds to the union of both branches' effects

#### Scenario: Completed absorbs a later conflicting event

- **WHEN** a merged journal contains a `completed` event followed by a `failed` event with outcome `not_performed` for the same key
- **THEN** the key's state is `completed` and a `merge_anomaly` warning is reported

#### Scenario: Completed and unknown outcomes of one attempt are reported

- **WHEN** a merge places a `completed` event with resolution `executed` and a `failed` event with outcome `unknown` for the same attempt in either order
- **THEN** the key's state is `completed` and a `merge_anomaly` warning is reported

#### Scenario: Outcome of an older attempt does not close a newer one

- **WHEN** a merge places a `failed` event with outcome `not_performed` for attempt 1 after the `started` event of attempt 2
- **THEN** the key's state is `quarantined` with reason code `merge_anomaly`
- **AND** `begin` for that key does not return `execute`

#### Scenario: Disagreeing outcomes of one attempt quarantine

- **WHEN** a merge places `failed` events with outcomes `unknown` and `not_performed` for the same attempt in either order
- **THEN** the key's state is `quarantined` with reason code `merge_anomaly`

#### Scenario: Operator release does not cover an attempt it never saw

- **WHEN** an operator releases an effect as `not_performed` on one branch, and a merge places another branch's `started` event for the same key before that release
- **THEN** the key's state is `quarantined` with reason code `merge_anomaly` and `begin` returns `blocked`
- **AND** the next `run_effect` records that quarantine and calls the park hook once
- **AND** an operator can release it again

#### Scenario: Repeated request at the same instant is kept

- **WHEN** `request`, `cancel` and `request` are called for one effect while the clock returns the same time
- **THEN** the effect's state is `requested`

#### Scenario: Illegal merged sequence quarantines

- **WHEN** a merged journal contains a `cancelled` event followed by a `completed` event for the same key with no `started` event
- **THEN** the key's state is `quarantined` with reason code `merge_anomaly`

### Requirement: Journal Entry Schema

The system SHALL publish `openspec/schemas/effects-journal-entry.schema.json` (JSON Schema
Draft 2020-12, `schema_version` 1) describing one journal line. Every object in the schema
MUST reject unknown properties. The module's built-in validator and the schema SHALL accept
and reject the same structural fixture corpus; key-to-identity consistency and the line byte
limit are checked by the module only. The canonical schema SHALL be byte-identical to the
draft in this change's `contracts/schemas/` directory until the change is archived, and the
drift test MUST locate the change directory with `change_dir()` rather than a literal path.

#### Scenario: Module output validates against the schema

- **WHEN** every line produced by a full lifecycle run is validated against the schema
- **THEN** all lines are valid

#### Scenario: Validator and schema agree on invalid fixtures

- **WHEN** each fixture in the invalid corpus is checked by the module validator and by the schema
- **THEN** both reject every fixture

#### Scenario: Schema copies stay identical

- **WHEN** the drift test compares the canonical schema with the change-local draft
- **THEN** the two files are byte-identical

### Requirement: State Artifact Registration

`docs/guides/state-artifacts.md` SHALL list the effects journal in its artifact inventory
with a non-empty holder, canonical writer, authority, consumers and missing-or-stale cell.
The authority cell SHALL state that the journal answers "did this effect happen?" and
nothing else. The guide SHALL state that the journal is consulted only immediately before
performing an effect or when resolving an interrupted effect, after loop state has
identified the phase, and the eight numbered rehydration steps SHALL remain unchanged.
`docs/guides/effects-journal.md` SHALL describe the supervisor's `application_journal` as
the first specialized instance of the pattern and SHALL map its states onto the journal's
lifecycle. The documentation index SHALL link the new guide.

#### Scenario: Inventory row is complete

- **WHEN** the guide test parses the inventory table
- **THEN** exactly one row names `effects.jsonl` and each of its six cells is non-empty

#### Scenario: Authority is scoped

- **WHEN** the guide test reads the effects-journal row
- **THEN** the authority cell contains "did this effect happen?" and states that phase, package status and roadmap position are not derived from it

#### Scenario: Rehydration order is unchanged

- **WHEN** the existing state-artifacts guide tests run
- **THEN** they pass without modification

#### Scenario: Application journal documented as an instance

- **WHEN** the guide test reads `docs/guides/effects-journal.md`
- **THEN** it finds a section naming `application_journal` and mapping `effects_applied` to `completed`

### Requirement: Effect Wrapper

The system SHALL expose `run_effect`, which performs `begin`, resolves an unresolved effect
by policy, invokes the supplied execute callable at most once per call, and records
`completed` or `failed`. `run_effect` SHALL hold the effect lock from `started` until the
terminal event. It SHALL NOT invoke the execute callable when, after the `started` line and its
observer, that line is no longer the effect's open attempt or has an outcome; it SHALL then decide again from the
journal. An exception from the execute callable SHALL be recorded as `failed` with
outcome `unknown` unless the callable raises `EffectNotPerformed`, which SHALL be recorded
as outcome `not_performed`; the original exception SHALL propagate, also when that event cannot
be recorded, in which case it SHALL carry a note that names the journal error.

#### Scenario: Clean run records started then completed

- **WHEN** `run_effect` is called for a new effect and the execute callable returns a result
- **THEN** the journal gains a `started` line then a `completed` line with that result

#### Scenario: Second call skips

- **WHEN** `run_effect` is called again for the same effect after it completed
- **THEN** the execute callable is not invoked and the recorded result is returned

#### Scenario: Ambiguous exception leaves the effect unresolved

- **WHEN** the execute callable raises a timeout error
- **THEN** a `failed` event with outcome `unknown` is appended and the exception propagates

#### Scenario: Definitive non-performance is recorded

- **WHEN** the execute callable raises `EffectNotPerformed` with an error code
- **THEN** a `failed` event with outcome `not_performed` and that code is appended

#### Scenario: Attempt replaced before execution

- **WHEN** a checkout replaces the journal with one where the effect is completed while the observer of the `started` line runs
- **THEN** the execute callable is not invoked and the recorded result is returned

### Requirement: Operator Command Line

The module SHALL provide a command line with `status` and `release` subcommands. `status`
SHALL be read-only, SHALL support `--json`, and SHALL exit 0 when no effect is unresolved or
quarantined, 3 when at least one effect is unresolved, 4 when at least one effect is
quarantined, and 2 on a usage error or a corrupt journal. `release` SHALL call
`release_quarantine` and SHALL require `--key`, `--verdict`, `--decided-by` and
`--history-digest`. `status` SHALL print the `history_digest` of every quarantined effect,
except while a live process holds the effect lock: it then SHALL say that an effect is running
and give no digest, so that a verdict is decided after that run has ended.

#### Scenario: Clean journal status

- **WHEN** `status` runs on a journal whose effects are all `completed`
- **THEN** it exits 0

#### Scenario: Status while an effect runs

- **WHEN** `status --json` runs on a journal with a quarantined effect while a live process holds the effect lock
- **THEN** it exits 4, `effect_running` is true and the `history_digest` of the quarantined effect is null

#### Scenario: Quarantined status

- **WHEN** `status --json` runs on a journal with one quarantined effect
- **THEN** it exits 4 and the JSON lists that effect's kind, target, key and reason code

#### Scenario: Release from the command line

- **WHEN** `release --key <key> --verdict not_performed --decided-by <name> --history-digest <digest from status>` runs on a quarantined effect
- **THEN** it exits 0 and a later `status` exits 0

#### Scenario: Corrupt journal status

- **WHEN** `status` runs on a journal with an invalid interior line
- **THEN** it exits 2 and names the line number on stderr
