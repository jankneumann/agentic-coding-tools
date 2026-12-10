# Tasks — add-effects-journal-core-with-replay-policies

> Change ID: `add-effects-journal-core-with-replay-policies` · Roadmap item `durable-execution/ri-01`

**Conventions**

Sizing and ordering:
- Sizes follow the plan-feature table (XS/S/M). No task is L or XL.
- Tasks are TDD-first: each test task precedes the implementation task it verifies, and the
  implementation task depends on it.
- A `Checkpoint` line follows every 2–3 implementation tasks.

References:
- Spec scenarios are cited as `effects-journal / "<scenario name>"`.
- Design decisions are cited by D-number from `design.md`.
- Contracts are cited by path under `contracts/`.

Tests:
- Module tests live in `skills/tests/shared/`. Run from `skills/` with
  `uv run pytest tests/shared -k effects_journal -q`.
- No test may pin `openspec/changes/<id>/`. Use `change_dir()` from `openspec_paths`.
- Tests that need a journal use `tmp_path`; none writes under the real `openspec/changes/`.

Packages: `wp-contracts` (1), `wp-journal-core` (2–8), `wp-park-hook` (9), `wp-docs` (10),
`wp-integration` (11).

## 1. Schema promotion (wp-contracts)

- [x] 1.1 Write the schema drift test (S)
  **Spec scenarios**: effects-journal / "Schema copies stay identical"
  **Contracts**: contracts/schemas/effects-journal-entry.schema.json
  **Design decisions**: D11
  **Dependencies**: None
  **Files**: `skills/tests/shared/test_effects_journal_schema_copies.py`
  - Asserts the canonical copy and the change-local draft (found with `change_dir()`) are
    byte-identical while the change directory exists, that the schema is valid Draft
    2020-12, and that every object node sets `additionalProperties: false` or `propertyNames`.

- [x] 1.2 Promote the draft schema to `openspec/schemas/effects-journal-entry.schema.json` (XS)
  **Dependencies**: 1.1
  **Files**: `openspec/schemas/effects-journal-entry.schema.json`

- [x] 1.3 Add the shared fixture corpus for schema conformance (S)
  **Spec scenarios**: effects-journal / "Validator and schema agree on invalid fixtures"
  **Contracts**: contracts/schemas/effects-journal-entry.schema.json
  **Design decisions**: D11
  **Dependencies**: 1.2
  **Files**: `skills/tests/shared/fixtures/effects_journal/valid/*.json`,
  `skills/tests/shared/fixtures/effects_journal/invalid/*.json`,
  `skills/tests/shared/test_effects_journal_schema_corpus.py`
  - One valid fixture per event type (plus the operator-resolution variants) and at least
    ten structurally invalid fixtures. The test validates the corpus against the schema only;
    task 3.1 reuses the same corpus against the module validator.

- [x] Checkpoint A: run `uv run pytest tests/shared/test_effects_journal_schema_copies.py tests/shared/test_effects_journal_schema_corpus.py -q`, review diff, verify scope

## 2. Identity (wp-journal-core)

- [x] 2.1 Write the identity tests: key, digest, scope (M)
  **Spec scenarios**: effects-journal / "Same inputs give the same key across runs",
  "Key path contains no wall-clock component", "Distinct payloads on one target get distinct keys",
  "Successive pushes to one ref get distinct keys", "Retry of the same effect reuses its key",
  "Floating-point payload is rejected", "Scope from loop state matches the projection key",
  "Standalone scope for skills without loop state"
  **Contracts**: contracts/api/effects_journal.pyi (`EffectScope`, `operation_digest`, `effect_key`)
  **Design decisions**: D2, D3
  **Dependencies**: None
  **Files**: `skills/tests/shared/test_effects_journal_keys.py`
  - Cross-process determinism: two subprocesses with different `TZ`, cwd and an injected
    clock print the key for the same inputs; the test compares them.
  - AST guard over `operation_digest` and `effect_key`: no reference to `time`, `datetime`,
    `uuid`, `random`, `os.getpid` or `socket`.
  - A golden key for one fixed input, so an accidental change of the canonical encoding fails.

- [x] 2.2 Implement the identity functions: `operation_digest`, `effect_key`, `EffectScope` (S)
  **Dependencies**: 2.1
  **Files**: `skills/shared/effects_journal.py`

## 3. Entries and storage (wp-journal-core)

- [x] 3.1 Write the entry validation tests (S)
  **Spec scenarios**: effects-journal / "Result stores observable identifiers",
  "Multi-line result value is rejected", "Oversized entry is rejected",
  "Credential-bearing URL is rejected", "Module output validates against the schema",
  "Validator and schema agree on invalid fixtures"
  **Contracts**: contracts/schemas/effects-journal-entry.schema.json
  **Design decisions**: D10, D11
  **Dependencies**: 1.3, 2.2
  **Files**: `skills/tests/shared/test_effects_journal_entries.py`

- [x] 3.2 Implement the entry builder with the standard-library validator (M)
  **Dependencies**: 3.1
  **Files**: `skills/shared/effects_journal.py`

- [x] 3.3 Write the storage tests: append, fold, corruption, size (M)
  **Spec scenarios**: effects-journal / "First effect creates the journal",
  "Absent journal reads as empty", "Earlier lines are never modified",
  "Journal opened at an explicit path", "Torn tail is skipped",
  "Invalid interior line fails closed", "Tampered identity is detected",
  "Full journal fails closed", "Completed absorbs a later conflicting event",
  "Illegal merged sequence quarantines"
  **Contracts**: contracts/schemas/effects-journal-entry.schema.json
  **Design decisions**: D1, D7, D8, D10
  **Dependencies**: 3.2
  **Files**: `skills/tests/shared/test_effects_journal_storage.py`
  - Includes the fold timing test (2000 lines; fails above 1 s) and a byte-prefix assertion
    that earlier lines are unchanged after every operation.

- [x] 3.4 Implement `EffectsJournal` storage: locked append with fsync, fold, read API (M)
  **Dependencies**: 3.3
  **Files**: `skills/shared/effects_journal.py`
  - `lookup`, `effects`, `effects_for_scope`, `unresolved`, `warnings`; `JournalCorrupt`,
    `JournalFull`; torn-tail handling.

- [x] Checkpoint B: run `uv run pytest tests/shared -k effects_journal -q`, review diff, verify scope

## 4. Lifecycle (wp-journal-core)

- [x] 4.1 Write the lifecycle tests (M)
  **Spec scenarios**: effects-journal / "Started is durable before execution",
  "Begin on a completed effect skips", "Begin on an unresolved effect requires resolution",
  "Definitive failure allows a retry", "Unknown failure stays unresolved",
  "Requested effect can be cancelled", "Cancel after start is refused",
  "Complete without start is refused", "Payload is not stored", "Live effect is not resolved"
  **Contracts**: contracts/api/effects_journal.pyi (`BeginDecision`, `request`, `begin`, `complete`, `fail`, `cancel`)
  **Design decisions**: D1, D4
  **Dependencies**: 3.4
  **Files**: `skills/tests/shared/test_effects_journal_lifecycle.py`
  - The in-flight case holds the effect lock from a helper subprocess.

- [x] 4.2 Implement the effect lock (S)
  **Dependencies**: 4.1
  **Files**: `skills/shared/effects_journal.py`
  - Sidecar lock under the per-worktree git directory, temp-directory fallback, `lock_dir` override.

- [x] 4.3 Implement `request`, `begin`, `complete`, `fail`, `cancel` (M)
  **Dependencies**: 4.2
  **Files**: `skills/shared/effects_journal.py`

## 5. Policies and resolution (wp-journal-core)

- [x] 5.1 Write the registry tests (S)
  **Spec scenarios**: effects-journal / "Unknown kind fails closed at begin",
  "Seed catalog policies", "Registering an additional kind"
  **Contracts**: contracts/api/effects_journal.pyi (`ReplayPolicy`, `EffectKindRegistry`, `DEFAULT_REGISTRY`)
  **Design decisions**: D5
  **Dependencies**: 4.3
  **Files**: `skills/tests/shared/test_effects_journal_registry.py`

- [x] 5.2 Implement `ReplayPolicy`, `EffectKindRegistry`, `DEFAULT_REGISTRY` (S)
  **Dependencies**: 5.1
  **Files**: `skills/shared/effects_journal.py`

- [x] Checkpoint C: run `uv run pytest tests/shared -k effects_journal -q`, review diff, verify scope

- [x] 5.3 Write the resolution tests (M)
  **Spec scenarios**: effects-journal / "Stricter policy wins on resolve",
  "Kind unknown at resolve time is never replayed", "Verify-then-skip re-runs when the probe finds nothing",
  "Inconclusive probe quarantines", "Replay budget exhausted", "Old-scope effects are still resolved",
  "Escalation names the effect", "Quarantined effect blocks begin", "Park hook failure keeps the quarantine"
  **Contracts**: contracts/api/effects_journal.pyi (`Resolution`, `ProbeResult`, `Escalation`, `resolve_interrupted`)
  **Design decisions**: D5, D6, D9
  **Dependencies**: 5.2
  **Files**: `skills/tests/shared/test_effects_journal_resolution.py`

- [x] 5.4 Implement `resolve_interrupted` with `Escalation` (M)
  **Dependencies**: 5.3
  **Files**: `skills/shared/effects_journal.py`

- [x] 5.5 Write the quarantine release tests (S)
  **Spec scenarios**: effects-journal / "Operator releases a quarantine as happened",
  "Operator releases a quarantine as not performed", "Release without a decider is refused"
  **Contracts**: contracts/api/effects_journal.pyi (`release_quarantine`, `blocking_escalations`)
  **Design decisions**: D9
  **Dependencies**: 5.4
  **Files**: `skills/tests/shared/test_effects_journal_release.py`

- [x] 5.6 Implement `release_quarantine` (S)
  **Dependencies**: 5.5
  **Files**: `skills/shared/effects_journal.py`

- [x] Checkpoint D: run `uv run pytest tests/shared -k effects_journal -q`, review diff, verify scope

## 6. Wrapper and fault injection (wp-journal-core)

- [x] 6.1 Write the `run_effect` unit tests (S)
  **Spec scenarios**: effects-journal / "Clean run records started then completed",
  "Second call skips", "Ambiguous exception leaves the effect unresolved",
  "Definitive non-performance is recorded", "No loop state, no hook"
  **Contracts**: contracts/api/effects_journal.pyi (`run_effect`, `EffectNotPerformed`, `EffectQuarantined`)
  **Design decisions**: D6
  **Dependencies**: 5.6
  **Files**: `skills/tests/shared/test_effects_journal_run_effect.py`

- [x] 6.2 Write the fault-injection suite (M)
  **Spec scenarios**: effects-journal / "Replayable effect is re-run once after a kill",
  "Verify-then-skip finds the existing result", "Never-replay effect is quarantined and nothing runs"
  **Contracts**: contracts/api/effects_journal.pyi (`run_effect`)
  **Design decisions**: D4, D6, D7
  **Dependencies**: 6.1
  **Files**: `skills/tests/shared/test_effects_journal_fault_injection.py`,
  `skills/tests/shared/fixtures/effects_journal/child_effect.py`
  - A child process calls `run_effect` with an execute callable that appends to a side-effect
    counter file and then `SIGKILL`s itself (kill points: after `started` before the side
    effect; after the side effect before `completed`). The parent then calls `run_effect`
    again per policy with a recording executor and probe, and asserts the counter and the
    journal tail. Matrix: 3 policies x 2 kill points.

- [x] 6.3 Implement `run_effect` (S)
  **Dependencies**: 6.2
  **Files**: `skills/shared/effects_journal.py`

## 7. Seams and guards (wp-journal-core)

- [x] 7.1 Write the guard tests: observer, stdlib imports, API conformance (M)
  **Spec scenarios**: effects-journal / "Journal works with no coordinator",
  "Observer failure does not fail the append", "Observer runs after durability",
  "Module has no coordinator dependency"
  **Contracts**: contracts/api/effects_journal.pyi (whole file)
  **Design decisions**: D12
  **Dependencies**: 6.3
  **Files**: `skills/tests/shared/test_effects_journal_guards.py`
  - Import guard: every `import` in the module resolves to `sys.stdlib_module_names`.
  - Conformance: parse the `.pyi` (located with `change_dir()`, skipped once the change is
    archived and the stub is gone) and compare public names and parameter names with the module.

- [x] 7.2 Implement the `on_append` observer seam (XS)
  **Dependencies**: 7.1
  **Files**: `skills/shared/effects_journal.py`

- [x] Checkpoint E: run `uv run pytest tests/shared -k effects_journal -q`, review diff, verify scope

## 8. Operator CLI (wp-journal-core)

- [x] 8.1 Write the CLI tests (S)
  **Spec scenarios**: effects-journal / "Clean journal status", "Quarantined status",
  "Release from the command line", "Corrupt journal status"
  **Contracts**: contracts/README.md ("CLI contract")
  **Design decisions**: D14
  **Dependencies**: 7.2
  **Files**: `skills/tests/shared/test_effects_journal_cli.py`

- [x] 8.2 Implement `main` with `status` (S)
  **Dependencies**: 8.1
  **Files**: `skills/shared/effects_journal.py`

- [x] 8.3 Implement the `release` subcommand (XS)
  **Dependencies**: 8.2
  **Files**: `skills/shared/effects_journal.py`

- [x] Checkpoint F: run `uv run pytest tests/shared -k effects_journal -q` then `uv run ruff check shared tests/shared`, review diff, verify scope

## 9. Autopilot park hook (wp-park-hook)

- [x] 9.1 Write the park hook tests (S)
  **Spec scenarios**: effects-journal / "Autopilot park hook escalates the run"
  **Contracts**: contracts/api/effects_park.pyi
  **Design decisions**: D9
  **Dependencies**: 6.3
  **Files**: `skills/tests/autopilot/test_effects_park.py`
  - Builds a loop state in `tmp_path`, quarantines a `never_replay` effect through
    `run_effect(..., park=park_on_quarantine(change_id))`, and asserts `current_phase ==
    "ESCALATE"`, `escalation_reason == escalation.text`, and that the `quarantined` line was
    on disk before the hook ran (hook wrapper records file size).
  - Asserts the hook goes through the `runner.py escalate` command path (no direct
    `save_state` call in `effects_park.py`, checked by AST).

- [x] 9.2 Implement `skills/autopilot/scripts/effects_park.py` (S)
  **Dependencies**: 9.1
  **Files**: `skills/autopilot/scripts/effects_park.py`

## 10. Documentation and merge rule (wp-docs)

- [x] 10.1 Write the state-artifacts row tests (S)
  **Spec scenarios**: effects-journal / "Inventory row is complete", "Authority is scoped",
  "Rehydration order is unchanged", "Application journal documented as an instance"
  **Design decisions**: D13
  **Dependencies**: None
  **Files**: `skills/tests/state-artifacts/test_effects_journal_row.py`

- [x] 10.2 Add the effects-journal row with an "Effect resolution" section to `docs/guides/state-artifacts.md` (S)
  **Dependencies**: 10.1
  **Files**: `docs/guides/state-artifacts.md`
  - One inventory row; one new section after "Writer ordering". The eight numbered
    rehydration steps stay as they are.

- [x] 10.3 Write `docs/guides/effects-journal.md` (M)
  **Dependencies**: 10.1
  **Files**: `docs/guides/effects-journal.md`, `docs/guides/documentation.md`
  - API overview, policy table, key derivation with the payload-discriminator note, operator
    procedure for a quarantine, "the journal never commits or pushes itself", the
    `application_journal` mapping table from design D13, and the index link.

- [x] 10.4 Write the union-merge test (S)
  **Spec scenarios**: effects-journal / "Two branches append and merge cleanly"
  **Design decisions**: D8
  **Dependencies**: None
  **Files**: `skills/tests/shared/test_effects_journal_union_merge.py`
  - Asserts the repository `.gitattributes` carries the rule, then builds a throwaway git
    repository in `tmp_path` with the same rule, appends raw fixture lines on two branches
    and merges. Uses fixture lines, not the module, so it does not depend on wp-journal-core.

- [x] 10.5 Add the `merge=union` rule for `effects.jsonl` to `.gitattributes` (XS)
  **Dependencies**: 10.4
  **Files**: `.gitattributes`

- [x] Checkpoint G: run `uv run pytest tests/state-artifacts tests/shared/test_effects_journal_union_merge.py -q`, review diff, verify scope

## 11. Integration (wp-integration)

- [x] 11.1 Run the merged-journal fold check against the union-merge fixture using the real module (S)
  **Spec scenarios**: effects-journal / "Two branches append and merge cleanly"
  **Design decisions**: D8
  **Dependencies**: 8.3, 9.2, 10.5
  **Files**: `skills/tests/shared/test_effects_journal_union_merge.py`
  - Adds the assertion that the merged file folds to the union of both branches' effects.

- [x] 11.2 Run the full verification set (S)
  **Dependencies**: 11.1
  **Files**: `openspec/changes/add-effects-journal-core-with-replay-policies/tasks.md`
  - `uv run pytest tests/shared tests/state-artifacts tests/autopilot tests/supervise tests/install_sh tests/openspec_paths -q` from `skills/`
  - `uv run ruff check shared autopilot/scripts/effects_park.py tests/shared tests/autopilot/test_effects_park.py` from `skills/`
  - `openspec validate add-effects-journal-core-with-replay-policies --strict`
  - Confirm `install.sh --check` payload hash changes only by the new shared module.
  - Evidence (2026-12-10): CI on 15f5f4a passed all 28 checks, including test-skills, test-infra-skills, validate-specs, context-drift-gate and secret-scan. Locally: shared 520 passed; state-artifacts 21 passed; supervise 480 passed; openspec_paths 1830 passed; ruff and mypy clean on the new modules. Local gaps: autopilot had 5 errors from fastapi not being installed in the sandbox, install_sh had 2 failures from the sandbox's rm wrapper, and `openspec validate --strict` and `install.sh --check` could not run locally; CI covers the suites.
