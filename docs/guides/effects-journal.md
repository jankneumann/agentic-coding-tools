# Effects Journal

The effects journal records every external effect a change performs (a push, a PR call, a
deploy, a comment, a notification) so that a resumed or retried session neither repeats an
effect that already happened nor loses one that did not. It answers one question per
effect: **did this effect happen, and with what observable result?** It never decides the
current phase, package status or roadmap position; loop state and the roadmap checkpoint stay
authoritative for those (see [Durable State Artifacts](state-artifacts.md)).

The module is `skills/shared/effects_journal.py`. It uses only the Python standard library
and does not depend on the coordinator.

## Where it lives

- File: `openspec/changes/<change-id>/effects.jsonl`, one JSON object per line, append-only,
  held in the change feature worktree and branch beside `loop-state.json`.
- Line schema: `openspec/schemas/effects-journal-entry.schema.json`. The module validates
  every line with hand-written checks that mirror the schema; a test corpus keeps the two in
  agreement.
- Bounds: at most 4096 bytes per line and 2000 lines per journal. A full journal refuses
  writes (`JournalFull`); it is never compacted. A new effect is refused slightly before the
  limit, while there is still room to record the outcome of every effect already open. An
  interrupted effect with no room for another attempt is quarantined with `journal_full`.
- Lock files are never tracked. They live under the worktree's own git directory
  (`<git-dir>/effects-journal/`), or in `.effects-journal/` beside the journal outside a git
  checkout.
- A journal or lock file that is a symbolic link is refused with `OSError`.

**The journal never commits or pushes itself.** Committing or pushing would be an external
effect with no journal entry of its own. The file is committed with the rest of the change by
whatever workflow step commits the change. A `completed` line written after a push is
therefore not part of the pushed commit; the worktree's on-disk journal protects that
worktree, and another clone resolves the effect by policy.

## Lifecycle

Each line is an event. The state of an effect is the fold of its events in file order;
nothing is rewritten in place.

| State | Reached by | May go to |
|---|---|---|
| (none) | | `requested`, `started` |
| `requested` | `request` | `started`, `cancelled` |
| `cancelled` | `cancel` | `requested`, `started` |
| `started` | `begin` | `completed`, `failed`, `quarantined`, `started` (attempt + 1) |
| `indeterminate` | `fail(outcome="unknown")` | as `started`, except `failed` with outcome `not_performed` |
| `failed` | `fail(outcome="not_performed")` | `started` (attempt + 1) |
| `quarantined` | `resolve_interrupted`, a merge anomaly | `completed` or `failed`, only through `release_quarantine` |
| `completed` | `complete`, a verified probe, an operator release | terminal |

The `started` line is fsynced before the effect runs, and `completed` or `failed` after it.
Only the journal instance that began the effect, and so holds its lock, may record that
outcome with `complete` or `fail`. When no process holds the lock any more,
`resolve_interrupted` may record a verified completion or a quarantine instead. Each `completed`, `failed` or `quarantined` line names the attempt it closes, so a
line merged in from an older attempt never decides a newer one. A `parked` line changes no
state: it records that the park hook ran for the current quarantine.

## API

```python
from shared.effects_journal import EffectScope, EffectsJournal, run_effect

journal = EffectsJournal.for_change("openspec/changes/<change-id>")
scope = EffectScope.from_loop_state("openspec/changes/<change-id>/loop-state.json")

result = run_effect(
    journal, scope, "pr_create", "owner/repo:feature-branch",
    {"head": "feature-branch", "base": "main"},
    execute=lambda: {"number": 42, "url": "https://github.com/owner/repo/pull/42"},
    probe=find_open_pr,   # optional: verifies an interrupted attempt
    park=None,            # optional: called when the effect is quarantined
)
```

- `run_effect` is the call-site wrapper: `begin`, resolve an interrupted attempt by policy,
  run `execute` at most once, then record `completed` or `failed`. A second call for a
  completed effect returns the recorded result without running `execute`.
- An exception from `execute` is recorded as `failed` with outcome `unknown` and re-raised.
  Raise `EffectNotPerformed(code)` instead when the effect definitively did not happen; it
  is recorded with outcome `not_performed`, so the effect may be begun again. If the journal
  cannot record the outcome, you still get the original exception, with an
  `effect_outcome_not_recorded` note, and the effect stays unresolved.
- If a merge or checkout replaces the running attempt in the journal, its outcome is refused
  (`IllegalTransition`, or that note if `execute` raised): it says nothing about the attempt that is there now. The next call
  resolves that one by policy. A checkout in the instant between that check and the write cannot
  be detected, because git does not take the journal's lock.
- A returned `result` the journal cannot record counts as outcome `unknown`, so a `replayable`
  effect runs again.
- `result` holds the effect's observable outcome only: a PR number, a URL, a commit SHA. It is
  a flat object of at most 8 entries. Never put output, transcripts or secrets in it; strings
  with URL credentials are rejected.
- `EffectScope.from_loop_state(path)` reads `current_phase` and `total_iterations` without
  writing anything. `EffectScope.standalone(change_id, skill)` is for skills that run without
  a loop state (phase `skill:<name>`, sequence `0`).
- Lower-level calls: `request`, `begin`, `complete`, `fail`, `cancel`,
  `resolve_interrupted`, `release_quarantine`; reads: `lookup`, `effects`,
  `effects_for_scope`, `unresolved`, `blocking_escalations`, `warnings`.
- `on_append` (constructor argument) receives a copy of each line after it is durable. Its
  failures become `observer_failed` warnings and never fail the journal operation. This is
  the seam for a later coordinator projection; nothing an observer returns is written back,
  and an observer that writes to the journal is refused.
- `lock_dir` (constructor argument) is for tests. Everything that writes one journal must use
  the same lock directory, and the command line always uses the default one.

The signature-level contract is `contracts/api/effects_journal.pyi` in the change that added
the module. After that change, the surface is additive-only.

## Effect keys

```
operation_digest = "sha256:" + sha256(canonical_json(payload))
key              = "ek1_" + sha256(canonical_json(
                       [1, change_id, phase, transition_sequence,
                        effect_kind, target, operation_digest]))
canonical_json   = sorted keys, compact separators, ASCII only
```

The key never includes a clock, process id, host, working directory or random value, so
every process computes the same key for the same effect. The payload is hashed, never stored.
Payload values may be strings, integers, booleans, null, lists and string-keyed objects;
floats are rejected because their text form is not stable.

Two identical effects on one target in one transition (for example the same comment posted
twice on purpose) would share a key, and the second would be skipped as already done. A
caller that means both adds a discriminator to the payload, such as
`{"body": "...", "occurrence": 2}`.

## Replay policies

When an effect is found `started` and no live process in the worktree holds its lock, its
policy decides what happens:

| Policy | On an interrupted attempt |
|---|---|
| `replayable` | Run it again, up to a budget of 3 `started` events per effect; then quarantine. |
| `verify_then_skip` | Probe: `present` records `completed` with the probed result; `absent` runs it again (within the same budget); `unknown`, a missing probe or a probe that raises quarantines. |
| `never_replay` | Quarantine. |

Seed catalog (`DEFAULT_REGISTRY`):

| Kind | Policy |
|---|---|
| `git_push` | `verify_then_skip` |
| `pr_create` | `verify_then_skip` |
| `pr_merge` | `verify_then_skip` |
| `pr_update` | `replayable` |
| `deploy` | `never_replay` |
| `teardown` | `never_replay` |
| `issue_comment` | `never_replay` |
| `coordinator_mutation` | `never_replay` |
| `notification` | `never_replay` |

An unknown kind is refused at `begin` and `request`. The policy in force is recorded on the
`started` line, and at resolution the stricter of the recorded and the current policy
applies, so loosening a policy in code never loosens an effect already started. A recorded
kind that the registry no longer knows is quarantined. `DEFAULT_REGISTRY.with_kinds({...})`
returns an extended registry.

Register a kind as `verify_then_skip` only if its target refuses or absorbs a second
execution, as git and GitHub do for the seeded ones. The lock sees only this worktree, so a
probe can answer `absent` while an executor in another worktree is still about to act.
Creating a ticket through an API that accepts duplicates, for example, is `never_replay`.

## Damaged and merged journals

- A torn final line (a partial last append) is skipped with a `torn_tail` warning and cut back
  on the next write. This is safe: a torn `started` means the effect had not begun, and a torn
  terminal event leaves the effect `started`, which is resolved by policy. A last line that
  lacks only its newline is not torn: it counts, and the next write adds the newline.
- Any other invalid line, a line over 4096 bytes, or a line whose key does not match its
  identity fields, raises `JournalCorrupt` naming the line number, and every write is refused.
  The journal is never repaired from loop state, git history or the coordinator; a human fixes
  or removes the line.
- The file merges with `merge=union` (see `.gitattributes`). After a merge, identical
  duplicate lines are ignored, `completed` stays `completed` (a conflicting outcome gives a
  `merge_anomaly` warning), and any other illegal sequence quarantines the effect with reason
  `merge_anomaly`. The next `run_effect` or `resolve_interrupted` records that quarantine in
  the journal and calls the park hook.
- An operator release covers only the lines it was decided on (`history_digest`). If a line
  for that effect arrives after you read the status, the release is refused. If a merge
  puts another branch's line for that effect before the release, the effect is quarantined
  again as `merge_anomaly` and needs a new verdict that takes both branches into account.
- **A lost line can cause a second execution.** The journal protects only what is in the file.
  If you discard all of a finished effect's lines, or commit them on one branch and then switch
  the worktree to a branch without them, the effect has no history there and runs again. If only
  its `completed` line is lost, the effect counts as interrupted and its policy decides: a
  `never_replay` effect is quarantined, `verify_then_skip` asks the probe. Switching
  with uncommitted journal lines keeps them, or git refuses the switch. Finish a change on the
  branch that holds its journal. A guarantee across branches would need a store outside the
  tracked tree.

## When an effect is quarantined

A quarantine means the journal cannot tell whether the effect happened. Order of events:
the `quarantined` line is fsynced, then the optional `park` hook is called, then a `parked` line
records that it succeeded, then `EffectQuarantined` is raised. While the quarantine stands,
`begin` returns `blocked` for that effect.

Until there is a `parked` line, every later `run_effect` or `resolve_interrupted` with a hook
calls it again, so a failed hook or a crash in between is not lost. A hook must tolerate being
called twice for one quarantine: a process can die after the hook and before the `parked` line.
An illegal line that a merge adds after the `parked` line withdraws it, so the hook is called again.
A `park_not_recorded` warning means that the journal had no spare line for it. A
`quarantine_not_recorded` warning means the same for the `quarantined` line of a merge anomaly:
the effect is still quarantined and the last free line is kept for the release. In both cases
the hook is called again on every run until the release.

The escalation text names the effect:
`effect_quarantined: <kind> on <target> (key <12-character prefix>): <reason_code>`.
Reason codes: `never_replay_interrupted`, `probe_unknown`, `probe_missing`,
`replay_budget_exhausted`, `unknown_kind`, `merge_anomaly`, `journal_full`. Releasing a
`journal_full` quarantine records the verdict, but that journal has no room to run the effect
again.

In autopilot, `skills/autopilot/scripts/effects_park.py` provides
`park_on_quarantine(change_id)`. Call it from the root of the run's worktree: its hook stays
bound to that directory. The hook runs `runner.py escalate` with the escalation text
as the reason, so the run parks in ESCALATE through the same path as any other host
escalation. A repeat leaves the run parked with its first reason and adds one phase-history
entry. A run that is already DONE cannot be parked; the hook then reports
`park_hook_failed` as a warning on `EffectQuarantined`. Standalone skills pass no hook and
stop on `EffectQuarantined`.

Operator procedure:

1. Inspect the journal from the repository root:
   `python3 skills/shared/effects_journal.py status --change-id <change-id>`
   (add `--json` for a machine-readable report). Exit codes: `0` clean, `3` an effect is
   unresolved, `4` an effect is quarantined, `2` a usage error or a corrupt journal. While an
   effect is running it says so and prints no `history-digest`: wait until it has ended and
   read the status again before step 2. The check takes the effect lock for a moment, so an
   effect that starts at that instant can get `EffectInFlight`; nothing ran, call it again.
2. Check the target system yourself: did the deploy run, was the comment posted, does the
   PR exist?
3. Record the verdict:
   `python3 skills/shared/effects_journal.py release --change-id <change-id> --key <key> --verdict happened --decided-by <name> --history-digest <digest> [--result url=... --result number=42]`
   or `--verdict not_performed`. `<digest>` is the effect's `history-digest` in the status you
   decided on. `--key` takes the full key or the 12-character prefix in the
   escalation text. `happened` records `completed`, so the effect is not run again;
   `not_performed` records `failed`, so the next attempt runs it. Both apply to the recorded
   key, which includes the transition. An escalation raises `total_iterations`, so a resumed
   run that builds its scope from `loop-state.json` gets a new key and runs the effect
   whatever the verdict was. A caller that can resume must pass the scope of the recorded
   effect, or look for the effect in `effects()` first. Exit codes: `0` released,
   `1` the effect is not quarantined, its history changed since that status, or an effect is
   still running in this worktree (wait for it to end; then go back to step 1), `2` a usage
   error or a corrupt journal.
   The same call in code is `journal.release_quarantine(key, verdict=..., decided_by=..., history_digest=...)`.
4. Resume the run as for any other escalation.

## The supervisor's `application_journal` as an instance

The supervisor's `application_journal` is the first specialized instance of this pattern: a
journal of one kind of effect (applying a delegated result) with its own states. Its states
map onto the effects journal's lifecycle:

| `application_journal` | Effects journal |
|---|---|
| `result_bound` | `requested` |
| `callback_started`, `callback_acknowledged`, `terminal_persisted` | `started` (sub-steps of one effect) |
| `effects_applied` | `completed` |
| "never replay delegated apply or its callback" | `never_replay` |
| `unknown` task evidence leading to quarantine | `quarantined` |

The supervisor keeps its own journal; this mapping documents the shared semantics so later
work can move it onto this module without changing behavior.
