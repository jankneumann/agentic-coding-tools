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
    attempt cannot carry the property until it is declared there. D11.
- **OpenAPI, applicable.** `openapi/work-queue.team-queue.yaml` adds
  `POST /work/team-queue/reconcile`, `POST /work/team-queue/release` and
  `GET /work/team-queue`. `wp-contracts` merges it into
  `openspec/contracts/agent-coordinator/openapi/work-queue.yaml`. `POST /work/claim` and
  `POST /work/complete` keep their shapes; their behavior for `roadmap_item` rows is in
  the spec delta. D8, D9, D10.
- **Conformance fixture, applicable.** `fixtures/team-queue-conformance.json` is a
  table of reconcile and claim cases (given rows and head, operation, expected rows and
  response lists). It is executed against the coordinator's SQL and against the
  simulation harness's in-memory reference, which is what keeps the two from drifting.
  Every document in it validates against the projection schema. The eight cases here are
  the seed; `wp-contracts` adds the cases named in its `description` before promotion to
  `openspec/contracts/agent-coordinator/fixtures/`. D12.
- **Database, described but not contracted as a file.** One migration adds
  `team_queue_entries`, `team_queue_head`, `team_queue_head_history`, the
  `reconcile_team_queue` and `release_team_queue_claim` functions, a `claim_task`
  revision and a reserved-surface trigger. The DDL sketch is in design D8. No
  `contracts/db/schema.sql` is written: the migration number and final DDL are owned by
  `wp-coordinator` under the `db:migration-slot` lock, and the tables are private to the
  coordinator. What other packages rely on is the HTTP contract and the conformance
  fixture.
- **Events, not applicable.** No new event type. Row status changes on `roadmap_item`
  rows raise the existing `coordinator_task` notifications.
- **CLI, not contracted.** `team_queue.py` and `check_queue_policy.py` are internal skill
  scripts whose stable output is the projection document itself;
  `coordination-cli work team-queue ...` is covered by the transport-parity requirement.
- **Generated type stubs, not applicable.** Single-language (Python) surface; both sides
  validate against the JSON Schema at runtime.

Live code references the promoted paths only, never this directory, per
`openspec/contracts/README.md`. Tests that need a change-local file resolve it with
`change_dir()`.
