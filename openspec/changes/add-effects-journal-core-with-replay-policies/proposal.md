# Add effects journal core with replay policies

> Change ID: `add-effects-journal-core-with-replay-policies`
> Parent roadmap: `durable-execution`, item `ri-01` (priority 1, effort M, no dependencies)
> Tier: local-parallel (coordinator unavailable at planning time; the change crosses the
> shared library, autopilot scripts, `openspec/schemas/` and `docs/guides/`)
> Planning status: Gate 1 and Gate 2 are **not yet answered by Jan**. See
> "Open Questions for Jan" and "Selected Approach".

## Why

Irreversible actions taken inside a phase have no ledger today. `git push`, PR creation,
merges, deploys, coordinator mutations and external notifications run inside skill scripts
with no record of "requested / started / finished". When a phase crashes and is retried
(`phase_agent.py`, design D8), the retry cannot tell whether the PR or the deploy already
exists, so it either repeats the action or relies on luck. The supervisor solved this for
one case only: `application_journal` records dispatch application so an applied effect is
never replayed (`skills/supervise/SKILL.md`, `skills/autopilot-roadmap/scripts/orchestrator.py`).

The durable-execution roadmap makes this record the Phase 1 safety foundation. Later items
consume it directly (`ri-02` routes skill side effects through it, `ri-05` consults it on
phase resume, `ri-06` resolves effects by policy during abort, `ri-08` maps executor tool
declarations onto its policies) or transitively (`ri-07` through `ri-06`, `ri-09` through
`ri-02` and `ri-08`). The guarantee "no irreversible action is repeated silently after an
interruption" has to exist before any of them can be built, and its interfaces have to be
stable enough that six changes can be planned against them.

## What Changes

- **New shared module** `skills/shared/effects_journal.py` (standard library only, shipped
  to consumer repositories with the rest of `shared/`). It is the single writer of the
  journal.
- **New durable artifact** `openspec/changes/<change-id>/effects.jsonl`: an append-only
  JSONL event log, one bounded line per lifecycle event, authoritative for exactly one
  question: "did this effect happen?".
- **Deterministic idempotency keys** derived from
  `(change_id, phase, transition_sequence, effect_kind, target, operation_digest)`.
  `operation_digest` is a SHA-256 over the canonical JSON of the effect's intended payload.
  The payload itself is never stored.
- **Lifecycle API**: `request`, `begin`, `complete`, `fail`, `cancel`, `resolve_interrupted`,
  `release_quarantine`, read helpers (`lookup`, `effects_for_scope`, `blocking_escalations`),
  and one orchestration wrapper, `run_effect`, which later items use as the only sanctioned
  way to perform an effect.
- **Replay policy registry** with three policies (`replayable`, `verify_then_skip`,
  `never_replay`), a seed catalog of effect kinds, fail-closed handling of unknown kinds, and
  a "stricter policy wins" rule when the recorded and the current policy differ.
- **Interrupted-effect resolution**: `replayable` is re-run, `verify_then_skip` probes the
  world and records `completed` without a second side effect, `never_replay` is quarantined
  with a named escalation and nothing is executed. Uncertainty always resolves to quarantine.
- **Park hook** `skills/autopilot/scripts/effects_park.py`: when a loop state exists, a
  quarantine parks the run through the existing `runner.py escalate` path with a reason that
  names the effect. No new park kind and no dispatch-result schema change.
- **Schema** `openspec/schemas/effects-journal-entry.schema.json` (Draft 2020-12), promoted
  byte-identically from this change's `contracts/` draft, with a drift test.
- **Operator CLI** on the module: `status` (read-only) and `release` (resolve a quarantine
  with a recorded human verdict).
- **Merge rule**: `.gitattributes` gains `openspec/changes/**/effects.jsonl merge=union` so
  package branches that each appended lines merge without conflict.
- **Documentation**: `docs/guides/state-artifacts.md` gains the effects-journal row (holder,
  writer, authority, consumers, missing/stale behavior) and an "Effect resolution" section;
  a new `docs/guides/effects-journal.md` documents the API and describes the supervisor's
  `application_journal` as the first, specialized instance of the pattern. The supervisor
  code and `skills/supervise/SKILL.md` are not changed.

Nothing here is **BREAKING**. No existing skill calls the journal after this change; wiring
call sites is `ri-02`.

## Non-Functional Requirements

| Attribute | Metric | Target | Verified by (phase) |
|-----------|--------|--------|---------------------|
| Resilience | Duplicate executions of a `verify_then_skip` or `never_replay` effect across a `SIGKILL` injected between `started` and `completed` | 0 across the full policy x kill-point matrix | Fault-injection suite (`test_effects_journal_fault_injection.py`), IMPLEMENT and VALIDATE |
| Resilience | Re-executions of a `replayable` effect after one interruption | exactly 1 | Same fault-injection suite |
| Determinism | Key equality for identical inputs across two processes with different clock, PID and working directory | 100% of sampled inputs equal; no key input reads the clock | Key unit tests plus an AST guard forbidding `time`/`datetime`/`uuid`/`random` in the key path |
| Bounded size | Bytes per journal line; lines per journal | <= 4096 bytes; <= 2000 lines | Entry-bound unit tests; `JournalFull` test |
| Performance | Time to fold a full 2000-line journal on local disk | <= 100 ms typical; the test fails above 1 s | `test_effects_journal_storage.py` timing test |
| Portability | Third-party imports in `skills/shared/effects_journal.py` | 0 | AST import guard test |
| Operability | Quarantines whose escalation names effect kind, target, key prefix and reason code | 100% | Resolution unit tests; park-hook tests |
| Compatibility | Existing suites `tests/state-artifacts`, `tests/supervise`, `tests/autopilot` | unchanged and green | wp-integration |

## Approaches Considered

### Approach 1: Change-local append-only JSONL event log with fold-on-read (Recommended)

Each lifecycle event is one appended line in `openspec/changes/<change-id>/effects.jsonl`.
The current state of an effect is derived by folding its events in file order. A host-local
advisory lock held for the duration of an effect gives positive evidence of whether a
`started` entry is still in flight. A `merge=union` attribute lets parallel branches merge.

- Pros:
  - Matches the roadmap text literally (append-only, lives with the change, travels with
    the branch, survives coordinator outages).
  - Crash-safe by construction: a single `O_APPEND` write plus `fsync`; a torn final line is
    always safe to ignore (design D7).
  - History is reviewable in a PR, one line per event, and never rewritten.
  - Parallel package branches merge mechanically.
  - Standard library only, so it ships in the consumer install without new dependencies.
- Cons:
  - Reads fold the whole file. Acceptable because the file is capped at 2000 lines.
  - Union merges can interleave events for a key that both branches touched; the fold has
    to tolerate that and resolve anomalies conservatively (quarantine).
  - A local lock proves liveness only on the same host and worktree. Other cases fall back
    to the replay policy, which is safe by design but can quarantine more often.
- Effort: M

### Approach 2: Mutable per-change state document rewritten atomically

Keep one JSON document (`effects.json`, or an `effects` field inside `loop-state.json`) with
one record per key, rewritten with temp-file-plus-rename on every transition. This is the
shape of `checkpoint.json` and of the supervisor's `application_journal` dict.

- Pros:
  - O(1) lookup, trivially simple readers, a familiar pattern in this repository.
  - No fold and no merge-anomaly handling.
- Cons:
  - Not append-only; it contradicts the roadmap item and loses the event history.
  - Every transition rewrites the file, so two package branches always conflict.
  - The `loop-state.json` variant fails for skills that run outside autopilot
    (`/cleanup-feature`, `/merge-pull-requests`), which have no loop state, and it would
    change the loop-state digests the supervisor verifies.
- Effort: M

### Approach 3: Coordinator-backed idempotency ledger with local fallback

Store effects in a coordinator table with a unique constraint on the key, exposed through
the coordination bridge, and fall back to a local file when the coordinator is unreachable.

- Pros:
  - True cross-worktree, cross-host uniqueness and liveness.
  - Queryable from the kanban and supervisor surfaces.
- Cons:
  - Inverts the roadmap constraint that every new artifact lives on disk with the change
    and that any coordinator copy is an optional projection.
  - Two stores need reconciliation, which is the "second source of truth" the roadmap
    forbids.
  - Needs a migration, an API endpoint, bridge bindings and policy work.
- Effort: L

### Recommended

Approach 1. It is the only one that satisfies the roadmap constraints as written
(append-only, coordinator-optional, travels with the branch), and its two real costs are
bounded: the fold is capped by the journal size limit, and merge anomalies resolve to
quarantine, which is the rule the roadmap already mandates for uncertainty. Approach 2
conflicts on every parallel merge and cannot serve skills without a loop state. Approach 3
is a larger change that makes the coordinator a dependency of a safety mechanism that must
work without it; its useful part (a queryable copy) can be added later as a one-way
projection through the observer seam this plan leaves in place.

### Selected Approach

**Approach 1 — Approved by Jan on 2026-12-10 at Gate 2; open-question defaults he did not change are kept as written.**

Gate 1 was not answered interactively. All later artifacts (specs, design, tasks,
contracts, work packages) are written against Approach 1. Not selected:

- Approach 2 (mutable state document): rejected for parallel-merge conflicts and for the
  lack of a loop state outside autopilot.
- Approach 3 (coordinator-backed ledger): rejected as primary store; kept possible as a
  later projection.

## Open Questions for Jan (assumed defaults)

These are the discovery and direction questions the skill would have asked. Each default
below was assumed by the planner and is not Jan's answer.

1. **Capability name.** The scaffold put the spec under a placeholder capability
   `durable-execution`. Should the requirements live in a new, narrow capability?
   *Assumed default:* a new capability `effects-journal`, because the artifact has one
   narrowly scoped authority and the repository already names capabilities this way
   (`evidence-ledger`, `ownership-map`). The sibling roadmap items would then get their own
   capabilities instead of sharing one large `durable-execution` spec.
2. **How a quarantine parks the change.** Use the existing `runner.py escalate` path with a
   named reason, or add a new `park.kind = effect_quarantined`?
   *Assumed default:* the existing escalate path. A new park kind touches
   `dispatch-result.schema.json`, `gate_router.ANSWER_PATHS`, the supervisor record schemas
   and their closure tests, which is out of proportion for an M item. `ri-06` already has
   to define "parked, not aborted, with the effect named", and is the better place for a
   dedicated park kind if one is wanted.
3. **Key scope across transitions.** The key includes `phase` and `transition_sequence`, so
   the same logical effect attempted in a later transition (for example SUBMIT_PR entered a
   second time) gets a new key and is not deduplicated by the journal.
   *Assumed default:* keep the roadmap's six-part tuple exactly. Cross-transition duplicates
   are handled by the call site (`ri-02`), which can probe before executing. The
   alternative, a per-kind "change-scoped" key that normalizes phase and sequence, is
   recorded in design.md as a rejected alternative that `ri-02` may reopen.
4. **`requested` and `cancelled` states now or in `ri-06`.** `ri-06` needs to cancel
   requested effects.
   *Assumed default:* include both states and the small `request`/`cancel` API now, because
   adding values to a closed schema enum later forces a schema version bump across every
   consumer.
5. **Seed catalog of effect kinds.** Should this change assign policies to the roadmap's
   named kinds, or ship an empty registry for `ri-02` to fill?
   *Assumed default:* ship a conservative seed catalog (see design D5). `ri-02` may change a
   policy only in the same change that supplies the probe or proof that justifies it.
   Unknown kinds fail closed.
6. **Coordinator projection.** Build a coordinator copy of the journal now?
   *Assumed default:* no. Ship only an `on_append` observer seam and prove that the journal
   works when the observer fails. A real projection needs a coordinator endpoint and can be
   its own item.

## Non-Goals

- Wrapping any existing call site (`git push`, `gh pr create`, merges, deploys). That is `ri-02`.
- The guard test that forbids unwrapped effect-producing calls. That is `ri-02`.
- Fork-policy declaration or enforcement for `effects.jsonl`. That is `ri-03` and `ri-04`;
  this change only adds the `merge=union` attribute that makes the file mergeable.
- Phase progress checkpoints and resume logic (`ri-05`), cascading abort (`ri-06`), and the
  executor adapter (`ri-08`).
- Rewriting, migrating or re-housing the supervisor's `application_journal`.
- A coordinator table, endpoint or bridge binding for effects.
- Journal compaction or rotation. A full journal fails closed with `JournalFull`.
- Any change to the canonical rehydration order's eight numbered steps.

## Impact

- **Specs**: new capability `effects-journal` (ADDED requirements only). No existing spec is
  modified.
- **New code**: `skills/shared/effects_journal.py`, `skills/autopilot/scripts/effects_park.py`.
- **New schema**: `openspec/schemas/effects-journal-entry.schema.json`.
- **New tests**: `skills/tests/shared/test_effects_journal_*.py`,
  `skills/tests/autopilot/test_effects_park.py`,
  `skills/tests/state-artifacts/test_effects_journal_row.py`.
- **Docs**: `docs/guides/state-artifacts.md`, new `docs/guides/effects-journal.md`,
  `docs/guides/documentation.md` (index link).
- **Repository config**: `.gitattributes` (one rule).
- **Downstream interfaces**: design.md section "Interfaces later roadmap items build on"
  lists, per item, the names they may depend on. `contracts/api/effects_journal.pyi` is the
  signature-level contract.

## Acceptance Outcomes

Carried from roadmap item `ri-01`; each maps to spec scenarios in
`specs/effects-journal/spec.md`.

- A fault-injection test killing the process between `started` and `completed` shows
  `replayable` re-runs once, `verify_then_skip` probes and records `completed` without a
  second side effect, and `never_replay` parks the change with a named escalation and
  performs no action.
- Idempotency keys are identical across two runs with the same inputs and contain no
  wall-clock-dependent component.
- Two distinct effects of the same kind on the same target within one phase receive distinct
  keys, while a retry of the same effect reuses its key.
- The journal works with the coordinator unreachable; any coordinator copy is an optional
  persist-first projection never written back into the journal.
- `docs/guides/state-artifacts.md` lists the effects journal with holder, writer, authority,
  consumers, and missing/stale behavior, scoped to "did this effect happen?" only.
- Journal entries are bounded in size and store results (PR URL, commit SHA), never
  transcripts.
