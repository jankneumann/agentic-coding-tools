# Tasks: team-work-queue

> Change ID: `team-work-queue` · Roadmap item `multiplayer-collaboration/ri-08`

Sizes follow the plan-feature sizing table. TDD ordering: every test task precedes the
implementation task it verifies, and that task depends on it. Spec scenario references name
`<capability> / "<scenario>"` in `specs/`; design decisions reference `design.md`. No task
is XL. One task is L (3.6) and is kept whole for the reason recorded in `design.md` under
"Task sizing notes". Tests locate this change's files with `change_dir()`, never a literal
`openspec/changes/team-work-queue/` path.

## Status

- [x] Planning
- [ ] Implementation
- [ ] Testing
- [ ] Review
- [ ] Done

## Phase 1: Contracts promoted to their stable homes (`wp-contracts`)

- [ ] 1.1 Write `skills/tests/roadmap-runtime/test_team_queue_contracts.py`: the promoted
      projection schema, policy schema, conformance fixture are byte-identical to the drafts
      under this change's `contracts/`; every fixture document validates against the
      projection schema; positive plus negative policy instances cover each
      `additionalProperties: false` boundary, the strategy/principals rule (S)
      **Spec scenarios**: roadmap-orchestration / "Unchanged git state gives byte-identical output" (schema half)
      **Contracts**: contracts/schemas/team-queue-projection.schema.json, contracts/schemas/queue-policy.schema.json, contracts/fixtures/team-queue-conformance.json
      **Design decisions**: D2, D6
      **Dependencies**: none
- [ ] 1.2 Promote `team-queue-projection.schema.json` to
      `openspec/contracts/roadmap-orchestration/schemas/`, with its
      `skills/roadmap-runtime/install_assets/` copy (S)
      **Dependencies**: 1.1
- [ ] 1.3 Promote `queue-policy.schema.json` to `openspec/schemas/`, with its
      `skills/roadmap-runtime/install_assets/` copy (S)
      **Dependencies**: 1.1
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 1.4 Extend `skills/tests/roadmap-runtime/test_dispatch_schema_parity.py`: an attempt
      carrying a valid `queue_claim` validates, a malformed one is rejected, every existing
      attempt fixture still validates (S)
      **Spec scenarios**: roadmap-orchestration / "Unrestricted preparation is unchanged"
      **Contracts**: contracts/schemas/delegated-dispatch-attempt.queue-claim.schema.json
      **Design decisions**: D11
      **Dependencies**: none
- [ ] 1.5 Merge the `queue_claim` property into
      `openspec/contracts/roadmap-orchestration/schemas/delegated-dispatch-attempt.schema.json`,
      mirroring it to the installed copy (S)
      **Dependencies**: 1.4
- [ ] 1.6 Extend the conformance fixture with the cases its `description` names
      (terminal-row reactivation, `in_flight` over a pending row, own-claim release,
      reserved task type), then promote it to
      `openspec/contracts/agent-coordinator/fixtures/` (M)
      **Contracts**: contracts/fixtures/team-queue-conformance.json
      **Design decisions**: D8, D12
      **Dependencies**: 1.1
- [ ] 1.7 Merge `contracts/openapi/work-queue.team-queue.yaml` into
      `openspec/contracts/agent-coordinator/openapi/work-queue.yaml` (version 2.2.0), each
      operation carrying its `x-traceability` block (S)
      **Contracts**: contracts/openapi/work-queue.team-queue.yaml
      **Dependencies**: none
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 2: Projector (`wp-projector`)

- [ ] 2.1 Write `skills/tests/roadmap-runtime/test_queue_policy.py` over a fixture git
      history: owner revision in force, non-owner revision rejected with a diagnostic,
      ownership takeover rejected, unmerged edit ignored, absent file gives `builtin`,
      `require_signed` honored (M)
      **Spec scenarios**: roadmap-orchestration / "The owner's revision takes effect", "A non-owner's revision is not accepted", "A non-owner cannot take over ownership", "An unmerged edit has no effect", "No policy means the built-in order"
      **Contracts**: contracts/schemas/queue-policy.schema.json
      **Design decisions**: D4, D6
      **Dependencies**: 1.3
- [ ] 2.2 Implement `skills/roadmap-runtime/scripts/queue_policy.py`: `canonical_ref()`,
      `resolve()` returning the in-force revision with rejected-revision diagnostics (M)
      **Dependencies**: 2.1
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 2.3 Write rank tests: `item_priority` equals the resolver order, `principal_order`
      beats item priority across principals, the weighted sequence A, B, A, A, B, B,
      `unlisted` placement, rank stability when a state changes (S)
      **Spec scenarios**: roadmap-orchestration / "Principal order ranks one principal's entries first", "Weighted round robin interleaves by weight", "Rank is stable when another entry changes state"
      **Design decisions**: D7
      **Dependencies**: none
- [ ] 2.4 Implement `queue_policy.rank()` for the three strategies (S)
      **Dependencies**: 2.3
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 2.5 Write `skills/tests/roadmap-runtime/test_team_queue_state.py`: one case per rule
      of the state predicate, in evaluation order, plus the AST check that
      `_get_ready_items` still has exactly one definition (M)
      **Spec scenarios**: roadmap-orchestration / "A dependency-ready item of an approved roadmap is ready", "An item with an unmet prerequisite is blocked", "An item of an unapproved roadmap is held", "An item with an unresolved attempt is in flight", "Checkpoint terminal state wins"
      **Design decisions**: D3
      **Dependencies**: none
- [ ] 2.6 Implement `team_queue.entry_state()` in
      `skills/roadmap-runtime/scripts/team_queue.py`, importing the shared admission rule (M)
      **Dependencies**: 2.5
- [ ] 2.7 Write serial-group tests: disjoint scopes give no group, overlapping scopes share
      one, three-way transitive overlap is one component, missing scope evidence joins
      `serial:indeterminate`, group ids are stable under input reordering (S)
      **Design decisions**: D10
      **Dependencies**: none
- [ ] 2.8 Implement `team_queue.serial_groups()` over the existing scope classifier (S)
      **Dependencies**: 2.7
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 2.9 Write `skills/tests/roadmap-runtime/test_team_queue_project.py`: two-principal
      attribution, default-owner fallback, byte-identical reruns, advisory-state
      independence, hard-invalid input stops, dirty inputs refused, publisher behind the
      canonical ref refused, output validates against the promoted schema (M)
      **Spec scenarios**: roadmap-orchestration / "Two principals' roadmaps project into one attributed set", "Unchanged git state gives byte-identical output", "Advisory and queue state cannot change the projection", "Hard-invalid input stops projection", "Modified projection inputs are refused", "A publisher behind the canonical ref is refused"
      **Contracts**: contracts/schemas/team-queue-projection.schema.json
      **Design decisions**: D2, D3, D4
      **Dependencies**: 1.2
- [ ] 2.10 Implement `team_queue.project()` with its CLI (`project`, `--for-publish`,
      `--allow-dirty`), composing the resolver, ownership resolver, policy, rank, serial
      groups (M)
      **Dependencies**: 2.2, 2.4, 2.6, 2.8, 2.9
- [ ] 2.11 Write `test_check_queue_policy.py`: `queue_policy_owner_mismatch` in team mode,
      silence in solo mode, `--strict` exit code, `--json` shape (S)
      **Spec scenarios**: roadmap-orchestration / "Owner and review routing disagree"
      **Design decisions**: D6
      **Dependencies**: 2.2
- [ ] 2.12 Implement `skills/roadmap-runtime/scripts/check_queue_policy.py` (S)
      **Dependencies**: 2.11
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 2.13 Write `skills/tests/autopilot-roadmap/test_prepare_item_restriction.py`:
      restriction prepares exactly the named item with its `queue_claim`, a non-ready named
      item prepares nothing, an unrestricted call writes no `queue_claim` (S)
      **Spec scenarios**: roadmap-orchestration / "A claimed entry prepares exactly its item", "A restricted item that is not ready is not dispatched", "Unrestricted preparation is unchanged"
      **Contracts**: contracts/schemas/delegated-dispatch-attempt.queue-claim.schema.json
      **Design decisions**: D11
      **Dependencies**: 1.5
- [ ] 2.14 Add the `only_item_ids` / `queue_claim` parameters to
      `prepare_delegated_batch` in `skills/autopilot-roadmap/scripts/orchestrator.py` (S)
      **Dependencies**: 2.13
- [ ] 2.15 Document the projector, policy resolver, check CLI in
      `skills/roadmap-runtime/SKILL.md` (import surface, failure codes) (XS)
      **Dependencies**: 2.10, 2.12
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 3: Coordinator (`wp-coordinator`)

- [ ] 3.1 Write `agent-coordinator/tests/integration/test_team_queue_schema.py`: the three
      tables exist, a direct insert of `task_type = 'roadmap_item'` or the reserved label is
      rejected, `submit_task` returns `reserved_task_type` (S)
      **Spec scenarios**: agent-coordinator / "Reserved surface is rejected outside reconciliation"
      **Design decisions**: D8
      **Dependencies**: none
- [ ] 3.2 Write the migration's storage half: `team_queue_entries`, `team_queue_head`,
      `team_queue_head_history`, the reserved-surface trigger, the `submit_task` guard;
      take the migration number under `db:migration-slot` (M)
      **Dependencies**: 3.1
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 3.3 Write the claim equivalence property test: with no entry rows, the revised
      `claim_task` selects the same row as the pre-change function over generated
      `work_queue` contents (M)
      **Spec scenarios**: agent-coordinator / "Ordinary claim order is unchanged"
      **Design decisions**: D10, D13
      **Dependencies**: 3.2
- [ ] 3.4 Write claim-ordering integration tests: rank order, owner independence,
      non-ready withholding, one live claim per serial group under 20 concurrent claimers,
      no duplicate over 50 entries, locator-only `input_data` (M)
      **Spec scenarios**: agent-coordinator / "The lowest-ranked ready entry is claimed first", "Claiming is independent of entry owner", "Non-ready entries are never returned", "A serial group admits one live claim", "Entries are claimed exactly once", "The claim result carries locators only"
      **Contracts**: contracts/fixtures/team-queue-conformance.json (claim_sequence cases)
      **Design decisions**: D10
      **Dependencies**: 3.2, 1.6
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 3.5 Write the table-driven reconcile conformance test executing every `reconcile`
      case of the promoted fixture against PostgreSQL, plus the rebuild-equivalence case
      over the listing (M)
      **Spec scenarios**: agent-coordinator / "First publication creates attributed entries", "Deleting rows and replaying rebuilds the same entries", "A stale base is rejected", "A regressed source commit is rejected", "Removed items are cancelled", "Terminal state comes from the document", "A held entry releases its claim", "A live claim is not released by time"
      **Contracts**: contracts/fixtures/team-queue-conformance.json, contracts/schemas/team-queue-projection.schema.json
      **Design decisions**: D5, D8
      **Dependencies**: 3.2, 1.6
- [ ] 3.6 Implement `reconcile_team_queue` in the migration: queue-wide advisory lock, head
      compare-and-swap with history, the convergence table of design D8 (L)
      **Dependencies**: 3.5
- [ ] 3.7 Implement the `claim_task` revision: entry join, state filter, serial-group
      exclusion under the claim advisory lock, rank ordering (M)
      **Dependencies**: 3.3, 3.4
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 3.8 Write claim-lifecycle tests: `complete_task` refuses a `roadmap_item` row, a
      claimant releases its own claim, a third agent without authority is denied (S)
      **Spec scenarios**: agent-coordinator / "A claimant cannot complete a queue entry", "A claimant releases its own claim", "Another agent cannot release a claim without authority"
      **Design decisions**: D8, D9
      **Dependencies**: 3.6
- [ ] 3.9 Implement `release_team_queue_claim` with the `complete_task` guard (S)
      **Dependencies**: 3.8
- [ ] 3.10 Write `agent-coordinator/tests/test_team_queue_service.py`: document validation,
      null source commit refused, `publish_work_projection` on `team-queue` enforced in
      native plus Cedar modes, listing filters, sorted response lists (M)
      **Spec scenarios**: agent-coordinator / "Publication requires projection authority", "Entries are attributed to owner and source item", "An agent lists its own claims"
      **Contracts**: contracts/openapi/work-queue.team-queue.yaml
      **Design decisions**: D9
      **Dependencies**: 3.6
- [ ] 3.11 Implement `WorkQueueService.reconcile_team_queue()`, `list_team_queue()`,
      `release_team_queue_claim()` in `agent-coordinator/src/work_queue.py` (M)
      **Dependencies**: 3.9, 3.10
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 3.12 Write HTTP tests for the three routes: success schemas, 401/403/404/422, the
      409 conflict Problem carrying the stored head (M)
      **Spec scenarios**: agent-coordinator / "A compare-and-swap failure is a Problem over HTTP"
      **Contracts**: contracts/openapi/work-queue.team-queue.yaml
      **Dependencies**: 3.11, 1.7
- [ ] 3.13 Implement the routes in `agent-coordinator/src/coordination_api.py` (S)
      **Dependencies**: 3.12
- [ ] 3.14 Write MCP parity tests: direct versus HTTP-proxy results structurally equal,
      failures in the discriminated envelope (S)
      **Spec scenarios**: agent-coordinator / "Direct and proxy MCP agree"
      **Dependencies**: 3.11
- [ ] 3.15 Implement the MCP tools in `coordination_mcp.py` with their `http_proxy.py`
      mappings (S)
      **Dependencies**: 3.13, 3.14
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 3.16 Write CLI tests for `coordination-cli work team-queue reconcile|list|release` (S)
      **Spec scenarios**: agent-coordinator / "The CLI reconciles from a document file"
      **Dependencies**: 3.11
- [ ] 3.17 Implement the CLI subcommands in `coordination_cli.py` (S)
      **Dependencies**: 3.16
- [ ] 3.18 Add the advisory claim-latency benchmark (500 entries, p95 delta against the
      pre-change function, reported but non-blocking) (S)
      **Design decisions**: D10
      **Dependencies**: 3.7
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 4: Skills (`wp-skills`)

- [ ] 4.1 Write `skills/tests/coordination-bridge/test_team_queue_helpers.py`: each helper
      maps to its route, never raises on transport failure, returns the bounded reason,
      refuses a document with a null source commit before any call (S)
      **Contracts**: contracts/openapi/work-queue.team-queue.yaml
      **Design decisions**: D11
      **Dependencies**: 1.7
- [ ] 4.2 Implement `try_reconcile_team_queue`, `try_list_team_queue`,
      `try_claim_team_queue_entry`, `try_release_team_queue_claim` in
      `skills/coordination-bridge/scripts/coordination_bridge.py` (M)
      **Dependencies**: 4.1
- [ ] 4.3 Extend `test_work_queue_projection_invariant.py`: `entry_key`, `roadmap_id`,
      `item_id`, `task_id` are exempt locators; two mutation cases prove a read of
      `state` or `rank` off a claim result still fails (S)
      **Spec scenarios**: supervise / "Team mode draws from one queue across roadmaps" (locator rule)
      **Design decisions**: D11
      **Dependencies**: none
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 4.4 Write queue-mode tests for publication in
      `skills/tests/supervise/test_execution_queue_mode.py`: reconcile precedes claiming,
      publication follows a commit, transport failure reports `Degraded: team-queue`
      with no fallback, solo mode imports no team-queue helper, `--from-queue` opts in (M)
      **Spec scenarios**: supervise / "Canonical transitions are published after commit", "An unreachable coordinator stops queue mode", "Solo mode is unchanged", "Solo mode opts in explicitly"
      **Design decisions**: D4, D11, D13
      **Dependencies**: 4.2
- [ ] 4.5 Implement queue-mode detection plus the commit-then-publish step in
      `skills/supervise/scripts/execution.py` (M)
      **Dependencies**: 4.4, 2.10
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 4.6 Write queue-mode tests for claiming: the prepared item is the claimed entry's,
      a not-ready entry is released, an unapproved roadmap is released without `prepare`,
      the attempt carries `queue_claim` (M)
      **Spec scenarios**: supervise / "Team mode draws from one queue across roadmaps", "A claim that is not ready in git is released", "An unapproved roadmap is never prepared from a claim"
      **Contracts**: contracts/schemas/delegated-dispatch-attempt.queue-claim.schema.json
      **Design decisions**: D11
      **Dependencies**: 4.5, 2.14
- [ ] 4.7 Implement the claim, re-derive, gate-check, `prepare` step, passing
      `only_item_ids` / `queue_claim` through `ExecutionAdapter.prepare` (M)
      **Dependencies**: 4.6
- [ ] 4.8 Write the own-claim resume test: a claimed entry with no bound attempt is
      resumed before any new claim (S)
      **Spec scenarios**: supervise / "Own claims are resumed before new claims"
      **Design decisions**: D10
      **Dependencies**: 4.7
- [ ] 4.9 Implement own-claim resume at the start of the claim loop (S)
      **Dependencies**: 4.8
- [ ] 4.10 Update the `execute` verb in `skills/supervise/SKILL.md` for queue mode
      (activation, steps, degraded behavior, `--from-queue`) (S)
      **Dependencies**: 4.9
- [ ] 4.11 Update `skills/autopilot-roadmap/SKILL.md`: team-mode publication, the claim
      loop, the note that another roadmap's item may be claimed first (S)
      **Dependencies**: 4.9
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 5: Simulation (`wp-simulation`)

- [ ] 5.1 Write `skills/tests/multiplayer-simulation/test_queue_reference.py` executing
      every case of the promoted conformance fixture against the in-memory reference (S)
      **Spec scenarios**: multiplayer-simulation / "Reference and coordinator share one conformance fixture"
      **Contracts**: contracts/fixtures/team-queue-conformance.json
      **Design decisions**: D12
      **Dependencies**: 1.6
- [ ] 5.2 Implement the in-memory reconcile/claim reference under
      `skills/tests/multiplayer-simulation/mpsim/` (M)
      **Dependencies**: 5.1
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 5.3 Write `test_shared_queue_scenarios.py`: attribution, claim order under two
      policies with an unaffiliated claimer, rebuild equivalence, serial-group exclusion,
      the single-principal control, the pinned-expectation comment rule (M)
      **Spec scenarios**: multiplayer-simulation / "Two principals share one attributed queue", "Claim order follows the policy and ignores the claimer's principal", "A rebuilt queue is equivalent", "A serial group never runs concurrently", "The single-principal control makes no queue call"
      **Design decisions**: D12, D13
      **Dependencies**: 5.2, 2.10
- [ ] 5.4 Implement `mpsim/scenarios/shared_queue.py` with its
      `evaluation/scenarios/shared_queue.yaml` pack entry (M)
      **Dependencies**: 5.3
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 6: Documentation (`wp-docs`)

- [ ] 6.1 Add the team-queue projection to `docs/guides/work-queue-truth-projection.md`:
      artifacts, direction of truth, commit-then-publish, claim lifecycle, rebuild (S)
      **Design decisions**: D4, D5, D8
      **Dependencies**: none
- [ ] 6.2 Register `openspec/queue-policy.yaml` in `docs/guides/state-artifacts.md` with
      writer, authority, missing/stale behavior; keep its guard test green (S)
      **Design decisions**: D6
      **Dependencies**: none
- [ ] 6.3 Update the `supervise` / `autopilot-roadmap` team-mode cells of
      `docs/guides/multiplayer-collaboration.md`; keep its guard test green (XS)
      **Dependencies**: none
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 7: Integration (`wp-integration`)

- [ ] 7.1 Merge the package worktrees into the feature branch, resolving nothing by hand
      that a package owns (S)
      **Dependencies**: 1.7, 2.15, 3.18, 4.11, 5.4, 6.3
- [ ] 7.2 Write the end-to-end rebuild test: real projector output from a two-principal
      fixture repository reconciled into PostgreSQL, rows deleted, reconciled again,
      listings equal; then claim order equals projected rank (M)
      **Spec scenarios**: agent-coordinator / "Deleting rows and replaying rebuilds the same entries"; roadmap-orchestration / "Two principals' roadmaps project into one attributed set"
      **Contracts**: contracts/schemas/team-queue-projection.schema.json, contracts/openapi/work-queue.team-queue.yaml
      **Design decisions**: D2, D5, D8, D10
      **Dependencies**: 7.1
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 7.3 Run the unmodified pre-existing suites named in design D13, the full
      `agent-coordinator` suite, the full `skills` suite; record results (S)
      **Dependencies**: 7.2
- [ ] 7.4 Run `openspec validate team-work-queue --strict`, the work-package validator,
      the architecture parallel-zone check; fix findings (S)
      **Dependencies**: 7.3
- [ ] Checkpoint: run tests, review diff, verify scope
