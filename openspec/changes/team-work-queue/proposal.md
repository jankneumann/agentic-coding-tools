# Make the work queue a shared team execution surface

> Parent roadmap: `multiplayer-collaboration` · item `ri-08`
> Change ID: `team-work-queue`
> Effort: L
> Priority: 1
> Depends on: `ri-02` (`ownership-map`, completed), `ri-21` (`dispatch-contract`, completed)
> Built on by: `ri-09` (`owner-routed-escalation`), `ri-11` (`contract-dependencies`),
> `ri-13` (`queue-dispatch-owner-acceptance`)
> Planning tier: local-parallel (no coordinator reachable at plan time; the change spans
> `agent-coordinator/` and `skills/`)
> Plan revision 2 (2026-12-10): Jan answered open question Q1. The always-on tracker
> adapter and dispatcher daemon are no longer prerequisites; they sit behind a work
> tracker port this change defines (What Changes item 6, design D14).
> Plan revision 3 (2026-12-10): two review findings on the approved plan. A publisher
> reads the publication base before deriving and must contain the published head's commit
> (design D15); the port's `ready` reads a claimable listing that uses the claim predicate
> (design D16). No decision or open-question default changed; the port has six methods.
> Plan revision 4 (2026-12-10): Jan's choice at plan review. The requirement that a
> publisher's commit contain the published head's commit is dropped, because squash and
> rebase merges are the norm in this repository and the rule's override flag would have
> been needed routinely. A publication is now refused only when it would undo state the
> published queue already records (`projection_regresses_published_queue`); a deliberate
> reopen or removal takes the operator-only, per-entry `--allow-regression` (design D15).

## Why

The coordinator work queue is the mechanism the multiplayer execution model names as the
primary execution surface (P10) and as the commons through which implementation flows
regardless of whose domain it is (P2). Today it cannot play that role:

- **Roadmap items never reach the queue.** `/supervise execute` and `/autopilot-roadmap`
  select ready items from one roadmap workspace at a time (`prepare_delegated_batch`) and
  launch children directly. The only roadmap-shaped rows in `work_queue` are the
  `projection:autopilot-phase` issue rows, which migration 037 makes deliberately
  unclaimable. There is no entry an agent could claim for "the next ready roadmap item".
- **Entries carry no owner.** `work_queue` rows have `claimed_by` (an agent) and nothing
  that says on whose behalf the work exists, which roadmap item it came from, or what it
  depends on.
- **Cross-principal order is an accident.** `claim_task` orders by
  `priority ASC, created_at ASC`. Across two principals' roadmaps, whoever published first
  goes first. Whose work goes first is an intent decision (P3) and needs an owner.
- **A lost queue cannot be rebuilt for roadmap items.** The truth/projection contract in
  `docs/guides/work-queue-truth-projection.md` covers one change's loop-state phases. It
  says nothing about a repository-wide set of roadmap items.

The pieces this needs already exist and are unused for this purpose: the read-only
cross-roadmap resolver (`skills/roadmap-runtime/scripts/resolve_readiness.py`, with a
deterministic `source_fingerprint` written for "a downstream projection"), the ownership
resolver (`ownership-runtime`, `resolve_roadmap_item`), the scope-overlap classifier
behind scope-safe batches, and the dispatch contract's attempt ledger.

## What Changes

1. **A git-derived desired set.** A new pure projector
   (`skills/roadmap-runtime/scripts/team_queue.py`) composes the cross-roadmap resolver,
   the ownership resolver, the scope classifier and the priority policy into one
   deterministic document, the *team-queue projection*: one entry per non-superseded item
   of every active roadmap, each with its owner set, source item, typed dependency edges,
   state (`ready`, `blocked`, `held`, `in_flight`, `completed`, `failed`), policy rank,
   and serial group. It reads only git-tracked state and writes nothing.
2. **An owned priority policy.** A new git-native artifact `openspec/queue-policy.yaml`
   declares its owner and the cross-principal ordering strategy. The projector uses the
   newest revision of that file on the canonical ref that was accepted by the declared
   owner; any other revision has no effect on order.
3. **Set reconciliation in the coordinator.** One new operation
   (`POST /work/team-queue/reconcile`, with MCP and CLI parity) atomically converges the
   coordinator's `task_type = 'roadmap_item'` rows to a published projection under a
   compare-and-swap on the projection head. Deleting every row and reconciling again
   reproduces the same entries. A read beside it (`GET /work/team-queue/head`, revision
   4) returns the head with the state of every entry, which is what a publisher checks
   its next projection against (design D15).
4. **Policy-ranked, owner-independent claiming.** `claim_task` orders roadmap-item
   entries by the published rank, never by owner or creation time, and withholds entries
   that are not `ready` or whose serial group already has a live claim. Ordinary rows keep
   today's `priority, created_at` order exactly.
5. **Queue-drawn execution.** In team mode `/supervise execute` and `/autopilot-roadmap`
   publish the projection after persisting canonical state and draw work by claiming
   entries, then run the claimed item through the unchanged dispatch contract
   (`prepare`, `child-start`, `apply`). The delegated attempt records the claim it
   was started from. Queue rows are never read back as execution state.
6. **A work tracker port between the queue and whatever stores and hands out work.**
   A six-method interface, `WorkTracker` (`head`, `publish`, `ready`, `claim`,
   `claims_of`, `release`), in `skills/roadmap-runtime/scripts/work_tracker.py`. The
   projector's document goes in through `publish`, against the base the caller read with
   `head` before deriving it, and only when the projection does not undo a state that head
   records (a completed or failed entry reopened, a completion turned into a failure, an
   entry dropped by a checkout that does not account for it), so a stale checkout cannot
   reactivate finished work whatever way branches are merged (design D15); `/supervise execute` and `/autopilot-roadmap`
   draw work through `claim`. They hold a `WorkTracker` and name no coordinator route.
   This change ships one adapter, `CoordinatorQueueTracker`, over the coordinator
   operations of items 3 and 4, plus the port's conformance cases with an in-memory
   reference implementation. The always-on roadmap's tracker adapter (`ri-07`) later
   implements the same interface, and its dispatcher daemon (`ri-08`) reads `ready` and
   wakes the sessions that claim. Swapping the tracker is one adapter module and one
   row of a tracker table.
7. **A two-principal simulation scenario** in the `multiplayer-simulation` harness that
   pins items 1 to 5 offline.

Solo mode is unchanged: with one human principal nothing publishes, nothing claims from
the team queue, and no ordinary row changes order.

### Interfaces later roadmap items build on

These are the stable seams of this change. Each is contracted under `contracts/`.

| Seam | Contract | Used by |
|---|---|---|
| Entry `state` (closed enum) and `hold_reason` (open reason-code set) | `contracts/schemas/team-queue-projection.schema.json` | `ri-09` adds the `escalation_parked` hold reason: a parked attempt becomes `held`, reconciliation releases the claim, and the owner's answer makes the entry `ready` on the next cycle |
| `queue_claim` on the delegated attempt, plus claimant-driven claim recovery | `contracts/schemas/delegated-dispatch-attempt.queue-claim.schema.json` | `ri-09` (park, then claim the next entry), `ri-13` (mirror a claim as a draft PR) |
| Entry `depends_on[].on` (only `implementation` in this change) and the single readiness predicate `team_queue.entry_state()` | projection schema | `ri-11` adds `on: contract` and `contract_complete` readiness without touching the coordinator |
| Entry `eligibility` (only `{implementer: queue}` in this change), mapped to `agent_requirements` | projection schema; `POST /work/team-queue/reconcile` | `ri-13` adds a restriction to a named principal's agents |
| Entry `owners`, `decision_rights`, `acceptance_rights`, `source` | projection schema; `GET /work/team-queue` | `ri-09` (escalation routing by entry), `ri-13` (owner acceptance) |
| `openspec/queue-policy.yaml` and its owner-verification rule | `contracts/schemas/queue-policy.schema.json` | any later policy that needs "accepted only from its owner" |
| The work tracker port `WorkTracker`, its rules R1 to R9 and its conformance cases | `contracts/interfaces/work_tracker.pyi` | always-on `ri-07` (implements it as a second tracker), always-on `ri-08` (reads `ready`, wakes claimers); `ri-09` and `ri-13` reach claims through it |

## Non-Goals

- **Parking and escalation.** An agent that needs a decision still parks through the
  existing dispatch contract. Releasing the claim on park and routing the escalation to
  the owner is `ri-09`.
- **Owner acceptance, implementer restriction, draft-PR claim mirrors.** `ri-13`.
- **Contract-bound dependencies and `contract_complete`.** `ri-11`.
- **A dispatcher daemon or the always-on tracker adapter.** The always-on roadmap's
  `ri-07` and `ri-08` remain separate items and are not built here. This change defines
  the interface they plug into and ships the adapter for today's coordinator queue; its
  claimers are `/supervise execute` and `/autopilot-roadmap` (Q1, design D14).
- **A plugin framework.** One protocol, one closed tracker table with one row, no
  discovery, no configuration surface. Trackers that hand out work other than roadmap
  items are out of scope and would be a new port version.
- **A git-only queue.** Teammates without coordinator access keep planning-time
  capabilities; claiming needs the coordinator (see Approaches Considered).
- **Changing `openspec/owners.yaml` or its schema.** Item owners resolve through the
  existing `roadmap_items` assignments and `default_owner`.
- **Moving the autopilot-phase projection.** `projection:autopilot-phase` rows, their
  keys, labels and unclaimability are untouched.
- **Policy features beyond ordering.** No quotas, deadlines, preemption, or per-principal
  concurrency caps.

## Acceptance Outcomes

From the roadmap item, each with the check that verifies it:

1. Roadmap items from two principals' roadmaps appear in one queue, each entry attributed
   to its owner and source item. *Verified by the projector unit tests over a
   two-principal fixture, the coordinator integration test of `GET /work/team-queue`, and
   the `shared-queue-two-principals` simulation scenario.*
2. An agent claims the highest-priority ready entry under the declared priority policy,
   independent of entry owner. *Verified by the claim-ordering integration tests under
   each strategy, including a claimant whose principal owns none of the entries.*
3. Deleting all queue rows and re-running reconciliation reproduces the same entries from
   git state. *Verified by the rebuild-equivalence integration test, which compares the
   normalized listing before deletion and after rebuild.*
4. A change to the cross-principal priority policy is accepted only from the policy's
   owner. *Verified by projector tests over a fixture git history with an owner revision
   and a non-owner revision.*
5. With a single principal and no `owners.yaml`, queue ordering and claim behavior match
   the pre-change behavior in the existing work-queue tests. *Verified by running
   `agent-coordinator/tests/test_work_queue.py` and `test_work_queue_invariants.py`
   unmodified, plus a solo-mode test that asserts no team-queue call is made.*

Added by Jan's answer to Q1 (not a roadmap outcome):

6. The tracker can be replaced without changing queue code. *Verified by running the
   real claim cycle with a second `WorkTracker` implementation injected and comparing
   the prepared attempts, by a check that the execution module names no team-queue
   helper or route, and by the port's conformance cases passing for both
   implementations.*

## Non-Functional Requirements

| Attribute | Metric | Target | Verifying phase |
|---|---|---|---|
| Determinism | Projector stdout for unchanged git state | byte-identical across two runs; no timestamps, mtimes or coordinator input | implement (unit test) |
| Rebuild equivalence | Normalized entry listing before row deletion vs after rebuild | equal on every contracted field | implement (integration test) |
| Claim exclusivity | Duplicate claims of one entry with 20 concurrent claimers over 50 entries | 0 | implement (integration test) |
| Claim latency | Added p95 latency of `claim_task` with 500 roadmap-item entries, against the pre-change function on the same data | under 10 ms | validate (benchmark test, advisory) |
| Compatibility | Existing work-queue, projection and visibility test modules | pass unmodified | implement (CI) |
| Resilience | Skill behavior with the coordinator unreachable in team mode | reports `Degraded: team-queue`, makes no claim, does not fall back to direct dispatch | implement (unit test) |
| Operability | Reconcile response | lists inserted, updated, released, cancelled and suspect-claim entry keys, sorted | implement (contract test) |
| Replaceability | Files changed to add a second tracker | the adapter module, its tests, one tracker-table row | implement (substitution test, conformance cases) |

## Approaches Considered

### Approach 1: Git-derived desired set, set-reconciled into the coordinator (Recommended)

The skills side computes the whole queue as a pure function of git state (roadmaps,
checkpoints, ownership map, policy), including each entry's rank. The coordinator stores
that set in `work_queue` plus a side table and converges to it in one transaction. Claim
order is the published rank.

- **Pros**
  - The policy and every input to ordering stay in git, so "rebuild from git reproduces
    the same entries" holds by construction and is testable offline.
  - One atomic reconcile replaces N keyed submits; a half-published queue cannot exist.
  - The coordinator needs no knowledge of roadmaps, ownership or policy semantics, so
    `ri-09`, `ri-11` and `ri-13` extend the projector and the entry schema, not SQL.
  - Reuses the cross-roadmap resolver, its fingerprint, the ownership resolver and the
    scope classifier unchanged.
  - Ordinary rows and the autopilot-phase projection are untouched; solo compatibility is
    a property of the SQL (a join against a table that is empty in solo mode).
- **Cons**
  - Order changes only when someone publishes; a policy edit takes effect at the next
    reconcile, not instantly.
  - Publishers on different checkouts can disagree, which needs a canonical-ref rule, a
    compare-and-swap on the head, and (since revision 4) a check that a publication does
    not undo state the published queue records. That check is deliberately narrower than
    revision 3's commit-ancestry rule: two publishers ahead of the canonical ref on
    different branches can publish alternately in non-terminal state (design D15 lists
    what it does not catch).
  - A new table, new operations on four transports (reconcile, release, list, head
    snapshot), and a `claim_task` revision.
  - Since revision 2, one more layer: skills reach the coordinator's queue through the
    work tracker port instead of calling bridge helpers directly.
- **Effort**: L

### Approach 2: Coordinator-native policy and per-item keyed projection

Generalize `ProjectionKey` to a second kind `(roadmap_id, item_id, generation)` and reuse
`/work/submit` and `/work/reconcile` per item. Store the priority policy in a coordinator
table behind an API that authorizes the policy owner, and compute order in SQL at claim
time.

- **Pros**
  - A policy change applies to the very next claim.
  - "Accepted only from the owner" is a plain authenticated API check.
  - Reuses the existing projection RPCs and their authorization boundary.
- **Cons**
  - The policy's source of truth becomes the coordinator database, which the roadmap
    constraints forbid; a rebuilt queue would not reproduce order from git.
  - Per-item calls are not atomic across the queue; removing items needs a second
    protocol.
  - The existing projection key, labels, ownership registry and mode-mismatch rules are
    specific to one change's phases; widening them risks the invariants migrations 035-039
    were written to protect.
  - Ownership and readiness logic would be duplicated in SQL.
- **Effort**: L

### Approach 3: Git-only queue with claims as refs or draft PRs

No coordinator involvement: the ready list is the resolver output, and a claim is a ref
push or a draft PR naming the item.

- **Pros**
  - Works for every teammate with only the git remote.
  - Claims are visible to non-adopters, which `ri-13` wants anyway.
- **Cons**
  - No atomic claim: two agents race on ref creation and both may start work before one
    loses; serial-group exclusion is not expressible.
  - Does not extend `work_queue.py`, which the roadmap item names, and leaves the
    coordinator queue unused.
  - Network-bound and slow for a claim loop; needs remote write access from every worker.
- **Effort**: XL

### Selected Approach

**Approach 1: Git-derived desired set, set-reconciled into the coordinator.**

*Approved by Jan on 2026-12-10 at Gate 2; open-question defaults he did not change are kept as written.* At Gate 1 Jan
answered open question Q1 and did not select or reject an approach; the rest of this
plan is written against Approach 1.

*Modification from Jan's Q1 answer:* the always-on tracker and dispatcher are put behind
an interface. Approach 1 is otherwise unchanged; the coordinator queue of this approach
becomes the first implementation of that interface instead of a hard-wired target. It is the
only approach that satisfies the roadmap constraint that canonical state lives in git and
the queue is a rebuildable projection, and it keeps the three dependent items (`ri-09`,
`ri-11`, `ri-13`) out of coordinator SQL. Approach 2 was rejected because it moves the
policy's truth into the database. Approach 3 was rejected because it cannot give atomic
claims; its visible-claim benefit is delivered by `ri-13` as a mirror.

## Open Questions for Jan

Q1 is answered by Jan. Q2 to Q6 were not asked interactively and are still assumed
defaults: each is listed with the default this plan assumes and why; changing an answer
changes the artifacts named.

- **Q1. The roadmap item lists `external_depends_on` on the always-on roadmap's `ri-07`
  (tracker adapter) and `ri-08` (dispatcher daemon), both still `candidate`. Should this
  change wait for them?**
  *Answered by Jan (Gate 1):* "Abstract out dependency, so we can start the work, but
  can quickly adapt if we make changes to the always on tracker".
  *Applied as:* this change does not wait. It defines a narrow interface, the work
  tracker port (`WorkTracker`: `publish`, `ready`, `claim`, `claims_of`, `release`),
  that the queue depends on, and ships the adapter for today's coordinator work queue.
  `/supervise execute` and `/autopilot-roadmap` are the claimers and reach the tracker
  only through the port. The always-on tracker adapter (`ri-07`) later implements the
  port; the dispatcher daemon (`ri-08`) reads `ready` and wakes the sessions that claim.
  If the always-on tracker changes shape, the change is contained in one adapter module
  and one tracker-table row for every case design D14 lists but three, which are named
  there. The `external_depends_on` block is removed from `ri-08` in
  `openspec/roadmaps/multiplayer-collaboration/roadmap.yaml`, so the readiness resolver
  and `/autopilot-roadmap` no longer withhold this change.
  *Affects:* What Changes item 6, design D11 and D14, the `Work Tracker Port` and
  `Coordinator Work Tracker Adapter` requirements, `contracts/interfaces/`, tasks 1.8 to
  1.10, 4.4, 4.5, 4.7, 6.4, 7.3 and Phase 8, work package `wp-tracker-port`.
- **Q2. Which ref is canonical for the shared queue?**
  *Assumed default:* the remote's default branch (`origin/HEAD`, overridable by
  `canonical_ref` in `openspec/queue-policy.yaml`). A publisher whose `HEAD` does not
  contain that ref's tip refuses to publish. *Why:* two principals publishing from
  different branches would otherwise flap the queue. *Affects:* design D4, D5. Revision
  3 kept this default and added a commit-ancestry rule for two publishers that both
  contain the tip but have diverged from each other. Revision 4 (Jan's choice) replaced
  that rule: such a publisher is refused only when its projection would undo state the
  published queue already records (design D15).
- **Q3. What counts as "accepted from the policy's owner" in git?**
  *Assumed default:* a revision of `openspec/queue-policy.yaml` on the canonical ref
  counts when its commit's author or committer identity maps to the declared owner in the
  principal registry, or it carries an `Accepted-By: <owner-id>` trailer; `CODEOWNERS`
  review remains the hard control. The newest accepted revision is in force; with none,
  the built-in order applies. *Why:* it is checkable offline and fails closed. It does
  not defend against a forged author; requiring signed commits is an opt-in
  (`require_signed`). *Affects:* design D6.
- **Q4. Which ordering strategies ship?**
  *Assumed default:* three: `item_priority` (today's cross-roadmap order, the built-in),
  `principal_order` (an explicit list of principals, then item priority), and
  `weighted_round_robin` (interleave principals by integer weight). *Why:* they cover
  "one backlog", "A before B", and "share fairly" without inventing a rule language.
  *Affects:* the policy schema and design D7.
- **Q5. Should solo mode be able to use the team queue at all?**
  *Assumed default:* only when asked for explicitly with `--from-queue` on
  `/supervise execute`; never automatically. *Why:* solo mode must add no prompts or
  behavior, but the maintainer of a one-person repository needs a way to exercise the
  path. *Affects:* design D11 and the supervise spec delta.
- **Q6. Who may publish and who may claim?**
  *Assumed default:* publishing needs the existing `publish_work_projection` operation
  (trust level 3) on the resource `team-queue`; claiming needs the existing `get_work`
  operation, so any registered agent that can claim work today can claim an entry.
  *Why:* it reuses the authorization boundary already drawn for projections and keeps
  implementation a commons. *Affects:* design D9.

## Impact

- **Specs (deltas in this change):** `roadmap-orchestration` (projection, policy, claim
  binding, work tracker port, publication regression check), `agent-coordinator`
  (reconcile, claim order, listing, head snapshot),
  `coordination-bridge` (coordinator work tracker adapter), `supervise` (queue-drawn
  execution), `multiplayer-simulation` (shared-queue scenario). The
  scaffolded `multiplayer-collaboration` delta is removed: these are behaviors of the
  capabilities that implement them, and the guide is descriptive.
- **Code:** `skills/roadmap-runtime/scripts/` (new `team_queue.py`, `queue_policy.py`,
  `work_tracker.py`, `work_tracker_conformance.py`),
  `skills/coordination-bridge/scripts/team_queue_tracker.py` (new),
  `skills/autopilot-roadmap/scripts/orchestrator.py` (`only_item_ids`, `queue_claim`),
  `skills/coordination-bridge/`, `skills/supervise/`, `skills/autopilot-roadmap/SKILL.md`,
  `agent-coordinator/src/work_queue.py`, `coordination_api.py`, `coordination_mcp.py`,
  `http_proxy.py`, `coordination_cli.py`, one new migration, the simulation harness.
- **Contracts promoted:** `openspec/schemas/queue-policy.schema.json`,
  `openspec/contracts/roadmap-orchestration/schemas/team-queue-projection.schema.json`,
  an additive `queue_claim` property on `delegated-dispatch-attempt.schema.json`,
  `openspec/contracts/agent-coordinator/openapi/work-queue.yaml`, and
  `openspec/contracts/roadmap-orchestration/interfaces/work_tracker.pyi` (a new
  `interfaces/` sub-path, registered in `openspec/contracts/README.md`).
- **Roadmap:** `openspec/roadmaps/multiplayer-collaboration/roadmap.yaml`, item `ri-08`
  only: the `external_depends_on` block is removed and one sentence is added to the
  rationale. No other roadmap is touched; the always-on roadmap is unchanged.
- **Docs:** `docs/guides/work-queue-truth-projection.md` (second projection, the work
  tracker port),
  `docs/guides/state-artifacts.md` (register `openspec/queue-policy.yaml`),
  `docs/guides/multiplayer-collaboration.md` (the `supervise` and `autopilot-roadmap`
  team-mode cells).
- **Concurrent work:** `causal-trace-ids` (`ri-03`) is being planned in parallel and may
  also add a coordinator migration; the migration number is taken at implementation time
  under the `db:migration-slot` lock. `unify-roadmap-dispatch-tie-break` changes the
  resolver's tie-break; the projector consumes the resolver's order and inherits whichever
  rule is merged.

## Constraints

- Canonical state stays in git; the queue is a one-way projection and is never read back
  into `roadmap.yaml`, `checkpoint.json` or `loop-state.json`.
- Solo mode adds no prompt, gate, publish or claim. Skills branch on `ctx.mode`, never on
  the presence of `owners.yaml`.
- Authority decisions fail closed (an unverifiable policy revision is ignored; an
  ownership configuration error stops publishing). Advisory signals fail open.
- Installed skill payloads import nothing from `agent-coordinator/`.
- Tests resolve change paths with `change_dir()`.
