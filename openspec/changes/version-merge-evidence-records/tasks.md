# Tasks: version-merge-evidence-records

Test-first throughout. Paths are relative to `skills/merge-pull-requests/scripts/`
unless they start with `skills/` or `openspec/`. Scenario IDs drop the capability
prefix where it is `merge-pull-requests.`.

**Start condition:** #801 has merged, this branch is rebased onto `main`, and
`land-verified-stack-prefixes-via-gate-merge` is archived.

## 0. Preflight

- [ ] 0.1 Confirm the start condition:
  - `gh pr view 801 --json state` is `MERGED`;
  - `openspec list` no longer lists `land-verified-stack-prefixes-via-gate-merge`;
  - `openspec/specs/merge-pull-requests/spec.md` contains "Verified-Head Merge Refusal".

  Then rebase onto `origin/main`, retarget the PR to `main`, and re-run
  `openspec validate version-merge-evidence-records --strict`.

  **Dependencies**: None
  **Files**: (none: verification only)

## 1. Chain helper (D1-D4)

- [ ] 1.1 Write `test_record_chain.py`. It must cover:
  - a v1 dict reads as a one-version chain without being mutated;
  - `authorized`, `latest`, and `heads` on v1 and v2;
  - `append_rebased` returns a new v2 with the correct link, and `versions[0]` is
    byte-identical;
  - `append_rebased` raises on a differing patch-id, a missing `merge_base_sha`, or a
    head already present;
  - each `validate_chain` violation from D3 in its own case, the 65-version cap
    included;
  - an unknown `schema_version` is invalid.

  **Spec scenarios**: merge-pull-requests.1 (chain-v1-reads-as-one-version), merge-pull-requests.2 (chain-append-on-rebase),
  merge-pull-requests.5 (chain-invalid-is-stale)
  **Design decisions**: D1, D3, D4
  **Dependencies**: 0.1
  **Files**: tests/test_record_chain.py

- [ ] 1.2 Implement `record_chain.py` as a pure module.

  **Dependencies**: 1.1
  **Files**: record_chain.py

- [ ] 1.3 Extend the currency tests:
  - an invalid chain is `stale` even on `versions[0]`'s head;
  - a two-version chain rebased again is `rebased` against `versions[0]`, and the
    second append links from `R1`;
  - the `stale` reason names `versions[0]`'s head;
  - `validate_binding` accepts v2 and rejects a v2 record with a bad tail;
  - v1 outcomes are unchanged (the existing tests, untouched).

  **Spec scenarios**: merge-pull-requests.8 (verdict-rebased-twice), merge-pull-requests.5 (chain-invalid-is-stale),
  merge-pull-requests.6 (verdict-current), merge-pull-requests.9 (verdict-stale), merge-pull-requests.13 (legacy-record-never-rebased)
  **Design decisions**: D2, D3
  **Dependencies**: 1.2
  **Files**: tests/test_verdict_binding.py

- [ ] 1.4 Route `verdict_currency`, `stale_reason`, `validate_binding`,
  `check_evidence`, `vendor_review_block_reason`, and `stack_prefix` through
  `record_chain` (`authorized()` plus a validate-first step). The `stack_prefix` view
  gains `chain_length`.

  **Dependencies**: 1.3
  **Files**: verdict_binding.py, merge_evidence.py, execution_safety.py,
  stack_prefix.py, skills/tests/merge-pull-requests/test_stack_prefix.py

- [ ] Checkpoint: run tests, review diff, verify scope

## 2. Locked loop-state writer and autopilot (D5, D8)

- [ ] 2.1 Write `test_loop_state_io.py`. Cover these cases:
  - `locked_update` is atomic: a crash injected after the temp file is written leaves
    the original intact;
  - two processes each append through `locked_update` 50 times, and all 100 changes
    are present;
  - `<path>.lock` is in `bookkeeping_paths()`, and the patch-id is unchanged when only
    the lock file changes.

  **Spec scenarios**: skill-workflow.4 (loop-state-save-keeps-appended-versions),
  skill-workflow.3 (merge-evidence-bookkeeping-stable)
  **Design decisions**: D5
  **Dependencies**: 1.2
  **Files**: skills/tests/merge-pull-requests/test_loop_state_io.py

- [ ] 2.2 Implement `loop_state_io.py`. Add the lock path to `bookkeeping_paths()`, and
  add the `.gitignore` entry.

  **Dependencies**: 2.1
  **Files**: loop_state_io.py, merge_evidence.py, .gitignore

- [ ] 2.3 Write autopilot tests. Cover these cases:
  - `verified_head_context` carries `verified_merge_base_sha`;
  - `record_merge_authorization` writes `merge_base_sha`;
  - a rebased identical head is classified `rebased` against autopilot-written evidence
    with no hand-written fixture field;
  - `save_state` keeps an on-disk chain that extends the in-memory one;
  - `save_state` takes the in-memory value when `goal_gate` was cleared or the chains
    diverge.

  **Spec scenarios**: skill-workflow.1 (merge-evidence-recorded),
  skill-workflow.2 (merge-evidence-survives-rebase),
  skill-workflow.4 (loop-state-save-keeps-appended-versions)
  **Design decisions**: D5, D8
  **Dependencies**: 2.2
  **Files**: skills/tests/autopilot/test_merge_evidence_gate.py,
  skills/tests/autopilot/test_loop_state_locked_save.py

- [ ] 2.4 Implement the pass-through and switch `save_state` to `locked_update` with the
  extend-only rule. Load `loop_state_io` by file path, like `_load_merge_evidence`.

  **Dependencies**: 2.3
  **Files**: skills/autopilot/scripts/autopilot.py

- [ ] Checkpoint: run tests, review diff, verify scope

## 3. Writers append on `rebased` (D6, D7)

- [ ] 3.1 Write `merge_pr` tests:
  - on `rebased`, `loop-state.json` gains a version before the merge command runs;
    the test asserts call order with a recording fake;
  - on `current`, or on a head already in the chain, the file bytes are unchanged;
  - on `stale`, nothing is written and the merge is refused;
  - a `locked_update` failure refuses the merge, including with `--force`;
  - the result reports `appended` and `chain_length`.

  Replace the hand-written `merge_base_sha` fixtures at
  `test_verified_head_merge.py:139-156` with evidence built through autopilot's writer.

  **Spec scenarios**: merge-pull-requests.15 (verified-head-rebased-pinned),
  merge-pull-requests.16 (verified-head-append-failure-refuses), merge-pull-requests.14 (verified-head-patch-id-differs),
  merge-pull-requests.17 (verified-head-absent), merge-pull-requests.3 (chain-no-append-when-current), merge-pull-requests.4 (chain-no-append-when-stale)
  **Design decisions**: D6
  **Dependencies**: 2.2, 1.4
  **Files**: skills/tests/merge-pull-requests/test_verified_head_merge.py

- [ ] 3.2 Implement the append in `merge_pr._verified_head_check`, re-reading and
  re-validating inside the lock.

  **Dependencies**: 3.1
  **Files**: merge_pr.py

- [ ] 3.3 Write `execute_plan` reuse-path tests:
  - on a `rebased` reuse, the saved plan's binding is v2 with the live head appended,
    and it is saved before merge dispatch;
  - a `current` reuse leaves the binding bytes unchanged;
  - a `bind_unreviewed` record never appends;
  - extend the race property test so that every appended version equals
    `pin_revision(version.head_sha)` recomputed.

  **Spec scenarios**: merge-pull-requests.7 (verdict-rebased), merge-pull-requests.2 (chain-append-on-rebase),
  merge-pull-requests.3 (chain-no-append-when-current), merge-pull-requests.11 (push-race-cannot-launder-a-review)
  **Design decisions**: D7
  **Dependencies**: 1.4
  **Files**: tests/test_execute_plan.py,
  skills/tests/merge-pull-requests/test_pinned_revision_race.py

- [ ] 3.4 Implement the reuse-path append and save.

  **Dependencies**: 3.3
  **Files**: execute_plan.py

- [ ] Checkpoint: run tests, review diff, verify scope

## 4. Coordination, docs, and gates

- [ ] 4.1 Add a coordination note to
  `openspec/changes/add-orchestrator-adjudication-review-gate/design.md` D5: stored
  adjudication verdicts are read through `record_chain.authorized()` and validated
  with `validate_chain`.

  **Dependencies**: 1.2
  **Files**: openspec/changes/add-orchestrator-adjudication-review-gate/design.md

- [ ] 4.2 Document the chain in the two reference pages. Cover the shape, the append
  rule, the fact that classification uses `versions[0]`, and the lock. Keep every
  `SKILL.md` line-neutral.

  **Dependencies**: 3.2, 3.4
  **Files**: skills/merge-pull-requests/references/verdict-binding.md,
  skills/autopilot/references/merge-evidence.md

- [ ] 4.3 Run the local gate set:
  - `skills/.venv/bin/python -m pytest skills/merge-pull-requests/scripts/tests -q`
  - `skills/.venv/bin/python -m pytest skills/tests/merge-pull-requests -q`
  - `skills/.venv/bin/python -m pytest skills/tests/autopilot -q`
  - `ruff check` on changed files
  - `bash skills/install.sh --check`
  - `openspec validate version-merge-evidence-records --strict`
  - `! git grep -nE "binding\[.head_sha.\]" -- skills/merge-pull-requests/scripts ':!*record_chain.py' ':!*/tests/*'`

  **Dependencies**: 4.1, 4.2
  **Files**: (none: verification only)

- [ ] Checkpoint: run tests, review diff, verify scope
