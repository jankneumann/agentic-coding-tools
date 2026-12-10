# Design: Make the work queue a shared team execution surface

> Change ID: `team-work-queue` · Roadmap item `multiplayer-collaboration/ri-08`
> Selected approach: git-derived desired set, set-reconciled into the coordinator
> (provisional, see `proposal.md`).
> Revision 2 (2026-12-10): Jan answered Q1. The tracker and dispatcher the always-on
> roadmap will build sit behind a work tracker port (D14); nothing here waits for them.
> Revision 3 (2026-12-10): two review findings on revision 2. Publication takes its base
> before the projection is derived and requires the publisher's commit to contain the
> published head's commit (D15); `ready()` reads a claimable listing that uses the claim
> predicate (D16). D5, D10, D11 and D14 are amended where they said otherwise.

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
        │  WorkTracker.head, then WorkTracker.publish against that base   (the port, D14, D15)
        │    shipped adapter: POST /work/team-queue/reconcile   (atomic, compare-and-swap)
        ▼
work_queue rows (task_type = roadmap_item) + team_queue_entries
        │  WorkTracker.claim   (locators only)
        │    shipped adapter: POST /work/claim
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
| `roadmap-orchestration` | Team Queue Projection, Team Queue Entry State, Owned Queue Priority Policy, Policy Rank Computation, Queue Claim Binding, Work Tracker Port, Publication Source Ordering |
| `coordination-bridge` | Coordinator Work Tracker Adapter |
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
| `queue_claim_task_id` | the opaque claim reference recorded on the unresolved attempt, when `state` is `in_flight` and the attempt came from the queue (a `work_queue` row id from the shipped adapter; not required to be a UUID, D14) |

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

Containing the canonical tip orders a publisher against the canonical ref only. Two
publishers that are each ahead of it on different branches are not ordered against each
other by this rule; D15 adds the rule that orders them (the publisher's commit must
contain the commit of the published head).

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
them. On `stale_projection_base` the publisher fetches, reads the head again, re-derives
against it and retries once (D15).

`expected_head_digest` is the head the publisher read **before** it derived the document
(D15), never a head read at publish time. A head read inside the publish call always
equals the stored head, so the compare-and-swap would refuse nothing; revision 2 had the
adapter do exactly that and is corrected in D14 and D15.

The coordinator cannot check git ancestry. Three client-side rules and the history check
together stop an out-of-date or diverged checkout from publishing over a newer state: D4
(the publisher contains the canonical tip), D15 (the publisher contains the source commit
of the head it publishes against) and this compare-and-swap (that head is still the
stored one). A publisher that deliberately bypasses D4 or D15 can still regress the head;
publishing is restricted to trust level 3 (D9) and every reconcile is audited.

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

The two added predicates are the **claimability predicate**. The migration defines it
once, as a SQL function over an entry row, and `claim_task` calls that function; the
claimable listing (D16) calls the same one. Neither restates the serial-group subquery.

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
runs and neither the port nor an adapter is imported (the pattern the phase publisher
uses).

Queue mode talks to the queue through one `WorkTracker` value (D14), called `tracker`
below. `ExecutionAdapter` already receives its host and liveness operations by
injection; the tracker is one more injected collaborator, and when none is injected the
queue-mode entry point calls `work_tracker.resolve()` once. `execution.py` names no
bridge team-queue helper and no route.

`/supervise execute` in queue mode:

1. Rehydrate as today. Step 8 ("rebuild projections") now includes the **publication
   routine** (D15), in this order: `base = tracker.head()`; run `team_queue.py project
   --for-publish` with `--base-commit <base.source_commit>` (or `--no-base` when the
   tracker has no head); `tracker.publish(document, base=base)`. On an outcome with
   reason `stale_base`, or a projector refusal with `queue_head_commit_unknown`, fetch
   and run the whole routine once more, starting from a new `tracker.head()`. The
   routine never merges or rebases.
2. If the tracker raises `TrackerUnavailable`, the projector refuses the base
   (`publisher_behind_queue_head`, `queue_head_commit_unknown`), or a publish is not
   accepted, report `Degraded: team-queue` with the reason and stop. Queue mode does not fall back to
   direct per-roadmap dispatch: two supervisors doing that at once is the duplicate
   dispatch the queue exists to prevent.
3. Resume own claims: for each claim from `tracker.claims_of(claimant=self)` that has
   no canonical attempt bound to it, continue at step 5 with that claim.
4. Claim: `tracker.claim(claimant=self)` up to the existing concurrency cap.
5. **Re-derive, never trust.** A `ClaimedEntry` has only `entry_key`, `roadmap_id`,
   `item_id`, `change_id`, `claim_ref`, `tracker` and `claimed_by`; there is nothing
   else on it to trust. Look the entry up in a fresh local projection. If its state is
   not `ready`, `tracker.release(claim, reason=...)` and go to step 4.
6. Run the roadmap's `gate-check`, then `ExecutionAdapter.prepare(...,
   only_item_ids=[item_id], queue_claim=claim.queue_claim())`. `prepare` passes both
   through to `prepare_delegated_batch`, which restricts the ready list to those items
   and stamps `queue_claim` (`task_id` is the claim reference, plus `entry_key`,
   `claimed_by` and `tracker`) on the attempt record.
7. Commit the checkpoint transition, then run the publication routine of step 1 again
   (the entry becomes `in_flight`).
8. Launch, child lifecycle, collect and apply: unchanged. After apply and its commit,
   run the publication routine again; the tracker moves the entry to `completed`,
   `failed`, or back to `ready`.

`/autopilot-roadmap` in queue mode records its roadmap approval as today, publishes, and
then runs the same loop. It no longer walks only its own roadmap's ready list; the
roadmap it was invoked on is approved and therefore claimable, and the policy decides
what is claimed first. Its SKILL.md states this, because an operator who invokes it on
roadmap A in a team repository may see an agent pick up an item of roadmap B first.

**Invariant test.** `test_work_queue_projection_invariant.py` exempts `change_id` as a
locator. `entry_key`, `roadmap_id`, `item_id`, `task_id` and `claim_ref` join that
exemption; a read of `state`, `rank`, `hold_reason`, phase or status off a claim result
still fails, and two mutation cases pin it. The port's value types make the same rule
structural: those fields do not exist on a `ClaimedEntry`.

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
  `/supervise execute` dry run imports none of `team_queue`, `work_tracker`,
  `team_queue_tracker` or the bridge's team-queue helpers.
- **Existing suites.** `test_work_queue.py`, `test_work_queue_invariants.py`,
  `test_mcp_work_projection.py` and `test_autopilot_projection_visibility.py` run
  unmodified.

### D14. The work tracker port (Jan's answer to Q1)

Jan's Gate 1 answer to Q1: *"Abstract out dependency, so we can start the work, but can
quickly adapt if we make changes to the always on tracker"*. The roadmap item listed
two external prerequisites, the always-on roadmap's `ri-07` (tracker adapter) and
`ri-08` (dispatcher daemon), both `candidate` with no change folder. This decision
replaces that ordering dependency with an interface dependency.

**What the two always-on items are.** `ri-07` is described as a work-source adapter
over the coordinator issue tracker's ready-issues query, yielding dispatchable items
with dependency-aware, exclusive claiming. `ri-08` is a long-running service that polls
that adapter on a cadence and wakes headless `/autopilot` or `/autopilot-roadmap`
sessions under a concurrency cap; in its own words it "reasons about nothing; it only
wakes sessions". So one of them is a thing the queue *calls* (a tracker: something
that holds claimable work and hands it out once) and the other is a thing that *calls
the queue* (a driver: something that decides when a claimer runs).

**Where the seam is.** Between everything that derives or executes work and whatever
stores and hands it out:

```
projector (git → document)      claim cycle (/supervise execute, /autopilot-roadmap)
            │                                    │
            └──────────────►  WorkTracker  ◄─────┘        ◄── dispatcher daemon (ri-08)
                                   ▲                           calls ready(), then wakes
                 ┌─────────────────┴──────────────────┐        a session that claims
   CoordinatorQueueTracker (this change)     tracker adapter (always-on ri-07, later)
   over /work/team-queue/* and /work/claim   over whatever the always-on tracker is
```

One port, not two. A separate "work source" interface was considered and dropped:
today's sources (`roadmap.yaml` files, read by the projector) are not what the
always-on roadmap may change, and the projection document (D2) is already the single
shape work enters in. A separate "dispatcher" interface was considered and dropped:
the daemon implements nothing the queue calls. It needs one read, `ready()`, to decide
whether to wake anyone, and that read is on the port.

**The interface.** Contracted in `contracts/interfaces/work_tracker.pyi`; implemented
in `skills/roadmap-runtime/scripts/work_tracker.py` (standard library only):

| Member | Purpose | Used today by |
|---|---|---|
| `head() -> TrackerHead \| None` | what was last published: an opaque base token plus its source commit | D11 steps 1, 7, 8 (D15) |
| `publish(document, *, base) -> PublishOutcome` | converge the tracker to one projection document, only if its head is still `base` | D11 steps 1, 7, 8 |
| `ready(*, limit) -> Sequence[ReadyEntry]` | the entries successive claims would return, in that order; claims nothing (D16) | the conformance cases; `ri-08` later |
| `claim(*, claimant) -> ClaimedEntry \| None` | claim the next entry | D11 step 4 |
| `claims_of(*, claimant) -> Sequence[ClaimedEntry]` | the claimant's live claims | D11 step 3 |
| `release(claim, *, reason) -> bool` | give a claim back | D11 step 5 |
| `resolve(tracker_id=None) -> WorkTracker` | build a tracker from the tracker table | the queue-mode entry point |

Value types are frozen dataclasses of locators (`ReadyEntry`, `ClaimedEntry`) plus
`TrackerHead(token, source_commit)` and `PublishOutcome(accepted, reason, report)`.
`ClaimedEntry.claim_ref` and `TrackerHead.token` are opaque and tracker-scoped. The one
error is `TrackerUnavailable(reason)`. Nine semantic rules (R1 to R9 in the stub) say
what queue code may rely on: the tracker stores what was published and never computes
state or rank (R1); `claim` returns the lowest-ranked claimable entry (R2); a claim is
exclusive and never ends by elapsed time (R3); results are locators only (R4); `ready`
lists what successive claims would return (R6); a publish is conditional on the base the
caller read earlier (R9); and so on.

`ready()` has no caller among the skills this change ships. It is on the port now
because the daemon is the one consumer already known and adding it later would be the
first thing `ri-08` asks for. It is advisory **in time** by contract (R6): the answer may
be stale by the time `claim()` runs, and `claim()` is the authority. It is not allowed to
be wrong at the moment it is read: every entry it returns passes the claim predicate
(D16). Revision 2 built it from a listing filtered by state only, which listed a
serial-group peer of claimed or in-flight work as ready; D16 replaces that.

**What is deliberately not on the port.** How a tracker compares the base is its own
business: for the coordinator it is the head digest and the compare-and-swap of D5,
carried as `TrackerHead.token`. What **is** on the port since revision 3 is the base
itself, because only the caller can read it at the right moment, before it derives the
document (D15). Authorization (D9) is the transport's. Suspect-claim lists, released and
cancelled keys are in `PublishOutcome.report`, which queue code logs and never branches
on. The convergence table (D8) and the claim SQL (D10) are how the shipped tracker
meets R1 to R3, not part of what a tracker must look like.

**The adapter shipped now.** `skills/coordination-bridge/scripts/team_queue_tracker.py`
defines `CoordinatorQueueTracker` (tracker id `coordinator-work-queue`) over the four
bridge helpers: `head` reads the stored head from the listing (`limit=1`); `publish`
reconciles with the caller's `base.token` as the expected head (null when `base` is
`None`) and reads no head of its own, mapping `stale_projection_base` to the port's
reserved `stale_base`; `claim` is `get_work` with `task_types=["roadmap_item"]`;
`claims_of` is the listing filtered by claimant; `ready` is the claimable listing
(`claimable=true`, D16) returned in the coordinator's order; `release` is the release
route. A helper result that
reports a transport failure becomes `TrackerUnavailable`. The adapter holds no queue
rule.

"Today's sources" are therefore wired like this: `roadmap.yaml` and the checkpoints
reach the tracker through the projector's document and `publish`; `/supervise execute`
and `/autopilot-roadmap` are the two callers of the claim cycle, which holds a
`WorkTracker` and nothing more specific.

**Selection.** `work_tracker.resolve()` reads a closed tracker table,
`{tracker_id: (skill scripts directory, module, factory)}`, with one row in this
change, and imports the adapter module only when called. `DEFAULT_TRACKER` names the
row used when no id is given. An unknown id fails closed with `unknown_work_tracker`.
There is no environment variable, no flag and no entry-point discovery: which tracker
a repository uses is a reviewed, one-line change to a tracked file, not process
configuration. Tests and the simulation inject a tracker directly.

**Conformance.** `skills/roadmap-runtime/scripts/work_tracker_conformance.py` holds the
cases for R1 to R9 as plain functions over a tracker factory, with `ReferenceTracker`,
an in-memory implementation of the port. It ships in the skill payload, not under
`tests/`, so a tracker written in another skill can run the cases against itself. The
cases run against `ReferenceTracker` in `wp-tracker-port`, and against
`CoordinatorQueueTracker` bound to a PostgreSQL-backed coordinator in `wp-integration`.
`ReferenceTracker` is also the "second implementation" of the substitution test: the
real claim cycle is run with it injected and must prepare the same attempts.

**How the always-on items plug in later.**

- `ri-07` (tracker adapter) writes a module with a class that satisfies `WorkTracker`,
  adds one row to the tracker table, and runs the conformance cases against it. If it
  is to become the default, it changes `DEFAULT_TRACKER`. The projector, the claim
  cycle, the orchestrator and the coordinator's team-queue surface do not change. If
  the always-on tracker turns out to *be* the coordinator work queue with more in it,
  `ri-07` extends `CoordinatorQueueTracker` instead; the port is the same either way.
- `ri-08` (dispatcher daemon) is a consumer: on its cadence it calls
  `resolve().ready(limit=cap)` and wakes at most that many sessions running
  `/supervise execute` or `/autopilot-roadmap` with distinct agent ids. The length of
  the answer is the number of claims that can succeed at that moment (D16), so a queue
  whose only ready entries are serial-group peers of live work wakes nobody. Those sessions
  are the claimers, through the same port. The daemon needs no change in this
  repository's queue code to do that, and the queue needs no daemon to work.

**What has to change if the tracker's shape changes.**

| If the always-on tracker turns out to... | What changes | What does not |
|---|---|---|
| use different routes, a different service or a different transport | the adapter module and one table row | everything else |
| issue claim ids that are not UUIDs | nothing: `claim_ref` is opaque, and `queue_claim.task_id` and `queue_claim_task_id` are opaque strings in the schemas | |
| have no atomic set reconcile (per-item upserts only) | the adapter's `publish` converges item by item; rule R1's all-or-nothing case fails conformance until the tracker gains an atomic operation or the adapter serializes publishers itself | the port |
| need extra inputs to publish (a tenant, a board, a label) | the adapter's constructor, fed by the table row's factory | the port's methods |
| want to be told when a claim's work finishes | nothing: terminal state arrives through the next `publish` (R1), as it does today | |
| rank or filter work itself | not supported, on purpose. Order and readiness come from git (D3, D7); a tracker that reorders fails conformance. Allowing it would be a change to D3 and D7 and a new port version | |
| hand out work that is not a roadmap item (plain issues) | a port version bump: `ReadyEntry` and `ClaimedEntry` are roadmap-item locators today. Out of scope here; `ri-07`'s issue-shaped work would be a second kind added then | the six method names |
| push instead of being polled | one optional method added to the port; no existing method changes and the version stays | |
| have no head it can compare (no conditional write at all) | the adapter serializes publishers itself and synthesizes the token; rule R9 fails conformance until it does | the port |

Every row but the three that name a port version bump or a new port method is contained
in an adapter. Those three are the cases
where "adapt quickly" stops being true, and they are named so they are decisions, not
surprises.

`TrackerHead.source_commit` is the one git fact a tracker hands back. It is not read as
execution state: the only consumer is the projector's containment check (D15), which
compares it with the publisher's own history and derives nothing from it.

**Port stability.** `TRACKER_PORT_VERSION` is 1. It changes only when an existing
method's parameters, result type or one of R1 to R9 changes. Revision 3 of this plan
added `head`, the `base` parameter of `publish` and R9, and tightened R6, before any
implementation existed; the version the port first ships with is still 1. A test compares the
runtime module's names and signatures with the promoted stub, so the port cannot drift
from its contract silently.

**Roadmap consequence.** The `external_depends_on` edges from
`multiplayer-collaboration/ri-08` to the two always-on items are removed in this
revision, so the readiness resolver no longer withholds the item. Nothing is added on
the always-on side: a roadmap item cannot express "implements this interface", so the
relationship is recorded in this item's rationale and in this decision.

### D15. Publication base and source ordering (review finding, revision 3)

**The fault in revision 2.** The adapter read the stored head inside `publish()` and
passed it as the expected head. The compare-and-swap therefore always matched. Take two
publishers, A and B, on different branches that both contain the canonical tip, so both
pass D4. B applies a result, commits it and publishes: item X is `completed`. A's
checkout does not have B's commit; A derives a projection in which X is still `ready`
and publishes. The adapter reads B's head, sends it as the expected head, and the
coordinator accepts. D8's last row then reactivates X, and work B finished is claimable
again. D5's history check does not see it, because A's source commit was never a head.

Reading the head before deriving is necessary and not sufficient. If A reads B's head
first and then derives from a checkout that still lacks B's commit, the document is as
stale as before. What is missing is an order between the document's source commit and
the stored head's source commit. Git ancestry is the only such order both sides can
verify, and only the publisher can evaluate it, as with D4.

**The rule.** One publication is three steps in a fixed order, the publication routine
of D11:

1. `base = tracker.head()`. `None` when nothing was published (first publication, or a
   rebuilt tracker).
2. `team_queue.py project --for-publish` takes the base explicitly: `--base-commit
   <base.source_commit>`, or `--no-base` when `base` is `None`. `--for-publish` with
   neither fails with `publication_base_required`, so a caller cannot skip step 1 by
   omission. With a base commit `S` the projector requires that `S` is `HEAD` or an
   ancestor of it (`git merge-base --is-ancestor S HEAD`). It fails with
   `queue_head_commit_unknown` when the local object database does not have `S`, and
   with `publisher_behind_queue_head` when it has `S` and `HEAD` does not descend from
   it. The check runs in both ownership modes; D4's canonical-tip check stays
   team-only.
3. `tracker.publish(document, base=base)`. The tracker accepts only if its head is still
   `base` (port rule R9); for the coordinator that is D5's compare-and-swap with
   `base.token` as `expected_head_digest`. The adapter never reads a head inside
   `publish`.

On `stale_base`, or on `queue_head_commit_unknown` (the commit may simply not be fetched
yet), the caller fetches and runs all three steps once more. It does not merge or
rebase: integrating another publisher's commits is the operator's or the owning
skill's decision, not a side effect of publishing.

**Why this closes it.** An accepted, non-replay publication now implies two things: the
stored head was `base` at the instant of reconcile (step 3, under the queue lock), and
the document's source commit descends from `base.source_commit` (step 2). By induction
the source commits of successive heads form one chain of descendants, so every accepted
document was derived from a tree that contains the checkpoint evidence of every earlier
head. In the scenario above A fails at step 2 with `queue_head_commit_unknown` or
`publisher_behind_queue_head`; if B published between A's steps 1 and 3, A gets
`stale_base`, re-reads B's head and then fails at step 2. X stays `completed`. A replay
(the document's digest equals the head, D5) changes nothing and stays accepted whatever
`base` is, which keeps the rebuild path.

**The base is not in the document.** `--base-commit` gates derivation and is not written
anywhere: the projection for a commit is byte-identical with any base that passes. D2's
rule that the document holds no coordinator-derived value is unchanged, and so is the
rebuild guarantee.

**Rewritten or lost head commits.** Ancestry breaks when the commit a head was published
from is amended, rebased, squash- or rebase-merged, or never pushed and lost. Every
later publisher would then be refused. `--supersede-head <sha>` on `project
--for-publish` skips the ancestry check for exactly that commit (it must equal
`--base-commit`). It is an operator flag: no skill passes it, both SKILL.md files say
so, and a test asserts `execution.py` never names it. The reconcile that follows is
audited like any other (D9).

**What this costs.** Publishers must share one line of history for the commits they
publish from. A publisher may still be ahead of the canonical ref (D4), but the next
publisher has to have that commit and descend from it, so in team mode a supervisor
pushes its checkpoint commit before or right after it publishes, and a second supervisor
merges it before its own next publication. Revision 2 let two diverged supervisors
publish alternately and described the effect as suspect claims; that alternation is what
reactivated completed work, and it is now refused. A publisher that publishes an
unpushed commit stalls the others with `queue_head_commit_unknown` until it pushes;
`team_queue_head.updated_by` names who to ask. This is the same trade as D4: a refusal
in place of a queue that reflects whichever checkout published last.

**Alternatives rejected.** *Record the base in the document:* breaks byte-identical
output and the rebuild replay, and puts a coordinator value in a git-derived artifact.
*Have the coordinator refuse only reactivations unless the client attests ancestry:* the
attestation is as client-trusted as this rule, the coordinator would have to define
which transitions count as a regression (a stale document can also cancel, release and
reorder), and the head would still flap between branches. *Keep the head read inside
`publish` and add the ancestry check to the adapter:* puts a git rule in every tracker
adapter instead of once in the projector, beside D4's.

### D16. The claimable read (review finding, revision 3)

**The fault in revision 2.** The port promised that `ready()` returns claimable entries
in claim order, and R2 defines claimable with the serial-group rule. The adapter built
`ready()` from `GET /work/team-queue` filtered by state (and the listing can filter only
by state, owner and claimant). An entry whose state is `ready` but whose serial group
has a claimed, running or `in_flight` member was therefore listed, although `claim()`
withholds it. The daemon of always-on `ri-08` would wake sessions that find nothing to
claim. Filtering in the adapter was not an option: it would be a second copy of a queue
rule (D14 says the adapter holds none) over a listing that is capped at 500 entries.

**The rule.** `GET /work/team-queue` gains `claimable=true`. With it the listing returns
the entries that successive claims for `roadmap_item` would return if nothing else
changed, in that order:

- an entry is a candidate when the claimability predicate of D10 holds for it and its
  row is `pending`; the listing calls the same SQL function `claim_task` calls;
- of the candidates in one serial group only the lowest-ranked is returned, because
  claiming it makes the others unclaimable;
- order is ascending rank; `limit` applies after both rules.

`claimable=true` cannot be combined with `state`, `owner` or `claimed_by`; the
combination is a 422. The read takes no lock and claims nothing. The same parameter
exists on the MCP tool, the proxy mapping and the CLI (transport parity).

The port's R6 is tightened to say this: `ready(limit=n)` equals the sequence of entries
that `n` successive `claim()` calls would return, so its length is the number of claims
that can succeed now. `CoordinatorQueueTracker.ready` returns the claimable listing
unchanged; it neither filters nor sorts.

**How it is pinned.** The conformance fixture gains `list_claimable` cases (a peer of a
claimed entry, a peer of an `in_flight` entry, two unclaimed peers), executed against
the SQL and the simulation reference. The port conformance case for R6 checks `ready()`
against a following run of `claim()` calls on `ReferenceTracker` and, in
`wp-integration`, on the real coordinator. A coordinator property test generates entry
sets and asserts the claimable listing equals the drained claim sequence.

## Package boundaries and ordering

| Package | Owns | Depends on |
|---|---|---|
| `wp-contracts` | the three schemas, the work tracker stub, the OpenAPI delta, the conformance fixture | none |
| `wp-projector` | `team_queue.py`, `queue_policy.py`, `check_queue_policy.py`, `only_item_ids` and `queue_claim` in the orchestrator | `wp-contracts` |
| `wp-coordinator` | migration, `work_queue.py`, HTTP, MCP, proxy, CLI | `wp-contracts` |
| `wp-tracker-port` | `work_tracker.py`, `work_tracker_conformance.py` with `ReferenceTracker` | `wp-contracts` |
| `wp-skills` | bridge helpers, `CoordinatorQueueTracker`, `/supervise` execution, both SKILL.md files, the invariant test | `wp-projector`, `wp-coordinator`, `wp-tracker-port` |
| `wp-simulation` | the scenario pack and in-memory reference | `wp-projector` |
| `wp-docs` | the three guides | `wp-contracts` |
| `wp-integration` | merge, full suites, rebuild-equivalence end to end, port conformance against the real coordinator | all |

`wp-projector` and `wp-coordinator` share no file and meet only at the projection schema
and the conformance fixture, so they run in parallel. `wp-tracker-port` runs beside
them: it touches two new files in `skills/roadmap-runtime/scripts/` that
`wp-projector` does not own, and depends only on the promoted stub and attempt schema.

## Task sizing notes

No task is XL. One task is L and is kept whole, with the reason recorded here as the
planning rules require:

- **3.6 `reconcile_team_queue` SQL.** The convergence table in D8 is one transaction with
  one lock; splitting it by row case would ship intermediate functions that violate the
  table. Its test task (3.5) is split out and table-driven, which is where the risk is.

Queue-mode execution in `execution.py` (D11 steps 1 to 8) would have been a second L
task. It is split into publication (4.6, 4.8), claim-and-prepare (4.9, 4.10) and
own-claim resume (4.11, 4.12), each with its own test task. Phase 4 was renumbered in
revision 2 when the adapter tasks (4.4, 4.5) and the substitution test (4.7) were
inserted; no other phase's ids changed, and the port's own tasks are Phase 8 so that
they did not have to.

Revision 3 added tasks without moving an id: 2.16 and 2.17 (the publication base in the
projector, D15), 3.19 to 3.22 (the claimable listing on the service and the four
transports, D16), 7.6 (the two-publisher end-to-end test), 8.5 and 8.6 (the port cases
for R9 and the tightened R6). Each new implementation task has its own test task before
it. Existing test tasks whose subject changed (1.8, 4.1, 4.4, 4.6, 8.1) cite the new
scenarios; none of them grew past M. 8.2 and 8.4 already build the six-method protocol
and a `ReferenceTracker` that satisfies it; 8.6 adds the cases that check the two new
rules.

The port is small on purpose: 8.2 (the module) is S and 8.4 (the conformance cases with
the reference tracker) is M. The reference tracker is kept inside the conformance
module instead of getting its own task because the cases cannot be written or run
without it.

No task's first line contains "and". Where one artifact has two parts (for example the
`only_item_ids` and `queue_claim` parameters of one signature change, tested by one test
task) the task names the single artifact.

## Risks and trade-offs

- **Publishers must commit before publishing and must contain the canonical tip.** This
  is extra discipline for a supervisor on a long-lived branch: it has to merge the
  canonical ref before it can publish again (a rebase rewrites the commit it last
  published from, which D15 then refuses). Accepted, because the alternative is a queue
  that reflects whichever checkout published last.
- **Publishers must contain the commit of the head they publish against (D15).** Two
  supervisors on diverged branches can no longer publish alternately; the second is
  refused until it has merged the first one's published commit. A supervisor that
  publishes a commit it has not pushed stalls every other publisher until it pushes.
  This is a real tightening of team-mode operation compared with revision 2, accepted
  because alternating publication is what let a stale checkout reactivate completed
  work. Repositories that rebase-merge or squash-merge the branch a head was published
  from will need `--supersede-head` after such a merge unless supervisors publish from
  a branch that is merged without rewriting.
- **Unpushed attempts are invisible to claimers on other checkouts.** A publisher that
  lacks the commit can no longer publish over it (D15), so the published state keeps the
  entry `in_flight`. A crash between claim and persist still leaves a `ready` entry with
  a live claim, reported as a suspect claim after the grace period. `ri-13`'s draft-PR
  claim mirror removes most of this.
- **A second implementation in the simulation harness.** Mitigated by the shared
  conformance fixture (D12).
- **`claim_task` is hot and shared.** The revision is covered by a property test against
  the old function and an advisory latency benchmark. The migration recreates the single
  six-argument overload only, as 037 did.
- **Policy acceptance is identity-by-metadata.** See D6 limits.
- **The port is shaped by one real implementation and a guess about the next.** The
  always-on items have descriptions but no design, so R1 to R9 encode what the queue
  needs, not what that tracker will find natural. The table in D14 lists the three
  shape changes the port would not absorb. Mitigation: the port is six methods, and
  the conformance cases say exactly which promise a new tracker breaks.
- **A third in-memory implementation.** `ReferenceTracker` (port semantics only) sits
  beside the simulation's reference of the coordinator rules (D12) and the SQL. It
  implements R1 to R9 and not the convergence table, and `wp-integration` runs the same
  port cases against the real coordinator, which is where a disagreement would show.
- **`ready()` ships without a production caller.** Accepted for the reason in D14; it
  is covered by the conformance cases so it cannot rot unnoticed.
- **The claimable listing is a second reader of the claim predicate.** It is one SQL
  function with two callers, and the listing adds the one-per-serial-group rule on top.
  A drift between the listing and `claim_task` would show as a failure of the
  drained-claim-sequence property test (D16).
- **Migration number collision** with `causal-trace-ids` or any other change in flight.
  The number is chosen when `wp-coordinator` holds `db:migration-slot`.

## Open questions

Q1 (external dependencies on the always-on roadmap) is answered by Jan and settled in
D14. Still recorded in `proposal.md` under "Open Questions for Jan" as assumed defaults:
Q2 canonical ref, Q3 what counts as owner acceptance, Q4 strategies, Q5 solo opt-in,
Q6 publish and claim authority.

Two implementation-level questions are left for the implementing agent to settle and
record in the session log:

- Whether `GET /work/team-queue` needs pagination at the sizes seen in practice (the
  plan assumes one page up to 500 entries, with a `limit` parameter).
- Whether the kanban view should show `roadmap_item` rows. The plan leaves the board
  untouched; the rows carry labels so a later change can.
