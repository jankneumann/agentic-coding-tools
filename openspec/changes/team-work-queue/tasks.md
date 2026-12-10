# Tasks: team-work-queue

> Change ID: `team-work-queue` · Roadmap item `multiplayer-collaboration/ri-08`

Sizes follow the plan-feature sizing table. TDD ordering: every test task precedes the
implementation task it verifies, and that task depends on it. Spec scenario references name
`<capability> / "<scenario>"` in `specs/`; design decisions reference `design.md`. No task
is XL. One task is L (3.6) and is kept whole for the reason recorded in `design.md` under
"Task sizing notes".

Revision 2 (Jan's answer to Q1, design D14) added the work tracker port: tasks 1.8 to
1.10, 4.4, 4.5, 4.7, 6.4, 7.3 and Phase 8. Phase 4 and Phase 7 were renumbered where
tasks were inserted. Phase 8 is numbered last so that no other id moved; it runs beside
Phases 2 and 3 and before Phase 4, as its dependencies say.

Revision 3 (two review findings, design D15 and D16) added tasks 2.16, 2.17, 3.19 to
3.22, 7.6, 8.5 and 8.6 at the end of their phases, so no existing id moved; their
dependencies, not their position, say when they run. It also changed the text of 1.6,
1.8, 3.7, 4.1, 4.4, 4.6, 4.8, 4.13, 5.2, 6.1, 6.4, 7.1, 7.4, 8.1 and 8.2. Tests locate this change's files with `change_dir()`, never a literal
`openspec/changes/team-work-queue/` path.

Revision 4 (Jan's choice, design D15: refuse only regressions of the published queue,
no git ancestry) added tasks 2.18, 2.19 and 3.23 to 3.26 at the end of their phases, so
no existing id moved. It rewrote 2.16, 2.17 and 7.6 and changed the text of 1.6, 1.8,
3.5, 3.12, 4.1, 4.2, 4.4, 4.5, 4.6, 4.8, 4.13, 4.14, 5.2, 6.1, 8.1, 8.5 and 8.6, plus
the dependencies of 4.8 and 7.1.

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
      carrying a valid `queue_claim` validates, one with a non-UUID claim reference plus a
      `tracker` id validates, a malformed one is rejected, every existing attempt fixture
      still validates (S)
      **Spec scenarios**: roadmap-orchestration / "Unrestricted preparation is unchanged", "A claim from another tracker is recorded" (schema half)
      **Contracts**: contracts/schemas/delegated-dispatch-attempt.queue-claim.schema.json
      **Design decisions**: D11
      **Dependencies**: none
- [ ] 1.5 Merge the `queue_claim` property into
      `openspec/contracts/roadmap-orchestration/schemas/delegated-dispatch-attempt.schema.json`,
      mirroring it to the installed copy (S)
      **Dependencies**: 1.4
- [ ] 1.6 Extend the conformance fixture with the cases its `description` names
      (terminal-row reactivation, a completed row whose document state is failed, a
      terminal row absent from the document followed by a `read_head` that no longer
      lists it, `in_flight` over a pending row, own-claim release, reserved task type, a
      `list_claimable` case whose serial group has an `in_flight` member), then promote
      it to `openspec/contracts/agent-coordinator/fixtures/` (M)
      **Contracts**: contracts/fixtures/team-queue-conformance.json
      **Design decisions**: D5, D8, D12, D15, D16
      **Dependencies**: 1.1
- [ ] 1.7 Merge `contracts/openapi/work-queue.team-queue.yaml` into
      `openspec/contracts/agent-coordinator/openapi/work-queue.yaml` (version 2.2.0), each
      operation carrying its `x-traceability` block (S)
      **Contracts**: contracts/openapi/work-queue.team-queue.yaml
      **Dependencies**: none
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 1.8 Write `skills/tests/roadmap-runtime/test_work_tracker_contract.py`: the promoted
      stub is byte-identical to the draft under this change's `contracts/interfaces/`, it
      parses, `WorkTracker` declares exactly `tracker_id`, `head`, `publish`, `ready`,
      `claim`, `claims_of`, `release`, `publish` takes a keyword-only `base`,
      `TrackerHead` declares exactly `token` plus `entry_states`, the docstring lists
      rules R1 to R9 (S)
      **Spec scenarios**: roadmap-orchestration / "A claim carries locators only" (declared fields half)
      **Contracts**: contracts/interfaces/work_tracker.pyi
      **Design decisions**: D14
      **Dependencies**: none
- [ ] 1.9 Promote `work_tracker.pyi` to
      `openspec/contracts/roadmap-orchestration/interfaces/` (XS)
      **Contracts**: contracts/interfaces/work_tracker.pyi
      **Dependencies**: 1.8
- [ ] 1.10 Register the `interfaces/` sub-path with its `work_tracker.pyi` row in
      `openspec/contracts/README.md` (XS)
      **Dependencies**: 1.9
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
      item prepares nothing, a claim with a non-UUID reference plus a tracker id is
      recorded as given, an unrestricted call writes no `queue_claim` (S)
      **Spec scenarios**: roadmap-orchestration / "A claimed entry prepares exactly its item", "A restricted item that is not ready is not dispatched", "A claim from another tracker is recorded", "Unrestricted preparation is unchanged"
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
- [ ] 2.16 Write `skills/tests/roadmap-runtime/test_team_queue_publication_base.py` over a
      fixture repository with two branches that both contain the canonical tip:
      `--for-publish` with no base option fails with `publication_base_required`, a
      malformed base file fails with `publication_base_invalid`, base states the
      projection does not undo project, a terminal base entry that is non-terminal in
      the projection is refused as `reactivated`, a completed base entry that is failed
      in the projection is refused as `completion_reverted`, the refusal is
      `projection_regresses_published_queue` with the sorted `regressions` list, no
      document is emitted on refusal, failed to completed passes, the tip of a
      squash-merged branch passes against states published from the unmerged branch
      commit (the same after a rebase merge, the same with that commit pruned), output
      is byte-identical with `--no-base` versus passing base states, an AST check
      finds no `merge-base` or other ancestry call in the check (M)
      **Spec scenarios**: roadmap-orchestration / "A projection that undoes nothing may be published", "A squash-merged publisher's successor publishes without a flag", "A regression is refused and names the items", "Publication without a declared base is refused", "The publication base does not change the document"
      **Design decisions**: D4, D15
      **Dependencies**: 1.2
- [ ] 2.17 Implement the publication base options of `team_queue.py project`
      (`--base-states`, `--no-base`) with `team_queue.regressions()` for the two
      terminal-state kinds, listing their failure codes in
      `skills/roadmap-runtime/SKILL.md` (S)
      **Dependencies**: 2.16, 2.10, 2.15
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 2.18 Write `skills/tests/roadmap-runtime/test_team_queue_regression_allowance.py`:
      a base entry whose roadmap or item the commit lacks is refused as `removed`, so is
      one the commit shows as `candidate`, an entry whose item carries `blocked`,
      `replan_required`, `skipped`, `superseded` or a supersession edge is removed
      without refusal, so are terminal entries of a roadmap archived at `HEAD` with a
      matching checkpoint record (a mismatching record is refused), the archive is read
      from `HEAD` when the working tree differs, `--allow-regression <entry_key>` lifts
      the refusal for the entry it names only, an allowance naming a non-regressing
      entry fails with `regression_allowance_unused`, the document is byte-identical
      with or without an allowance (M)
      **Spec scenarios**: roadmap-orchestration / "An entry the checkout does not know cannot be removed", "A removal the commit accounts for is not a regression", "An allowance covers only the entry it names", "The publication base does not change the document" (allowance half)
      **Design decisions**: D2, D15
      **Dependencies**: 2.17
- [ ] 2.19 Implement the `removed` kind with its two accounting rules plus the
      `--allow-regression` option in `team_queue.py`, documenting the option as
      operator-only in `skills/roadmap-runtime/SKILL.md` (S)
      **Dependencies**: 2.18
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
      **Spec scenarios**: agent-coordinator / "First publication creates attributed entries", "Deleting rows and replaying rebuilds the same entries", "A stale base is rejected", "A regressed source commit is rejected" (with the case that the same commit is accepted when the expected head matches), "Removed items are cancelled", "Terminal state comes from the document", "A held entry releases its claim", "A live claim is not released by time"
      **Contracts**: contracts/fixtures/team-queue-conformance.json, contracts/schemas/team-queue-projection.schema.json
      **Design decisions**: D5, D8
      **Dependencies**: 3.2, 1.6
- [ ] 3.6 Implement `reconcile_team_queue` in the migration: queue-wide advisory lock, head
      compare-and-swap with history, the convergence table of design D8 (L)
      **Dependencies**: 3.5
- [ ] 3.7 Implement the `claim_task` revision over one claimability SQL function (the
      single definition the claimable listing reuses in 3.20): entry join, state filter,
      serial-group exclusion under the claim advisory lock, rank ordering (M)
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
- [ ] 3.12 Write HTTP tests for the reconcile, list, release routes: success schemas,
      401/403/404/422, the 409 conflict Problem carrying the stored head (M)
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
- [ ] 3.19 Write `agent-coordinator/tests/integration/test_team_queue_claimable.py`: the
      promoted fixture's `list_claimable` cases, a `ready` peer of a claimed entry is
      omitted, a `ready` peer of an `in_flight` entry is omitted, a property test that
      the claimable listing equals the drained claim sequence over generated entry sets
      while changing no row, the filter combined with `state`, `owner` or `claimed_by`
      is refused, the migration holds one definition of the serial-group predicate (M)
      **Spec scenarios**: agent-coordinator / "A serial-group peer of a claimed entry is not listed as claimable", "A serial-group peer of an in-flight entry is not listed as claimable", "The claimable listing equals the claim sequence", "The claimable filter excludes other filters"
      **Contracts**: contracts/fixtures/team-queue-conformance.json (list_claimable cases), contracts/openapi/work-queue.team-queue.yaml
      **Design decisions**: D10, D16
      **Dependencies**: 3.7, 3.11, 1.6
- [ ] 3.20 Implement the claimable filter of `list_team_queue()` in the migration's
      listing query plus `agent-coordinator/src/work_queue.py`, calling the claimability
      function of 3.7 with the one-per-serial-group rule (S)
      **Dependencies**: 3.19
- [ ] 3.21 Write `agent-coordinator/tests/test_team_queue_claimable_transports.py`: HTTP,
      direct MCP, HTTP-proxy MCP, `coordination-cli` return the same claimable entry
      keys in the same order for one queue with a claimed serial-group peer; HTTP
      answers the forbidden filter combination with a 422 Problem (S)
      **Spec scenarios**: agent-coordinator / "The claimable listing agrees across transports"
      **Contracts**: contracts/openapi/work-queue.team-queue.yaml
      **Design decisions**: D16
      **Dependencies**: 3.20, 3.13, 3.15, 3.17
- [ ] 3.22 Add the `claimable` parameter to the list route, the MCP tool with its proxy
      mapping, the CLI `list` subcommand (S)
      **Dependencies**: 3.21
- [ ] Checkpoint: run tests, review diff, verify scope

- [ ] 3.23 Write `agent-coordinator/tests/integration/test_team_queue_head_snapshot.py`:
      the promoted fixture's `read_head` cases, the snapshot returns the stored head
      with one state per entry (terminal entries included, a claimed `ready` entry reads
      `ready`), 600 entries come back untruncated, no head gives a null head with empty
      states, an entry a later reconcile removed is gone, a completed row whose document
      state is failed converges to failed, the read changes no row, head plus states come
      from one statement (M)
      **Spec scenarios**: agent-coordinator / "The snapshot lists every entry state with its head", "The snapshot is not truncated", "An empty queue has no head and no states", "A removed entry leaves the snapshot"
      **Contracts**: contracts/fixtures/team-queue-conformance.json (read_head cases), contracts/openapi/work-queue.team-queue.yaml
      **Design decisions**: D5, D8, D15
      **Dependencies**: 3.6, 3.11, 1.6
- [ ] 3.24 Implement the head-snapshot SQL function in the migration with
      `WorkQueueService.read_team_queue_head()` in `agent-coordinator/src/work_queue.py` (S)
      **Dependencies**: 3.23
- [ ] 3.25 Write `agent-coordinator/tests/test_team_queue_head_transports.py`: HTTP,
      direct MCP, HTTP-proxy MCP, `coordination-cli` return the same head digest with
      the same entry states for one queue; the HTTP success matches
      `TeamQueueHeadSnapshot`; a missing key is a 401 Problem (S)
      **Spec scenarios**: agent-coordinator / "The head snapshot agrees across transports"
      **Contracts**: contracts/openapi/work-queue.team-queue.yaml
      **Design decisions**: D5, D9
      **Dependencies**: 3.24, 3.13, 3.15, 3.17
- [ ] 3.26 Add the `GET /work/team-queue/head` route, the MCP tool with its proxy
      mapping, the CLI `head` subcommand (S)
      **Dependencies**: 3.25
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 4: Skills (`wp-skills`)

- [ ] 4.1 Write `skills/tests/coordination-bridge/test_team_queue_helpers.py`: each helper
      maps to its route, never raises on transport failure, returns the bounded reason,
      refuses a document with a null source commit before any call,
      `try_list_team_queue` passes `claimable` through as the query parameter,
      `try_read_team_queue_head` returns the head with its entry states (S)
      **Contracts**: contracts/openapi/work-queue.team-queue.yaml
      **Design decisions**: D11
      **Dependencies**: 1.7
- [ ] 4.2 Implement `try_reconcile_team_queue`, `try_list_team_queue`,
      `try_read_team_queue_head`, `try_claim_team_queue_entry`,
      `try_release_team_queue_claim` in
      `skills/coordination-bridge/scripts/coordination_bridge.py` (M)
      **Dependencies**: 4.1
- [ ] 4.3 Extend `test_work_queue_projection_invariant.py`: `entry_key`, `roadmap_id`,
      `item_id`, `task_id`, `claim_ref` are exempt locators; two mutation cases prove a
      read of `state` or `rank` off a claim result still fails (S)
      **Spec scenarios**: supervise / "Team mode draws from one queue across roadmaps" (locator rule)
      **Design decisions**: D11
      **Dependencies**: none
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 4.4 Write `skills/tests/coordination-bridge/test_team_queue_tracker.py` over stubbed
      bridge helpers: `resolve()` returns the adapter by default, `head` makes one
      head-snapshot call, returning the stored digest as token plus the snapshot's entry
      states unchanged (nothing when there is no head), `publish` sends the passed
      base's token as the expected head while making no listing or head-snapshot call,
      a base that is no longer the head is sent unchanged, `stale_projection_base`
      becomes `stale_base` with no retry, a helper transport failure raises
      `TrackerUnavailable` from each of the six methods, `claim_ref` is the row id,
      `ready` requests the claimable listing with only a limit, returning its entries
      in the order received (M)
      **Spec scenarios**: coordination-bridge / "The coordinator adapter is the default tracker", "The head carries the coordinator's entry states", "Publication sends the caller's base", "A base that is no longer the head is not replaced", "A refused base is reported for one retry", "A transport failure is raised as tracker unavailable", "Readiness lookahead uses the coordinator's claimable listing"
      **Contracts**: contracts/interfaces/work_tracker.pyi, contracts/openapi/work-queue.team-queue.yaml
      **Design decisions**: D14, D15, D16
      **Dependencies**: 4.2, 8.2
- [ ] 4.5 Implement `CoordinatorQueueTracker` in
      `skills/coordination-bridge/scripts/team_queue_tracker.py` over the five bridge
      helpers (S)
      **Dependencies**: 4.4
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 4.6 Write queue-mode tests for publication in
      `skills/tests/supervise/test_execution_queue_mode.py`, against an injected tracker:
      publish precedes claiming, publication follows a commit, each publication calls
      `head` before the projector then passes that head's entry states to the projector
      plus the same head to `publish`, `stale_base` leads to one fetch, a new `head`
      read, one re-derive plus republish with no third try, a projector refusal
      (`projection_regresses_published_queue`) reports `Degraded: team-queue` with the
      refused entries, with no `publish` call or retry, leaving a completed entry
      completed, `execution.py` never names `--allow-regression`, `TrackerUnavailable`
      reports `Degraded: team-queue` with
      no fallback, solo mode imports neither port nor adapter, `--from-queue` opts in (M)
      **Spec scenarios**: supervise / "Canonical transitions are published after commit", "The publication base is read before the projection is derived", "A stale projection cannot overwrite a newer publisher's head", "A head that moved during derivation is re-read once", "An unreachable coordinator stops queue mode", "Solo mode is unchanged", "Solo mode opts in explicitly"
      **Design decisions**: D4, D11, D13, D14, D15
      **Dependencies**: 4.5, 8.4, 8.6
- [ ] 4.7 Write `skills/tests/supervise/test_execution_tracker_substitution.py`: a full
      queue-mode cycle with `ReferenceTracker` injected prepares the same items in the same
      order as with `CoordinatorQueueTracker` over stubbed helpers, attempts record the
      substituted tracker's id with its non-UUID claim reference, no coordinator
      team-queue call is made, an AST check finds no bridge team-queue helper or route
      name in `execution.py` or `orchestrator.py` (M)
      **Spec scenarios**: roadmap-orchestration / "A second implementation is substituted without changing queue code", "Queue code reaches the tracker only through the port"; supervise / "Queue mode runs unchanged against a substituted tracker"
      **Contracts**: contracts/interfaces/work_tracker.pyi
      **Design decisions**: D11, D14
      **Dependencies**: 4.5, 8.4, 8.6
- [ ] 4.8 Implement queue-mode detection plus the commit-then-publish step in
      `skills/supervise/scripts/execution.py` as the publication routine of design D15
      (`head`, project against that head's entry states, `publish` with it, one retry
      on `stale_base` only), taking the
      tracker by injection with `work_tracker.resolve()` as the fallback (M)
      **Dependencies**: 4.6, 4.7, 2.10, 2.19
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 4.9 Write queue-mode tests for claiming, against an injected tracker: the prepared
      item is the claimed entry's, a not-ready entry is released, an unapproved roadmap is
      released without `prepare`, the attempt carries `queue_claim` (M)
      **Spec scenarios**: supervise / "Team mode draws from one queue across roadmaps", "A claim that is not ready in git is released", "An unapproved roadmap is never prepared from a claim"
      **Contracts**: contracts/schemas/delegated-dispatch-attempt.queue-claim.schema.json
      **Design decisions**: D11
      **Dependencies**: 4.8, 2.14
- [ ] 4.10 Implement the claim, re-derive, gate-check, `prepare` step through the tracker,
      passing `only_item_ids` / `queue_claim` through `ExecutionAdapter.prepare` (M)
      **Dependencies**: 4.9
- [ ] 4.11 Write the own-claim resume test: a claim from `claims_of` with no bound attempt
      is resumed before any new claim (S)
      **Spec scenarios**: supervise / "Own claims are resumed before new claims"
      **Design decisions**: D10
      **Dependencies**: 4.10
- [ ] 4.12 Implement own-claim resume at the start of the claim loop (S)
      **Dependencies**: 4.11
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 4.13 Update the `execute` verb in `skills/supervise/SKILL.md` for queue mode
      (activation, steps, the publication routine with its refusal
      `projection_regresses_published_queue`, degraded behavior, `--from-queue`, the
      tracker it uses, `--allow-regression` as an operator-only projector option the
      skill never passes, the operator's reopen procedure) (S)
      **Dependencies**: 4.12
- [ ] 4.14 Update `skills/autopilot-roadmap/SKILL.md`: team-mode publication, the claim
      loop, the note that another roadmap's item may be claimed first, the note that
      the skill never passes `--allow-regression` (S)
      **Dependencies**: 4.12
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 5: Simulation (`wp-simulation`)

- [ ] 5.1 Write `skills/tests/multiplayer-simulation/test_queue_reference.py` executing
      every case of the promoted conformance fixture against the in-memory reference (S)
      **Spec scenarios**: multiplayer-simulation / "Reference and coordinator share one conformance fixture"
      **Contracts**: contracts/fixtures/team-queue-conformance.json
      **Design decisions**: D12
      **Dependencies**: 1.6
- [ ] 5.2 Implement the in-memory reconcile/claim reference, with the fixture's
      `list_claimable` plus `read_head` operations, under `skills/tests/multiplayer-simulation/mpsim/` (M)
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
      artifacts, direction of truth, commit-then-publish, the publication base with the
      regression check (what counts as a regression, why squash or rebase merges pass,
      what the check does not catch, the operator's `--allow-regression` procedure),
      claim lifecycle, rebuild (S)
      **Design decisions**: D4, D5, D8, D15
      **Dependencies**: none
- [ ] 6.2 Register `openspec/queue-policy.yaml` in `docs/guides/state-artifacts.md` with
      writer, authority, missing/stale behavior; keep its guard test green (S)
      **Design decisions**: D6
      **Dependencies**: none
- [ ] 6.3 Update the `supervise` / `autopilot-roadmap` team-mode cells of
      `docs/guides/multiplayer-collaboration.md`; keep its guard test green (XS)
      **Dependencies**: none
- [ ] 6.4 Add a "Work tracker port" section to
      `docs/guides/work-queue-truth-projection.md`: the six methods, rules R1 to R9, the
      shipped adapter, the steps to add a tracker, the shape changes the port does not
      absorb (S)
      **Contracts**: contracts/interfaces/work_tracker.pyi
      **Design decisions**: D14, D15, D16
      **Dependencies**: 6.1
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 7: Integration (`wp-integration`)

- [ ] 7.1 Merge the package worktrees into the feature branch, resolving nothing by hand
      that a package owns (S)
      **Dependencies**: 1.10, 2.19, 3.26, 4.14, 5.4, 6.4, 8.6
- [ ] 7.2 Write the end-to-end rebuild test: real projector output from a two-principal
      fixture repository reconciled into PostgreSQL, rows deleted, reconciled again,
      listings equal; then claim order equals projected rank (M)
      **Spec scenarios**: agent-coordinator / "Deleting rows and replaying rebuilds the same entries"; roadmap-orchestration / "Two principals' roadmaps project into one attributed set"
      **Contracts**: contracts/schemas/team-queue-projection.schema.json, contracts/openapi/work-queue.team-queue.yaml
      **Design decisions**: D2, D5, D8, D10
      **Dependencies**: 7.1
- [ ] 7.3 Write `agent-coordinator/tests/e2e/test_team_queue_tracker_conformance.py`: the
      port's conformance cases run against `CoordinatorQueueTracker` bound to the
      PostgreSQL-backed coordinator; fix any adapter finding in its owning files (M)
      **Spec scenarios**: coordination-bridge / "The adapter passes conformance against the coordinator"; roadmap-orchestration / "Every tracker passes one conformance suite"
      **Contracts**: contracts/interfaces/work_tracker.pyi
      **Design decisions**: D14
      **Dependencies**: 7.1
- [ ] 7.6 Write `agent-coordinator/tests/e2e/test_team_queue_two_publishers.py`: a fixture
      repository with two branches that both contain the canonical tip, the first
      publishes an item completed through `CoordinatorQueueTracker`, the second runs the
      real publication routine from a checkout where the item is ready; it is refused
      with `projection_regresses_published_queue` naming the item, the listing still
      shows the item completed, a `roadmap_item` claim does not return it; after the
      first branch is squash-merged, a publication from the canonical tip is accepted
      with no option; an operator reopen published with `--allow-regression` through
      the CLI makes the item claimable again, leaving an audit record (M)
      **Spec scenarios**: supervise / "A stale projection cannot overwrite a newer publisher's head", "A supervisor on the merged result publishes whatever the merge method"; roadmap-orchestration / "A regression is refused and names the items", "A squash-merged publisher's successor publishes without a flag", "An operator-allowed reopen is accepted and audited", "Publication is conditional on the base read before derivation"
      **Contracts**: contracts/interfaces/work_tracker.pyi, contracts/openapi/work-queue.team-queue.yaml
      **Design decisions**: D5, D8, D9, D15
      **Dependencies**: 7.1
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 7.4 Run the unmodified pre-existing suites named in design D13, the full
      `agent-coordinator` suite, the full `skills` suite; record results (S)
      **Dependencies**: 7.2, 7.3, 7.6
- [ ] 7.5 Run `openspec validate team-work-queue --strict`, the work-package validator,
      the architecture parallel-zone check; fix findings (S)
      **Dependencies**: 7.4
- [ ] Checkpoint: run tests, review diff, verify scope

## Phase 8: Work tracker port (`wp-tracker-port`)

Runs beside Phases 2 and 3; Phase 4 depends on it.

- [ ] 8.1 Write `skills/tests/roadmap-runtime/test_work_tracker_port.py`: the module's
      names plus signatures equal the promoted stub's (`head`, the keyword-only `base` of
      `publish` included), `ReadyEntry` / `ClaimedEntry` are frozen with only the declared
      locator fields, `TrackerHead` is frozen with `token` plus `entry_states`, `queue_claim()` validates against the
      attempt schema with a non-UUID reference, `resolve()` builds a table row lazily,
      an unknown id raises `unknown_work_tracker` with no fallback, a fresh interpreter
      that imports the module has loaded no bridge or adapter module (S)
      **Spec scenarios**: roadmap-orchestration / "A claim carries locators only", "An unknown tracker fails closed", "Importing the port loads no adapter", "Adding a tracker touches only the adapter and the tracker table"
      **Contracts**: contracts/interfaces/work_tracker.pyi, contracts/schemas/delegated-dispatch-attempt.queue-claim.schema.json
      **Design decisions**: D14
      **Dependencies**: 1.5, 1.9
- [ ] 8.2 Implement `skills/roadmap-runtime/scripts/work_tracker.py`: the `WorkTracker`
      protocol with `head` and the `base` parameter of `publish`, its value types
      (`TrackerHead` included), `TrackerUnavailable`, the tracker table with `resolve()` (S)
      **Dependencies**: 8.1
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 8.3 Write `skills/tests/roadmap-runtime/test_work_tracker_conformance.py`: every
      conformance case passes for `ReferenceTracker`; deliberately broken trackers (claims
      out of rank order, claims a non-ready entry, lets a claim lapse, returns an empty
      list when unreachable, `ready` that claims) each fail the case naming their rule (M)
      **Spec scenarios**: roadmap-orchestration / "Every tracker passes one conformance suite", "A tracker that orders work itself fails conformance", "Tracker unavailability is one bounded error", "Readiness lookahead claims nothing"
      **Contracts**: contracts/interfaces/work_tracker.pyi, contracts/schemas/team-queue-projection.schema.json
      **Design decisions**: D14
      **Dependencies**: 8.2, 1.2
- [ ] 8.4 Implement `skills/roadmap-runtime/scripts/work_tracker_conformance.py`: one case
      function per rule R1 to R8 over a tracker factory, with the in-memory
      `ReferenceTracker` they are written against (M)
      **Dependencies**: 8.3
- [ ] Checkpoint: run tests, review diff, verify scope
- [ ] 8.5 Extend `skills/tests/roadmap-runtime/test_work_tracker_conformance.py` for R9
      plus the tightened R6: a publish against a base that is no longer the head is
      refused with `stale_base` leaving the entries unchanged, `head` is empty before the
      first publish then maps every entry of the accepted document to its published
      state, `ready` omits a
      `ready` peer of a claimed entry plus a `ready` peer of an `in_flight` entry,
      `ready(limit=n)` equals the next n claims with one entry per serial group; broken
      trackers (`publish` that compares a head it reads itself, `ready` that returns
      every `ready` entry) fail the case naming R9 or R6 (M)
      **Spec scenarios**: roadmap-orchestration / "Publication is conditional on the base read before derivation", "The published head lists the published entry states", "Readiness lookahead omits a serial-group peer of live work", "Readiness lookahead equals the claim sequence", "A tracker that ignores the caller's base fails conformance"
      **Contracts**: contracts/interfaces/work_tracker.pyi
      **Design decisions**: D14, D15, D16
      **Dependencies**: 8.4
- [ ] 8.6 Implement the conformance cases for R9 plus the tightened R6 in
      `work_tracker_conformance.py`, with base comparison, head entry states,
      claim-sequence lookahead in `ReferenceTracker` (S)
      **Dependencies**: 8.5
- [ ] Checkpoint: run tests, review diff, verify scope
