# Contracts: team-work-queue

Contract sub-types evaluated for this change (design decision ids refer to `../design.md`).

- **JSON Schema, applicable.** Three schemas are the coordination boundary between the
  work packages and the seams later roadmap items extend:
  - `schemas/team-queue-projection.schema.json`: the desired-set document produced by the
    projector (`wp-projector`) and consumed by reconciliation (`wp-coordinator`) and the
    simulation reference (`wp-simulation`). Promoted to
    `openspec/contracts/roadmap-orchestration/schemas/`. D2, D3.
  - `schemas/queue-policy.schema.json`: `openspec/queue-policy.yaml`. Promoted to
    `openspec/schemas/` beside `owners.schema.json` and installed by the roadmap-runtime
    skill's `install_assets/`. D6, D7.
  - `schemas/delegated-dispatch-attempt.queue-claim.schema.json`: the optional
    `queue_claim` property. It is a fragment: `wp-contracts` merges it into
    `openspec/contracts/roadmap-orchestration/schemas/delegated-dispatch-attempt.schema.json`
    under `properties.queue_claim`. That schema has `additionalProperties: false`, so the
    attempt cannot carry the property until it is declared there. `task_id` is the
    tracker's opaque claim reference (a UUID from the shipped coordinator adapter, not
    required to be one) and `tracker` optionally names the adapter, so a different
    tracker does not force a change to persisted checkpoints. D11, D14.
- **Interface stub, applicable.** `interfaces/work_tracker.pyi` is the work tracker
  port: the `WorkTracker` protocol (`head`, `publish`, `ready`, `claim`, `claims_of`,
  `release`), its four value types, its two errors, `resolve()`, and the semantic rules
  R1 to R9 every implementation must meet. Revision 3 added `head`, the `base` parameter
  of `publish` and R9 (the caller reads the publication base before it derives the
  document, design D15) and tightened R6 (`ready` lists what successive claims would
  return, design D16). Revision 4 (Jan's choice, design D15) replaced
  `TrackerHead.source_commit` with `TrackerHead.entry_states`, the published state of
  every entry at the head: the projector compares a derived projection with it and
  refuses one that would undo recorded state, in place of revision 3's git-ancestry
  check. It is the seam Jan asked for in his answer to Q1: the
  queue depends on this interface, this change ships one adapter for it
  (`CoordinatorQueueTracker`), and the always-on roadmap's tracker adapter (`ri-07`) and
  dispatcher daemon (`ri-08`) plug in through it. It is hand-written, not generated, and
  it is a `.pyi` file because the surface is a Python protocol with no wire format of its
  own; the wire formats behind the shipped adapter stay in the OpenAPI file. Promoted to
  `openspec/contracts/roadmap-orchestration/interfaces/`, a new sub-path that
  `wp-contracts` registers in `openspec/contracts/README.md`. A test pins the runtime
  module to the promoted stub by comparing names and signatures. D14.
- **OpenAPI, applicable.** `openapi/work-queue.team-queue.yaml` adds
  `POST /work/team-queue/reconcile`, `POST /work/team-queue/release`,
  `GET /work/team-queue`, whose `claimable` parameter (revision 3, design D16) returns
  the entries successive claims would return, by the claim predicate, and
  `GET /work/team-queue/head` (revision 4, design D5 and D15), which returns the stored
  head with the state of every entry in one unlimited read. `wp-contracts`
  merges it into
  `openspec/contracts/agent-coordinator/openapi/work-queue.yaml`. `POST /work/claim` and
  `POST /work/complete` keep their shapes; their behavior for `roadmap_item` rows is in
  the spec delta. D8, D9, D10.
- **Conformance fixture, applicable.** `fixtures/team-queue-conformance.json` is a
  table of reconcile and claim cases (given rows and head, operation, expected rows and
  response lists). It is executed against the coordinator's SQL and against the
  simulation harness's in-memory reference, which is what keeps the two from drifting.
  Every document in it validates against the projection schema. The twelve cases here are
  the seed (two `list_claimable` cases were added in revision 3 for design D16; revision 4 added two `read_head` cases for design D15); `wp-contracts` adds the cases named in its `description` before promotion to
  `openspec/contracts/agent-coordinator/fixtures/`. D12.
- **Database, described but not contracted as a file.** One migration adds
  `team_queue_entries`, `team_queue_head`, `team_queue_head_history`, the
  `reconcile_team_queue`, `release_team_queue_claim` and head-snapshot functions, a `claim_task`
  revision and a reserved-surface trigger. The DDL sketch is in design D8. No
  `contracts/db/schema.sql` is written: the migration number and final DDL are owned by
  `wp-coordinator` under the `db:migration-slot` lock, and the tables are private to the
  coordinator. What other packages rely on is the HTTP contract and the conformance
  fixture.
- **Events, not applicable.** No new event type. Row status changes on `roadmap_item`
  rows raise the existing `coordinator_task` notifications.
- **Port conformance cases, described but not contracted as a file.** The cases that
  check R1 to R9 ship as code (`work_tracker_conformance.py` in the roadmap-runtime
  skill) so a later tracker implementation in any skill can run them against itself.
  They are distinct from the conformance fixture above: the fixture pins the
  coordinator's convergence table row by row; the port cases pin only what queue code
  may rely on from any tracker. D14.
- **CLI, not contracted.** `team_queue.py` and `check_queue_policy.py` are internal skill
  scripts whose stable output is the projection document itself. The projector's
  publication options (`--base-states`, `--no-base`, `--allow-regression`) and its
  refusal `projection_regresses_published_queue` with the `regressions` list are
  specified in design D15 and the `Publication Regression Check` requirement;
  `coordination-cli work team-queue ...` is covered by the transport-parity requirement.
- **Generated type stubs, not applicable.** Single-language (Python) surface; both sides
  validate against the JSON Schema at runtime. (The interface stub above is authored, not
  generated from the OpenAPI file.)

Live code references the promoted paths only, never this directory, per
`openspec/contracts/README.md`. Tests that need a change-local file resolve it with
`change_dir()`.
