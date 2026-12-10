# Design: Make the work queue a shared team execution surface

> Change ID: `team-work-queue` · Roadmap item `multiplayer-collaboration/ri-08`
> Selected approach: git-derived desired set, set-reconciled into the coordinator
> (provisional, see `proposal.md`).

## Context

Three facts about the repository shape this design.

1. **There is already a repository-wide, deterministic ready list.**
   `skills/roadmap-runtime/scripts/resolve_readiness.py` scans every active roadmap,
   treats a valid `checkpoint.json` as authoritative for terminal sets, resolves
   `external_depends_on`, and emits a ranked `ready` list with a `source_fingerprint`.
   Its spec (`roadmap-orchestration` / "Deterministic Readiness Projection") says a
   downstream projection detects staleness by that fingerprint. Nothing consumes it for
   dispatch yet.
2. **Roadmap items are dispatched without the queue.** `prepare_delegated_batch`
   (`skills/autopilot-roadmap/scripts/orchestrator.py`) picks a scope-safe batch from one
   workspace, writes `dispatch_attempts` to that roadmap's `checkpoint.json`, and
   `/supervise execute` launches children. The attempt ledger is canonical.
3. **The existing queue projection is specialized.** `ProjectionKey`,
   `work_queue_projection_heads`, the ownership registry and the reserved
   `projection:autopilot-phase` label (migrations 035-039) describe one change's phase
   generations as unclaimable `task_type = 'issue'` rows. The invariants there are hard-won
   and are not widened by this change.

The direction of truth is the one in `docs/guides/work-queue-truth-projection.md`, lifted
from one change to the repository:

```
roadmap.yaml + checkpoint.json + owners.yaml + queue-policy.yaml   (git, at one commit)
        │  team_queue.py project   (pure, deterministic)
        ▼
team-queue projection document
        │  POST /work/team-queue/reconcile   (atomic, compare-and-swap)
        ▼
work_queue rows (task_type = roadmap_item) + team_queue_entries
        │  POST /work/claim   (locators only)
        ▼
claimant re-derives the entry from git, then prepare → child-start → apply
        │
        └── NEVER back into roadmap.yaml / checkpoint.json / loop-state.json
```

## Decisions

### D1. Capability placement

The scaffold asked which capability owns these requirements. They are split by the
component that enforces them:

| Capability | Requirements added |
|---|---|
| `roadmap-orchestration` | Team Queue Projection, Team Queue Entry State, Owned Queue Priority Policy, Policy Rank Computation, Queue Claim Binding |
| `agent-coordinator` | Team Queue Reconciliation, Team Queue Claim Ordering, Team Queue Claim Lifecycle, Team Queue Listing, Team Queue Transport Parity |
| `supervise` | Queue-Drawn Roadmap Execution |
| `multiplayer-simulation` | Shared Queue Scenario |

All deltas are `ADDED`. The `agent-coordinator` "Work Queue" requirement is not modified:
its text stays true (ordinary rows are unchanged), and a `MODIFIED` delta would have to
restate and risk the projection-key wording in it. The scaffolded
`multiplayer-collaboration` delta is deleted; that capability specifies the guide, and the
guide rows for `supervise` and `autopilot-roadmap` are updated as documentation.

### D2. The projection document

`team_queue.py project` emits one JSON document, contracted by
`contracts/schemas/team-queue-projection.schema.json`:

- `schema_version`, `queue_id` (constant `team-queue`; a field so a later change can
  shard without a schema break).
- `source`: `commit` (the commit the inputs were read at), `canonical_ref`,
  `readiness_fingerprint` (the resolver's `source_fingerprint`), `ownership_mode`
  (`solo` or `team`).
- `policy`: `status` (`accepted`, `builtin`), `owner`, `strategy`, `revision` (the commit
  of the accepted policy revision, absent for `builtin`), `digest`.
- `entries`: sorted by `entry_key`.
- `diagnostics`: bounded, sorted reason codes carried from the resolver, the ownership
  check and policy verification.
- `projection_digest`: SHA-256 over the canonical JSON of everything above.

Each entry:

| Field | Meaning |
|---|---|
| `entry_key` | `<roadmap_id>:<item_id>`, the same form as an external item ref |
| `roadmap_id`, `item_id`, `change_id`, `title`, `item_priority`, `effort` | source item |
| `owners`, `decision_rights`, `acceptance_rights` | principal ids from `resolve_roadmap_item`, in resolver order |
| `owner_source` | `explicit`, `default_owner` or `solo` |
| `depends_on` | list of `{ref, on}` with `ref` an entry key and `on` always `implementation` in this change |
| `state` | `ready`, `blocked`, `held`, `in_flight`, `completed`, `failed` |
| `hold_reason` | present only when `state` is `held`; a lower-snake reason code |
| `rank` | dense integer from 0 over non-terminal entries, absent on terminal entries |
| `serial_group` | opaque id shared by entries that must not run concurrently, or `null` |
| `eligibility` | `{implementer: "queue"}` in this change |
| `queue_claim_task_id` | the claim recorded on the unresolved attempt, when `state` is `in_flight` and the attempt came from the queue |

The document contains no timestamp, hostname, absolute path or coordinator-derived value.
The output is rendered with sorted keys and compact separators, as the resolver does, so
unchanged inputs give byte-identical output.

**Which items are entries.** Every item of an active roadmap whose effective status is
`approved` or `in_progress`, or that appears in the effective checkpoint's completed or
failed set, and that has no `superseded_by`. `candidate`, `planning`, `blocked` (by the
operator) and `superseded` items are not entries: they are not approved for execution.
Terminal entries are included so a rebuilt queue reproduces completed rows, not only
open ones; they leave the queue when their roadmap is archived.

### D3. One state predicate

`team_queue.entry_state(item, workspace, external_completed, approvals)` is the only
place a state is decided. Evaluation order, first match wins:

1. `completed` if the effective checkpoint lists the item completed.
2. `failed` if it lists the item failed.
3. `in_flight` if `checkpoint.dispatch_attempts` has an attempt for the item in an
   unresolved status (the orchestrator's `_UNRESOLVED_ATTEMPT_STATUSES`). A parked attempt
   is unresolved, so it is `in_flight` here; `ri-09` inserts a rule before this one that
   maps a parked attempt to `held` with `hold_reason: escalation_parked`.
4. `held` with `hold_reason: roadmap_unapproved` if the roadmap has no `roadmap_approval`
   gate decision with outcome `proceed` whose stamped `roadmap_fingerprint` matches the
   current DAG shape (the same test `ExecutionAdapter.prepare` applies).
5. `blocked` if any `depends_on` or `external_depends_on` prerequisite is not completed.
   The projector calls the shared `_get_ready_items`; it does not re-implement admission.
6. `ready` otherwise.

`ri-11` changes rule 5 only (a prerequisite with `on: contract` is satisfied at
`contract_complete`). Because the coordinator stores `state` and never computes it, no SQL
changes for `ri-09` or `ri-11`.

**Hard-invalid input stops publication.** If the resolver reports a hard error
(`roadmap_invalid`, `duplicate_roadmap_id`, an invalid checkpoint) or the ownership
resolver raises `OwnershipConfigError`, `project` exits non-zero and emits no document.
Publishing a set with a withheld workspace would cancel that workspace's rows, including
claimed ones. A `stale` resolver result without a hard error still projects, with the
diagnostics carried.

### D4. One commit, one canonical ref

A projection is a function of a single commit. `project` reads its inputs from the
working tree and requires that every projection input (`openspec/roadmaps/*/roadmap.yaml`,
`openspec/roadmaps/*/checkpoint.json`, `openspec/owners.yaml`, the principal registry) is
unmodified relative to `HEAD`; otherwise it fails with `dirty_projection_inputs`. The
policy is read from the canonical ref by `git show`, never from the working tree (D6).

The canonical ref is `canonical_ref` from the in-force policy, else the remote default
branch (`origin/HEAD`), else the local default branch when there is no remote. In team
mode `project --for-publish` additionally requires `git merge-base --is-ancestor
<canonical tip> HEAD`, failing with `publisher_behind_canonical_ref`. A publisher may be
ahead of the canonical ref (it has committed checkpoint transitions it has not pushed);
it may not be behind or diverged.

Consequence for the outbox rule: in queue mode "persist first, enqueue second" becomes
"persist, commit, then publish". The supervisor already commits checkpoint state so that
another host can reconcile it (dispatch-contract D7); this change makes the commit a
precondition of publishing.

`--allow-dirty` exists for local inspection and for the simulation harness; a document
produced with it carries `source.commit: null` and the coordinator refuses to reconcile it.

### D5. Head compare-and-swap

`team_queue_head` holds one row per `queue_id`: `projection_digest`, `source_commit`,
`readiness_fingerprint`, `policy_digest`, `updated_by`. `team_queue_head_history` keeps
the last 50 `(source_commit, projection_digest)` pairs.

`reconcile` takes `expected_head_digest`:

| Case | Result |
|---|---|
| No head (first publish or rebuilt database) and `expected_head_digest` is null | accepted |
| `expected_head_digest` equals the head | accepted |
| The document's `projection_digest` equals the head (replay) | accepted, converges rows again |
| The document's `source_commit` is in history and is not the head's | `stale_source_commit` |
| Anything else | `stale_projection_base`, with the current head in the Problem body |

A replay always converges rows, so deleting rows and replaying the same document rebuilds
them. On `stale_projection_base` the publisher fetches, re-derives and retries once.

The coordinator cannot check git ancestry. The client-side rule in D4 and the history
check together stop the realistic failure (an out-of-date checkout republishing an old
state). A publisher that deliberately bypasses D4 can still regress the head; publishing
is restricted to trust level 3 (D9) and every reconcile is audited.

### D6. Policy ownership

`openspec/queue-policy.yaml` (schema: `contracts/schemas/queue-policy.schema.json`):

```yaml
schema_version: 1
owner: jan                      # a human principal id from the registry
canonical_ref: origin/main      # optional
require_signed: false           # optional, default false
ordering:
  strategy: weighted_round_robin   # item_priority | principal_order | weighted_round_robin
  principals:                      # required for the two non-default strategies
    - id: jan
      weight: 2                    # weight only for weighted_round_robin
    - id: alex
      weight: 1
  unlisted: last                   # last | first, default last
```

**The in-force policy** is found by `queue_policy.resolve(repo_root, canonical_ref)`:

1. List commits on the canonical ref that touch the file, newest first.
2. For each, read the file at that commit. Skip it when it does not validate, when
   `owner` is not a registered human, or when the commit is not *accepted by that owner*.
3. The first revision that passes is in force. If none passes, or the file does not exist
   on the canonical ref, the policy is `builtin` (`item_priority`).

A commit is accepted by the owner when any of these holds: the author or committer email
equals the owner's registry `email`; the author or committer email is the GitHub noreply
form of the owner's registry `github` handle; the commit message carries the trailer
`Accepted-By: <owner-id>`. With `require_signed: true` in the *previous* in-force
revision, `git verify-commit` must also succeed.

Ownership of the file must not be changeable by a non-owner, so the acceptance test for
a revision uses the owner declared by the **previous in-force revision**; only the first
revision is judged by its own `owner`. A non-owner cannot take the policy over by editing
`owner` and committing.

Skipped revisions are reported as `queue_policy_revision_rejected` diagnostics with the
commit and a reason code. They never change order: the owner's last accepted revision
stays in force. This is the fail-closed reading of "accepted only from the policy's
owner".

`check_queue_policy.py` (a CLI over the same functions) additionally reports, in team
mode, when the ownership resolver's `decision_rights` for the path
`openspec/queue-policy.yaml` is not exactly the policy owner
(`queue_policy_owner_mismatch`), so `CODEOWNERS` routes review of the file to the person
whose acceptance counts.

**Limits, stated plainly.** Author email and trailers are forgeable. This rule protects
against accident and against process drift (an agent or teammate merging a reorder the
owner never saw). The hard control against a hostile contributor is branch protection
with `CODEOWNERS` review, which `ownership-map` already projects, or `require_signed`.

### D7. Rank

Rank is a total order over non-terminal entries, computed by `queue_policy.rank(entries,
policy)`. The **built-in order** is the resolver's: `(item_priority, roadmap_id, list
position)`, extended to non-ready entries with the same key. An entry's **principal** is
the first id in `owners`.

- `item_priority`: the built-in order.
- `principal_order`: entries grouped by principal in the listed order; within a
  principal, the built-in order. Unlisted principals go last (or first) in id order.
- `weighted_round_robin`: per-principal lists in built-in order, interleaved by smooth
  weighted round robin (each step adds every remaining principal's weight to its counter,
  emits from the highest counter with ties broken by principal id, and subtracts the sum
  of remaining weights). Unlisted principals take weight 1.

Rank is computed over all non-terminal entries, not only ready ones, so an entry's rank
does not change merely because another entry became ready. Rank is not influenced by who
is claiming.

`weighted_round_robin` is fair over the *list*, not over time: it does not remember past
claims. That keeps rank a pure function of git state. Time-based fairness would need the
queue to feed back into the projection, which the constraints forbid.

### D8. Coordinator storage and convergence

One migration (number taken at implementation time under `db:migration-slot`) adds:

```sql
CREATE TABLE team_queue_entries (
    entry_key    TEXT PRIMARY KEY,
    queue_id     TEXT NOT NULL DEFAULT 'team-queue',
    task_id      UUID NOT NULL UNIQUE REFERENCES work_queue(id) ON DELETE CASCADE,
    roadmap_id   TEXT NOT NULL,
    item_id      TEXT NOT NULL,
    change_id    TEXT,
    state        TEXT NOT NULL CHECK (state IN
                 ('ready','blocked','held','in_flight','completed','failed')),
    hold_reason  TEXT,
    rank         INTEGER,
    serial_group TEXT,
    attribution  JSONB NOT NULL,   -- owners, decision_rights, acceptance_rights, owner_source
    detail       JSONB NOT NULL,   -- title, item_priority, effort, depends_on, eligibility
    entry_digest TEXT NOT NULL
);
CREATE TABLE team_queue_head (...);          -- D5
CREATE TABLE team_queue_head_history (...);  -- D5
```

The `work_queue` row for an entry has `task_type = 'roadmap_item'`, a constant
`priority = 5`, `input_data = {entry_key, roadmap_id, item_id, change_id}` (locators
only), `labels = ['projection:roadmap-item', 'roadmap:<roadmap_id>']`, and
`agent_requirements` mapped from `eligibility` (null in this change).

`priority` is constant on purpose. If the item's priority were copied into
`work_queue.priority`, `claim_task`'s leading `ORDER BY priority` would let item priority
override the policy across principals. Item priority is kept in `detail` for display and
is already an input to rank.

`reconcile_team_queue(p_document, p_expected_head_digest, p_claim_grace_seconds)` runs in
one transaction under `pg_advisory_xact_lock(hashtextextended('team-queue', 0))`:

| Desired entry | Existing row | Action |
|---|---|---|
| any | none | insert row and entry; status from the mapping below |
| `ready` | `pending` | update entry fields |
| `ready` | `claimed` / `running` | keep the claim; update entry fields except `state`, which stays `ready`; if `claimed_at` is older than the grace, list under `suspect_claims` |
| `blocked` / `held` | `pending` | update; unclaimable through `state` |
| `blocked` / `held` | `claimed` / `running` | **release**: status `pending`, clear `claimed_by` and `claimed_at`; list under `released` |
| `in_flight` | `claimed` / `running` | keep |
| `in_flight` | `pending` | update; unclaimable through `state` (dispatched outside the queue, or its claim row was rebuilt) |
| `completed` / `failed` | any non-terminal | set status `completed` / `failed`, clear the claim |
| `completed` / `failed` | same terminal | no-op |
| absent from the document | any non-terminal | set status `cancelled`, delete the entry row; list under `cancelled` |
| `ready` / `blocked` / `held` | `completed` / `failed` / `cancelled` | reactivate to `pending` (canonical state says the item is open again, for example after `refine-roadmap` reopened it) |

Row status mapping on insert: `ready`, `blocked`, `held`, `in_flight` → `pending`;
`completed` → `completed`; `failed` → `failed`.

**Reconcile never takes a live claim away because of time.** A claimed row whose desired
state is still `ready` may be a claimant that crashed before persisting its attempt, or a
claimant whose commit this publisher cannot see yet. The two are indistinguishable from
the coordinator, so the row is only *reported*. Recovery is claimant-driven (D10) or an
explicit `POST /work/team-queue/release` by the claimant itself or a publisher. A claim is released
automatically only on canonical evidence: the desired state became `blocked` or `held`.
That last rule is the seam `ri-09` uses for parking.

**Reserved surface.** A trigger rejects an insert or update that sets
`task_type = 'roadmap_item'` or the label `projection:roadmap-item` outside
`reconcile_team_queue`, mirroring migration 039's protection of
`projection:autopilot-phase`. `submit_task` returns `reserved_task_type` for
`roadmap_item`. `complete_task` returns `projection_owned` for a `roadmap_item` row:
completion comes only from canonical state through reconcile, so a claimant can never
mark an item done in the queue that git does not say is done.

### D9. Authorization

| Operation | Policy operation | Resource |
|---|---|---|
| `POST /work/team-queue/reconcile` | `publish_work_projection` (existing, trust 3) | `team-queue` |
| `POST /work/team-queue/release` | `publish_work_projection`, or none when the caller is the claimant releasing its own claim | `team-queue` |
| `GET /work/team-queue` | `get_work` read path (existing) | none |
| `POST /work/claim` with `roadmap_item` | `get_work` (existing) | none |

No new policy operation, Cedar action or profile field. Native and Cedar modes are covered
by adding the resource string to the existing parity tests. Failures follow the existing
split: HTTP returns RFC 7807 Problems; MCP and CLI return `{success: false, reason}`.

### D10. Claiming

`claim_task` keeps its signature. Its `SELECT` gains a `LEFT JOIN team_queue_entries e ON
e.task_id = work_queue.id` and:

```sql
  AND (e.task_id IS NULL OR e.state = 'ready')
  AND (e.serial_group IS NULL OR NOT EXISTS (
        SELECT 1 FROM team_queue_entries e2
        JOIN work_queue w2 ON w2.id = e2.task_id
        WHERE e2.serial_group = e.serial_group
          AND e2.task_id <> e.task_id
          AND (w2.status IN ('claimed','running') OR e2.state = 'in_flight')))
ORDER BY work_queue.priority ASC, e.rank ASC NULLS FIRST, work_queue.created_at ASC
```

For a row with no entry (every row in solo mode, every ordinary row in team mode) the
added predicates are true and `e.rank` is null, so the order reduces to
`priority ASC, created_at ASC`: byte-for-byte today's order among ordinary rows. Within
priority 5, ordinary rows precede entries; entries follow each other in rank order.

**Serial groups under concurrency.** `FOR UPDATE SKIP LOCKED` does not stop two
transactions from claiming two different entries of one serial group at once. When the
candidate row has an entry, `claim_task` takes `pg_advisory_xact_lock` on the hash of
`'team-queue-claim'` and re-evaluates the candidate before updating. The lock is not
taken for a candidate without an entry, so ordinary claims pay nothing.

**Own-claim recovery.** `GET /work/team-queue?claimed_by=<agent>` lists an agent's live
entry claims. A claimer starts every claim loop by resuming those (D11 step 3) before it
claims anything new, so a crash between claim and persist heals on restart without the
coordinator guessing.

**Serial group derivation.** The projector runs the existing scope classifier
(`dispatch_scheduler` / `scope_overlap`) over all non-terminal entries with a `change_id`
and takes connected components of the "overlapping or indeterminate" relation. An entry
whose scope is missing, invalid, empty or boundless is in one shared group
(`serial:indeterminate`), the queue form of today's `serial_indeterminate` rule. Group
ids are a hash of the sorted member entry keys.

### D11. Skill flow

Queue mode is on when `ctx.mode == "team"` and the coordinator reports `CAN_QUEUE_WORK`,
or when `--from-queue` is passed. In solo mode without the flag, none of the code below
runs and no helper is imported (the pattern the phase publisher uses).

`/supervise execute` in queue mode:

1. Rehydrate as today. Step 8 ("rebuild projections") now includes: run
   `team_queue.py project --for-publish`, then `try_reconcile_team_queue(document)`.
2. If the coordinator is unreachable or reconcile fails, report `Degraded: team-queue`
   and stop. Queue mode does not fall back to direct per-roadmap dispatch: two
   supervisors doing that at once is the duplicate dispatch the queue exists to prevent.
3. Resume own claims: for each entry from `try_list_team_queue(claimed_by=self)` that has
   no canonical attempt bound to it, continue at step 5 with that claim.
4. Claim: `try_claim_team_queue_entry()` (a `get_work` call with
   `task_types=["roadmap_item"]`) up to the existing concurrency cap.
5. **Re-derive, never trust.** Take only `entry_key`, `roadmap_id`, `item_id`,
   `change_id` and `task_id` from the claim. Look the entry up in a fresh local
   projection. If its state is not `ready`, release the claim through the bridge and go
   to step 4.
6. Run the roadmap's `gate-check`, then `ExecutionAdapter.prepare(...,
   only_item_ids=[item_id], queue_claim={task_id, entry_key, claimed_by})`. `prepare`
   passes both through to `prepare_delegated_batch`, which restricts the ready list to
   those items and stamps `queue_claim` on the attempt record.
7. Commit the checkpoint transition, then publish again (the entry becomes `in_flight`).
8. Launch, child lifecycle, collect and apply: unchanged. After apply and its commit,
   publish again; reconcile moves the row to `completed`, `failed`, or back to `ready`.

`/autopilot-roadmap` in queue mode records its roadmap approval as today, publishes, and
then runs the same loop. It no longer walks only its own roadmap's ready list; the
roadmap it was invoked on is approved and therefore claimable, and the policy decides
what is claimed first. Its SKILL.md states this, because an operator who invokes it on
roadmap A in a team repository may see an agent pick up an item of roadmap B first.

**Invariant test.** `test_work_queue_projection_invariant.py` exempts `change_id` as a
locator. `entry_key`, `roadmap_id`, `item_id` and `task_id` join that exemption; a read
of `state`, `rank`, `hold_reason`, phase or status off a claim result still fails, and
two mutation cases pin it.

### D12. Simulation scenario

`shared-queue-two-principals` in the `multiplayer-simulation` harness: two principals,
two roadmaps, four items with a cross-roadmap dependency and one overlapping-scope pair.
The scenario runs the real projector with `--allow-dirty` against the simulated world and
an in-memory reference implementation of the reconcile and claim rules (the harness runs
offline, without PostgreSQL). It pins: entries attributed to two owners; claim order under
`item_priority` versus `principal_order`; a claimer owned by neither principal; rebuild
equivalence; and no concurrent claims inside a serial group. A control scenario runs one
principal and pins that the projector reports `ownership_mode: solo` and the scenario
makes no reconcile call.

The in-memory reference is a second implementation of D8 and D10 and can drift from the
SQL. A table-driven conformance fixture (`team-queue-conformance.json`: document, prior
rows, expected rows) is executed against both the reference and the real
`reconcile_team_queue` in the coordinator integration tests.

### D13. Solo-mode compatibility

Three independent guarantees:

- **SQL.** With `team_queue_entries` empty, `claim_task` returns the same row as the
  pre-change function for any `work_queue` content (D10). A property test generates
  random ordinary rows and compares the two functions.
- **Skills.** A test asserts that, with one human principal and no flag, a full
  `/supervise execute` dry run imports neither `team_queue` nor the bridge's team-queue
  helpers.
- **Existing suites.** `test_work_queue.py`, `test_work_queue_invariants.py`,
  `test_mcp_work_projection.py` and `test_autopilot_projection_visibility.py` run
  unmodified.

## Package boundaries and ordering

| Package | Owns | Depends on |
|---|---|---|
| `wp-contracts` | the three schemas, the OpenAPI delta, the conformance fixture | none |
| `wp-projector` | `team_queue.py`, `queue_policy.py`, `check_queue_policy.py`, `only_item_ids` and `queue_claim` in the orchestrator | `wp-contracts` |
| `wp-coordinator` | migration, `work_queue.py`, HTTP, MCP, proxy, CLI | `wp-contracts` |
| `wp-skills` | bridge helpers, `/supervise` execution, both SKILL.md files, the invariant test | `wp-projector`, `wp-coordinator` |
| `wp-simulation` | the scenario pack and in-memory reference | `wp-projector` |
| `wp-docs` | the three guides | `wp-contracts` |
| `wp-integration` | merge, full suites, rebuild-equivalence end to end | all |

`wp-projector` and `wp-coordinator` share no file and meet only at the projection schema
and the conformance fixture, so they run in parallel.

## Task sizing notes

No task is XL. One task is L and is kept whole, with the reason recorded here as the
planning rules require:

- **3.6 `reconcile_team_queue` SQL.** The convergence table in D8 is one transaction with
  one lock; splitting it by row case would ship intermediate functions that violate the
  table. Its test task (3.5) is split out and table-driven, which is where the risk is.

Queue-mode execution in `execution.py` (D11 steps 1 to 8) would have been a second L
task. It is split into publication (4.4, 4.5), claim-and-prepare (4.6, 4.7) and own-claim
resume (4.8, 4.9), each with its own test task.

No task's first line contains "and". Where one artifact has two parts (for example the
`only_item_ids` and `queue_claim` parameters of one signature change, tested by one test
task) the task names the single artifact.

## Risks and trade-offs

- **Publishers must commit before publishing and must contain the canonical tip.** This
  is extra discipline for a supervisor on a long-lived branch: it has to merge or rebase
  the canonical ref before it can publish again. Accepted, because the alternative is a
  queue that reflects whichever checkout published last.
- **Unpushed attempts are invisible to other publishers.** Another publisher sees the
  entry as `ready` with a live claim and reports a suspect claim after the grace period.
  No duplicate dispatch results, since the claim is exclusive, but the suspect list will
  have false positives until the claimant pushes. `ri-13`'s draft-PR claim mirror removes
  most of this.
- **A second implementation in the simulation harness.** Mitigated by the shared
  conformance fixture (D12).
- **`claim_task` is hot and shared.** The revision is covered by a property test against
  the old function and an advisory latency benchmark. The migration recreates the single
  six-argument overload only, as 037 did.
- **Policy acceptance is identity-by-metadata.** See D6 limits.
- **Migration number collision** with `causal-trace-ids` or any other change in flight.
  The number is chosen when `wp-coordinator` holds `db:migration-slot`.

## Open questions

Recorded in `proposal.md` under "Open Questions for Jan (assumed defaults)": Q1 external
dependencies on the always-on roadmap, Q2 canonical ref, Q3 what counts as owner
acceptance, Q4 strategies, Q5 solo opt-in, Q6 publish and claim authority.

Two implementation-level questions are left for the implementing agent to settle and
record in the session log:

- Whether `GET /work/team-queue` needs pagination at the sizes seen in practice (the
  plan assumes one page up to 500 entries, with a `limit` parameter).
- Whether the kanban view should show `roadmap_item` rows. The plan leaves the board
  untouched; the rows carry labels so a later change can.
