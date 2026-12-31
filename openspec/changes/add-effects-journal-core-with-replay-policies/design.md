# Design: add-effects-journal-core-with-replay-policies

> Roadmap `durable-execution`, item `ri-01`. Written against the provisionally selected
> Approach 1 in `proposal.md` (append-only JSONL event log, fold-on-read). Gate 1 has not
> been confirmed by Jan; the assumed defaults are listed in the proposal.

## Context

- Execution truth is question-scoped (`docs/guides/state-artifacts.md`): `loop-state.json`
  owns the phase, `checkpoint.json` owns roadmap position, and projections are one-way.
- No artifact today answers "did this irreversible action already happen?". The one
  exception is the supervisor's `application_journal`, a five-state record
  (`result_bound` .. `effects_applied`) inside the dispatch attempt
  (`skills/autopilot-roadmap/scripts/orchestrator.py`), which guards dispatch application
  only.
- `phase_agent.py` retries a crashed phase with the same incoming PhaseRecord (D8), so any
  effect performed before the crash can be performed again.
- The work-queue projection already identifies a transition as
  `(change_id, phase, transition_sequence)` with
  `transition_sequence = LoopState.total_iterations`
  (`skills/autopilot/scripts/queue_projection.py`). This design reuses that definition.
- `skills/shared/` ships to consumer repositories through `install.sh` (`SHARED_LIBS`), so a
  module there must not need third-party packages at runtime.
- Roadmap constraints that bind this design: on-disk and coordinator-optional; all three
  tiers and cloud harnesses; never repeat a `never_replay` effect automatically; never
  infer death from a heartbeat; uncertainty resolves to quarantine plus escalation;
  deterministic identity; bounded artifacts with no transcripts; register the new
  authority in `state-artifacts.md` in the same change.

## Goals / Non-Goals

**Goals**

- A durable, append-only record per change of each effect's lifecycle.
- Keys that are stable across retries and distinct across distinct effects.
- Policy-driven resolution of interrupted effects that never executes anything unsafe.
- A small, typed, stable API that `ri-02`, `ri-05`, `ri-06` and `ri-08` can be planned against.
- Registration of the new authority and documentation of `application_journal` as its first
  specialized instance.

**Non-Goals**

- Wrapping existing call sites or adding the unwrapped-call guard (`ri-02`).
- Fork policy declaration or enforcement (`ri-03`, `ri-04`).
- Phase progress checkpoints (`ri-05`), abort (`ri-06`), executor adapter (`ri-08`).
- Changing supervisor code, `skills/supervise/SKILL.md`, or any dispatch schema.
- A coordinator copy of the journal, compaction, or rotation.

## Decisions

### D1: One append-only JSONL event log per change, state derived by fold

`openspec/changes/<change-id>/effects.jsonl` holds one JSON object per line. Each line is an
event (`requested`, `started`, `completed`, `failed`, `cancelled`, `quarantined`, `parked`). The state
of a key is computed by folding its events in file order; nothing is updated in place.

Derived states and legal transitions:

| State | Reached by | May go to |
|---|---|---|
| (none) | — | `requested`, `started` |
| `requested` | `request` | `started`, `cancelled` |
| `cancelled` | `cancel` | `requested`, `started` |
| `started` | `begin` | `completed`, `failed`, `quarantined`, `started` (replay, attempt + 1) |
| `indeterminate` | `fail(outcome="unknown")` | same as `started`, except `failed(not_performed)` |
| `failed` | `fail(outcome="not_performed")` | `started` (attempt + 1) |
| `quarantined` | `resolve_interrupted`, fold anomaly | `completed` or `failed`, only via `release_quarantine` |
| `completed` | `complete`, verified probe, operator release | terminal, absorbing |

`completed`, `failed` and `quarantined` lines carry the `attempt` they close, and are legal
only when it equals the key's current attempt (D8). It is 0 only when a merge anomaly left a
key with no `started` line, on the `quarantined` line and its operator release.

A `parked` line changes no state. It records that the park hook ran for the current
quarantine (D9).

Every line carries the full identity tuple and the key. The fold recomputes the key from the
identity fields and raises `JournalCorrupt` on mismatch, which detects hand edits.

*Why:* matches the roadmap wording, never rewrites history, and merges mechanically (D8).
*Rejected:* a mutable document (proposal Approach 2).

### D2: Key = SHA-256 of the canonical six-part tuple; payload hashed, never stored

```
operation_digest = "sha256:" + sha256(canonical_json(payload))
key              = "ek1_"    + sha256(canonical_json(
                       [1, change_id, phase, transition_sequence,
                        effect_kind, target, operation_digest]))
canonical_json   = json.dumps(value, sort_keys=True, separators=(",", ":"),
                              ensure_ascii=True)
```

- The leading `1` is the key version; `ek1_` makes it visible in the key.
- Payload values are restricted to str, int, bool, null, list and str-keyed dict. Floats are
  rejected because their text form is not stable across producers.
- A caller that intends two identical effects on one target (two identical comments) adds a
  discriminator to the payload, for example `{"body": ..., "occurrence": 2}`. The tuple
  itself is not extended.
- No clock, PID, host, cwd or random input. An AST guard test enforces this on the key path.

*Rejected:* a per-kind "change-scoped" key that normalizes `phase` and
`transition_sequence` so a re-entered SUBMIT_PR reuses the key. It departs from the
roadmap's tuple and hides a second identity rule inside the registry. Cross-transition
duplicates are left to `ri-02`, whose call sites can probe before executing (proposal open
question 3).

### D3: `EffectScope` is the shared definition of "which transition"

`EffectScope(change_id, phase, transition_sequence)` with two constructors:

- `EffectScope.from_loop_state(path)`: read-only; `phase = current_phase`,
  `transition_sequence = total_iterations`. This is byte-for-byte the queue projection's
  key, and it is the pair `ri-05` uses to name `phase-progress/<phase>-<transition_sequence>.jsonl`.
- `EffectScope.standalone(change_id, skill)`: `phase = "skill:<name>"`,
  `transition_sequence = 0`, for skills that run without a loop state.

`enter_escalate` increments `total_iterations`, so after an escalation the current scope
differs from the scope of the interrupted effect. `resolve_interrupted` therefore scans all
unresolved keys in the journal by default, not only the current scope.

### D4: Positive liveness evidence from a host-local lock, never from time

`begin` takes an exclusive, non-blocking `fcntl.flock` on a sidecar lock file and holds it
until the terminal event (or process death, when the kernel releases it). The lock file is
never tracked: it lives at `<git-dir>/effects-journal/<change-id>-<digest>.lock` (the
per-worktree git directory), where the digest is the first 16 hex characters of the
SHA-256 of the journal's real path. Outside a git checkout it lives in `.effects-journal/`
beside the journal, not in the temp directory: two processes with a different `TMPDIR` would
not share the lock. A second short lock serializes appends. Both paths are made absolute when the
journal is constructed, so a later `chdir` cannot separate the journal from its lock.

- `started` with the lock **held** by another process: `in_flight`; nothing is resolved.
- `started` with the lock **free**: no live process in this worktree is executing it. The
  effect is interrupted and is resolved by policy.
- A `started` entry that arrived from another host or worktree (through git) cannot be
  proven dead. It is also resolved by policy, which is safe in every case: `replayable` is
  safe to run twice by definition, `verify_then_skip` probes first, `never_replay`
  quarantines. One gap remains and is out of scope (proposal.md): if the other executor is
  alive, a probe can answer `absent` just before that executor acts. So a kind may be
  `verify_then_skip` only if its target refuses or absorbs a second execution. The seeded
  ones do: a repeated push is a no-op, and GitHub refuses a second pull request for a branch
  and a second merge. Any other kind is `never_replay`.

Only the journal instance that holds the lock for a key may `complete` or `fail` it. Any
other caller has no evidence about the running attempt and gets `IllegalTransition`; an
interrupted effect is closed by `resolve_interrupted` alone.

The lock is host-local, but the file is not: a merge or checkout during the execution can
replace the open attempt with one from another branch, possibly with the same attempt number.
The instance therefore keeps the exact `started` line it appended and records an outcome only
while that line is the open attempt. Otherwise `failed(not_performed)` for its own attempt
would clear the other one and allow a second execution. A refused outcome releases the lock,
and what the journal then holds is resolved by policy. `run_effect` checks the same just before
it calls `execute`, because an `on_append` observer can take long, and it does not execute an
attempt that a merge gave an unknown outcome meanwhile.

`lock_dir` exists for tests. Everything that writes one journal must use the same directory, and
the command line always uses the default one.

The effect lock is journal-wide, so effects of one change in one worktree run one at a
time. Effects are pushes, PR calls and deploys, which are sequential by nature; parallel
packages work in separate worktrees with separate files and locks.

*Rejected:* heartbeat or timestamp staleness (forbidden by the roadmap); locking the journal
file itself (a git checkout replaces the inode and would silently drop the lock).

### D5: Replay policies live in an explicit registry; stricter wins; unknown fails closed

`ReplayPolicy` is an ordered enum: `REPLAYABLE < VERIFY_THEN_SKIP < NEVER_REPLAY`.
`EffectKindRegistry` is an immutable mapping passed to the journal (no module-level mutable
state). `DEFAULT_REGISTRY` holds the seed catalog:

| Kind | Policy | Reason |
|---|---|---|
| `git_push` | `verify_then_skip` | Remote ref SHA is probeable |
| `pr_create` | `verify_then_skip` | "PR for this head branch exists?" is probeable |
| `pr_merge` | `verify_then_skip` | PR merged state is probeable |
| `pr_update` | `replayable` | Setting title/body/labels to a value is idempotent |
| `deploy` | `never_replay` | No generic proof of a half-applied deploy |
| `teardown` | `never_replay` | Conservative until `ri-02` supplies a probe |
| `issue_comment` | `never_replay` | No reliable probe without a marker convention |
| `coordinator_mutation` | `never_replay` | Only for mutations not already idempotency-keyed |
| `notification` | `never_replay` | Cannot be observed after the fact |

- Unknown kind at `begin`/`request`: error, nothing appended.
- The policy in force is recorded on the `started` line. At resolution the stricter of the
  recorded and the current policy applies, so loosening a policy in code never loosens an
  effect that was started under a stricter one, and tightening applies immediately.
- A recorded kind the resolving registry does not know is `never_replay`.
- `registry.with_kinds({...})` returns an extended registry; this is the seam for `ri-02`
  (more kinds, real probes) and `ri-08` (engine tool declarations).

### D6: `resolve_interrupted` decides, `run_effect` acts

`resolve_interrupted(probes=..., keys=None, scope=None, park=None)` appends only `completed`
(verified), `quarantined` or `parked` (D9) events and returns `Resolution` objects with an action of
`rerun`, `completed`, `quarantined` or `in_flight`. An effect that is no longer interrupted when
its turn comes has none. It never calls an execute callable.

`run_effect(journal, scope, kind, target, payload, execute, probe=None, park=None)` is the
wrapper call sites use: `begin` -> if `resolve_first`, resolve that key -> `execute()` at
most once -> `complete` / `fail`. An exception from `execute` is recorded as
`fail(outcome="unknown")` unless it is `EffectNotPerformed`; so is a returned result that
the journal cannot record, because `unknown` is resolved by policy and only a kind declared
safe to repeat, or one whose probe finds nothing, runs again. A `ProbeResult` is
`present(result)`, `absent` or `unknown`; a raised or missing probe counts as `unknown` and
quarantines. A replay budget (default 3 `started` events per key) quarantines a
`replayable` effect that keeps dying.

`run_effect` and `EffectsJournal.begin` are the two names the `ri-02` guard test anchors on.

### D7: Corruption rules: torn tail is safe to skip, everything else fails closed

Each append writes one line to an `O_APPEND` descriptor, repeating `os.write` only after a
short write, followed by `fsync` (and a directory `fsync` on creation). A final line that
does not parse can then only be a partial last append:

- If the torn line was a `started`, execution had not begun (D1 orders the write before the
  effect), so ignoring it is safe.
- If it was a terminal event, the key stays `started` and is resolved by policy, which is
  safe.

So a torn tail is skipped with a `torn_tail` warning, and the next append, holding the
append lock, truncates the file back to the end of the last complete line before it writes.
Starting the next append on a new line instead would turn the fragment into an invalid
interior line, and every later read would then fail closed.

A missing newline alone does not make a line torn. A cut-off JSON object never parses, so a
last line that does parse is complete: the append stopped one byte short, or an editor or a
merge dropped the newline. It is validated and folded like any other line, because skipping a
complete `started` would run a `never_replay` effect again. The next append writes the
missing newline first. Any other invalid line raises `JournalCorrupt` with the line number; the module
refuses all writes and never repairs from another artifact, as `state-artifacts.md`
requires of canonical state.

### D8: `merge=union` plus a conservative fold

`.gitattributes` gains `openspec/changes/**/effects.jsonl merge=union text eol=lf` (converted
line endings would change every `history_digest`). The warning in that
file about union merges applies to structured documents (`uv.lock`); a JSONL event log is
line-oriented and append-only, which is the case union merge is correct for. After a union
merge a key's events may interleave if both branches touched it. Fold rules: identical
duplicate lines are ignored; `completed` is absorbing (later conflicting events produce a
`merge_anomaly` warning, and so does an `executed` completion after `failed(unknown)` for the
same attempt); any other illegal sequence resolves the key to `quarantined` with
reason `merge_anomaly`. A closing line whose `attempt` is not the current one is such a
sequence: without the attempt number, a late `failed(not_performed)` for attempt 1 merged in
after `started` attempt 2 would close attempt 2 and allow a third execution. The same holds
for `failed(not_performed)` after `failed(unknown)` for one attempt: the writer records one
outcome per attempt, so two hosts disagree, and that is no proof that nothing happened.

An operator release needs more than the attempt number. Branches A and B both start attempt 1;
on A it is quarantined and released as `not_performed`; the merge puts B's `started` first.
A's verdict says nothing about B's run, but by state and attempt it would clear the anomaly
and allow another execution. Requiring a recorded quarantine does not help either: A's own
quarantine can be a recorded `merge_anomaly` while a third branch's line is new. So a release
stores `history_digest`, the hash of the key's lines it was decided on, and is legal only
where exactly those lines precede it. Sorting makes the digest independent of the order a
merge leaves. A refused verdict reopens the quarantine as unrecorded, so it parks once more.
The digest leaves out `parked` lines: they say nothing about the effect, and including them would
invalidate the digest an operator has just read from `status`.

The same digest protects the time before the write. `EffectRecord` carries it, and a decision
made on a record is accepted only while the journal still holds that history, checked under
the append lock. An operator passes back the digest from `status`, because a line can arrive
between reading the status and releasing. `run_effect` restarts an effect only on the history
that was resolved as `rerun`: a checkout can bring in an attempt with the same number that is
`never_replay`. `resolve_interrupted` binds its own lines the same way, because a probe can run
for a long time. If the history changed meanwhile, it decides again, up to three times, and then
reports `in_flight`. What an append leaves is computed from the line written, not by reading the
file again.

An illegal `started` line still uses up its attempt number. Otherwise the next attempt after a
release could get the same number, and a late outcome of the merged-in attempt would close it.

Because identical lines are dropped, the writer never appends one: when a line would repeat
an earlier one (`request`, `cancel`, `request` within one clock tick), its `at` moves forward
by a microsecond.

**Accepted limit: a checkout can take a line away.** The journal is a tracked file and lives in
the worktree. When all lines of a finished effect are discarded, or committed on one branch
before the worktree switches to a branch without them, the journal has no trace of the effect there
and `run_effect` runs it again. When only the closing line is lost, the effect counts as
interrupted and its policy decides. An ordinary switch with uncommitted lines keeps them, or git
refuses it. Only a store outside the tracked tree, shared by all worktrees and clones, could
prevent this. That is the cross-worktree uniqueness this change leaves out (see D4), and
the probe and target rule for `verify_then_skip` cover the kinds that have an external record.
The same holds for a checkout in the instant between the check under the append lock and the
write: git does not take that lock, so nothing in the module can exclude it.

`ri-03` declares the file's fork policy; this change only makes it mergeable.

### D9: Quarantine is recorded in the journal first; parking uses the existing escalate path

Order on quarantine: (1) append `quarantined` and `fsync`; (2) call the optional `park`
hook with the `Escalation`; (3) append `parked` and `fsync`; (4) raise `EffectQuarantined`. A
hook failure is a warning, never undoes step 1 and skips step 3.

The `parked` line is what makes parking survive a crash. A process that dies after step 1 leaves
a quarantine that nobody was told about, and `begin` only answers `blocked` from then on. So every
later `resolve_interrupted` or `run_effect` with a hook calls it for a quarantine that no
`parked` line acknowledges, whoever recorded the quarantine. `parked` carries the
`history_digest` of the quarantine, so an acknowledgement that a merge leaves behind never
silences a different one. An illegal line that a merge adds after the acknowledgement withdraws
it: the human was told about another history. It takes a line only when every closing line still has its room
(D10); without room it is a `park_not_recorded` warning and the hook is called again next time.

The hook is therefore called at least once, not exactly once: a crash between steps 2 and 3, or
two processes at once, repeat it. A repeated `runner.py escalate` keeps the run parked with
its first reason and adds one more phase-history entry. No lock is held while the hook runs.
*Rejected:* calling the hook on every blocked call, which adds a phase-history entry each time
and would park a run again after a human resumed it; writing an intent line before
`quarantined`, which needs the same acknowledgement and one more line.

A merge anomaly is first seen by the fold, which writes nothing. The next
`resolve_interrupted` or `run_effect` appends one `quarantined` line for it and then follows
the same order.

`Escalation` has `name = "effect_quarantined"`, `effect_kind`, `target`, `key`,
`policy`, `reason_code` and a rendered `text`:
`effect_quarantined: <kind> on <target> (key <12-char prefix>): <reason_code>`.
Reason codes are a closed set: `never_replay_interrupted`, `probe_unknown`,
`probe_missing`, `replay_budget_exhausted`, `unknown_kind`, `merge_anomaly`,
`journal_full`.

`skills/autopilot/scripts/effects_park.py` provides `park_on_quarantine(change_id)`, which
returns a hook that invokes the existing `runner.py escalate --change-id --reason <text>`
command path. That path is already the sole writer for a host-side park
(`_cmd_escalate` -> `enter_escalate`). A run that is already DONE cannot be parked: the
command says so on stdout and still exits 0, and the hook raises on that line so the caller
sees a `park_hook_failed` warning instead of silence. No new `park.kind` is added, so
`dispatch-result.schema.json`, `gate_router.ANSWER_PATHS` and the supervisor schemas are
untouched. The shared module does not import autopilot; the dependency points from autopilot
to shared.

The journal stays authoritative only for the effect ("outcome unknown, blocked"); the loop
state stays authoritative for "the run is parked". Standalone skills pass no hook and must
stop on `EffectQuarantined`.

`release_quarantine(key, verdict, decided_by, history_digest, result=None)` is the only
exit: `happened` appends `completed` (resolution `operator`), `not_performed` appends
`failed` (resolution `operator`) so the effect may be begun again. `decided_by` is
required, and so is `history_digest`, which names the history the human looked at (D8).
It takes the effect lock and raises `EffectInFlight` while a live process holds it. A merge can
quarantine an effect during its execution; a `not_performed` verdict at that moment would let the
effect run again after the first execution succeeds. The lock covers the whole journal, so a
release also waits for an unrelated effect.

A verdict decided during the run must not become valid when the run ends: the refused outcome
leaves no line, so the digest stays the same. `status` therefore gives no digest while the lock
is held, and the operator looks at the target after a status that does.

A `quarantined` line can be visible before it is durable, or stay unsynced after a crash. Before
parking a quarantine that an earlier call recorded, `resolve_interrupted` therefore reads it under
the append lock and syncs the file.

### D10: Bounds and content rules

- Line <= 4096 bytes; journal <= 2000 lines (`JournalFull`, fail closed, no compaction).
- `requested` and `started` lines are refused unless the journal also has room for every line
  the open effects may still need (`started`: 3, for `failed(unknown)`, `quarantined` and the
  release). Closing lines use that room, so an effect that was allowed to run can always have
  its outcome recorded. Another attempt needs that room again. When it is missing,
  `resolve_interrupted` quarantines with `journal_full` instead of answering `rerun`: an
  effect left `started` could be neither run nor released. A `parked` line closes nothing, so it
  is refused when it would take that room. A `quarantined` line for a merge anomaly states what
  the fold already says, so it is only written if its release and the other effects' lines still fit; otherwise the
  caller gets a `quarantine_not_recorded` warning. A union merge can still exceed the limit; that journal refuses all
  appends.
- `target`: single line without control characters, <= 256 chars. `result`: flat, <= 8 entries, keys
  `^[a-z][a-z0-9_]{0,31}$`, values single-line str <= 512, int, bool or null.
- `error`: `{code, exit_code}` only. No free-text message, so stderr (which can contain
  tokens) never reaches a tracked file and the module needs no sanitizer dependency.
- Any string with URL userinfo is rejected.
- `at` (UTC ISO-8601) is recorded for humans from an injectable clock and is excluded from
  identity and from fold logic.

### D11: Schema is canonical in `openspec/schemas/`; the module validates with the standard library

The draft `contracts/schemas/effects-journal-entry.schema.json` is promoted byte-identically
to `openspec/schemas/effects-journal-entry.schema.json`. The module validates lines with
hand-written checks so it stays dependency-free in consumer installs. A conformance test
(test environment only, using `jsonschema`) runs a shared corpus of valid and invalid
fixtures through both validators and fails on any disagreement. No `install_assets` copy is
needed because nothing reads the schema at runtime. The drift test finds the change-local
draft with `change_dir()`.

### D12: Observer seam instead of a coordinator projection

`EffectsJournal(..., on_append=callable)` is invoked after each durable append with a copy
of the line. Exceptions are caught and surfaced as an `observer_failed` warning. The module
has no read path from the observer. A write from inside the observer is refused: it runs
while the effect lock is still held, so a `complete` there could overrule the failure being
reported. A coordinator projection, if built later, plugs in here
and inherits the persist-first ordering.

### D13: Documentation placement

- `docs/guides/state-artifacts.md`: one inventory row and an "Effect resolution" section.
  The eight numbered rehydration steps are not renumbered, because
  `tests/state-artifacts`, the supervise skill and design references pin them.
- `docs/guides/effects-journal.md`: API guide, policy table, operator procedure for a
  quarantine, and the `application_journal` mapping:

  | `application_journal` | Effects journal |
  |---|---|
  | `result_bound` | `requested` |
  | `callback_started`, `callback_acknowledged`, `terminal_persisted` | `started` (sub-steps of one effect) |
  | `effects_applied` | `completed` |
  | "never replay delegated apply or its callback" | `never_replay` |
  | `unknown` task evidence -> quarantine | `quarantined` |

- `skills/supervise/SKILL.md` is not edited: it is mirrored byte-identically and guarded by
  prose-free-gate tests, and the roadmap asks for documentation, not a rewrite.

### D14: Minimal operator CLI on the module

`python3 skills/shared/effects_journal.py status|release`. Exit codes for `status`: 0 clean,
3 unresolved, 4 quarantined (the same number `runner.py` uses for a parked gate), 2 usage
or corrupt journal. `release` wraps `release_quarantine`. This gives operators and `ri-06` a
way to inspect and unblock without hand-editing an append-only file.

### Fitness Functions

| NFR (from proposal.md) | Verifying check | Status |
|------------------------|-----------------|--------|
| Resilience: 0 duplicate executions for `verify_then_skip` / `never_replay` across SIGKILL | `skills/tests/shared/test_effects_journal_fault_injection.py` (subprocess killed at each append boundary, recording executor) | new (task 6.2) |
| Resilience: `replayable` re-run exactly once | same suite | new (task 6.2) |
| Determinism: identical keys across processes; no clock in key path | `test_effects_journal_keys.py` (two subprocesses with different `TZ`, cwd, faked clock) plus AST guard | new (task 2.1) |
| Bounded size: <= 4096 bytes/line, <= 2000 lines | `test_effects_journal_entries.py`, `test_effects_journal_storage.py` | new (tasks 3.1, 3.3) |
| Performance: fold of 2000 lines <= 100 ms typical, fail > 1 s | timing test in `test_effects_journal_storage.py` | new (task 3.3) |
| Portability: 0 third-party imports | AST import guard in `test_effects_journal_guards.py` | new (task 7.1) |
| Operability: every quarantine names kind, target, key prefix, reason | `test_effects_journal_resolution.py`, `test_effects_park.py` | new (tasks 5.3, 9.1) |
| Compatibility: existing suites green | `uv run pytest tests/state-artifacts tests/supervise tests/autopilot` in wp-integration | existing |

## Interfaces later roadmap items build on

`contracts/api/effects_journal.pyi` is the signature-level contract; a conformance test
(task 7.1) fails if the module's public names or parameters drift from it. Dependencies in
`roadmap.yaml`: `ri-02`, `ri-05`, `ri-06` and `ri-08` depend on `ri-01` directly; `ri-07`
(through `ri-06`) and `ri-09` (through `ri-02` and `ri-08`) depend on it transitively.

| Item | Builds on | Notes |
|---|---|---|
| `ri-02` route skill side effects | `run_effect`, `EffectScope.from_loop_state` / `.standalone`, `Probe` / `ProbeResult`, `EffectNotPerformed`, `DEFAULT_REGISTRY.with_kinds`, `park_on_quarantine` | The guard test anchors on calls being inside `run_effect` (or between `begin` and `complete`). `ri-02` supplies real probes and may loosen a seed policy only together with its probe. Standalone skills pass an explicit journal path if they have no change directory. |
| `ri-05` phase progress and resume | `EffectScope` (same `<phase>-<transition_sequence>` pair), `EffectsJournal.effects_for_scope`, `lookup`, `EffectState` | Resume asks "is there a `started` or `completed` effect for this step?" through the read API; it never writes the journal except through `run_effect`. |
| `ri-06` cascading abort | `request` / `cancel` (cancel `requested` effects), `resolve_interrupted`, `Resolution.action`, `Escalation`, `blocking_escalations`, `release_quarantine`, CLI `status` exit codes | "Started `never_replay` effect leaves the node parked" is `Resolution.action == "quarantined"`. A dedicated park kind, if wanted, belongs here. |
| `ri-07` supersede aborted items | none directly | Reads terminal state that `ri-06` writes. |
| `ri-08` executor boundary | `ReplayPolicy` ordering, `EffectKindRegistry.with_kinds`, unknown-kind = `never_replay` rule | "Engine tool declared non-replayable maps to `never_replay`" is a registry extension. |
| `ri-09` Atomic executor | journal line shape (schema) | An engine-backed phase must produce the same `effects.jsonl` lines as a vendor-CLI phase. |
| `ri-03` / `ri-04` fork policies (no dependency edge) | artifact path pattern, `merge=union` rule | Expected policy is `fresh` per new change; this change does not declare it. |

Stability rule: names in the `.pyi` and values in the schema enums are additive-only after
this change lands. Removing or renaming one requires `schema_version` 2 or a new `ek2_`
key version.

## Alternatives Considered

- **Mutable JSON document per change or an `effects` field in `loop-state.json`**: not
  append-only, conflicts on every parallel merge, unusable without a loop state.
- **Coordinator table as primary store**: violates coordinator-optional; second source of
  truth.
- **Change-scoped keys for selected kinds**: see D2.
- **New `park.kind = effect_quarantined`**: correct long-term shape but touches four
  schemas and the dispatch closure tests; deferred to `ri-06` (D9).
- **Heartbeat or TTL to detect dead effects**: forbidden by the roadmap constraints.
- **Storing a sanitized error message**: needs the session-log sanitizer (a cross-skill
  dependency for a shared library) and still risks leaking output; codes only (D10).
- **Compaction when the journal fills**: rewrites an append-only authority; fail closed.
- **Decomposing `effects_journal.py` into a package of several files**: considered because
  the module is the largest single unit (about 650 lines). Kept as one file so the consumer
  install and the import bootstrap stay identical to the other `shared/` modules; the work
  is split by concern into S/M tasks instead (tasks 2 to 8), none of which is L.

## Risks / Trade-offs

| Risk | Impact | Mitigation |
|---|---|---|
| `completed` is written after the effect, so the last line of a push is not in the pushed commit | Another clone sees `started` only | By design: the on-disk journal protects the same worktree; other clones resolve by policy (probe or quarantine). The journal never commits or pushes itself, which would be an unjournaled effect. Documented in the guide. |
| Conservative seed policies quarantine often (comments, notifications) before `ri-02` adds probes | Operator interruptions | No call site uses the journal until `ri-02`; `ri-02` owns loosening with proof. `release` CLI makes unblocking one command. |
| Journal-wide effect lock serializes effects in one worktree | A long deploy delays a comment | Accepted (D4); effects in one change worktree are sequential in practice. |
| Union merge interleaves one key's events from two branches | Wrong state | Conservative fold: `completed` absorbs, anything illegal quarantines (D8). Test with real `git merge`. |
| Identical intended effects collapse to one key | Second effect skipped | Documented discriminator in payload (D2). |
| `fcntl` is POSIX-only | No Windows support | Same constraint as existing `checkpoint.py` and `candidate_work.py`. |
| Six downstream items plan against this API | Churn if it changes | `.pyi` contract plus conformance test; additive-only rule. |
| Gate 1 defaults were assumed, not confirmed | Rework if Jan chooses differently | Open questions are isolated to D2, D5, D9 and the capability name; each is a localized change. |

## Migration Plan

- Additive only. No existing file format changes; no caller is wired in this change.
- Rollout: merge; `ri-02` starts routing call sites.
- Rollback: revert the change. No journal exists in any change until `ri-02` lands, so there
  is no data to migrate back. The `.gitattributes` rule is inert without journal files.
