# Tasks: Land verified stack prefixes via Gate.MERGE

> Change ID: `land-verified-stack-prefixes-via-gate-merge`
> Test command (from repo root): `skills/.venv/bin/python -m pytest skills/tests/merge-pull-requests skills/tests/autopilot skills/tests/cleanup-feature -q`

## 1. Verified-head evidence helper

- [ ] 1.1 Write real-git tests in `skills/tests/merge-pull-requests/test_merge_evidence.py` (S)
  <!-- Scenario ID: skill-workflow.merge-evidence-bookkeeping-stable -->
  - **Spec scenarios:** merge-evidence-bookkeeping-stable
  - **Design decisions:** D3
  - Cover these cases:
    - Committing only `loop-state.json` keeps the patch-id.
    - A code edit changes it.
    - `diff_patch_id` on `git diff` output equals `head_evidence`.
    - An unknown base yields an error, not an exception.
- [ ] 1.2 Implement `skills/merge-pull-requests/scripts/merge_evidence.py` (S)
  - Functions: `strip_paths`, `bookkeeping_paths`, `diff_patch_id`,
    `head_evidence`, `check_evidence`.
  - Patch-ids come from `verdict_binding.patch_id_from_diff`, and currency
    from `verdict_currency`.

## 2. Stack-prefix planner and `--land-stack`

- [ ] 2.1 Write pure tests in `skills/tests/merge-pull-requests/test_stack_prefix.py` (M)
  <!-- Scenario ID: merge-pull-requests.stack-prefix-third-unverified -->
  <!-- Scenario ID: merge-pull-requests.stack-prefix-stale-blocks -->
  <!-- Scenario ID: merge-pull-requests.stack-prefix-rebased-lands -->
  - **Design decisions:** D1
- [ ] 2.2 Implement `skills/merge-pull-requests/scripts/stack_prefix.py` (M)
- [ ] 2.3 Write execution tests (fake `ExecutionDependencies`) in `skills/tests/merge-pull-requests/test_land_stack.py` (M)
  <!-- Scenario ID: merge-pull-requests.stack-prefix-third-unverified -->
  <!-- Scenario ID: merge-pull-requests.stack-prefix-execution-stops -->
  - **Design decisions:** D2
  - Cover these cases:
    - Nodes 1 and 2 merge, and node 3 never reaches `review_vendor` or
      `merge`.
    - A dry run merges nothing.
    - A failing prefix node stops the walk.
    - The CLI exits 2 when anything is blocked.
- [ ] 2.4 Add `land_stack()` and `--land-stack/--dry-run` to `execute_plan.py` (M)

## 3. Verified-head merge refusal in `merge_pr.py`

- [ ] 3.1 Write tests in `skills/tests/merge-pull-requests/test_verified_head_merge.py` (M)
  <!-- Scenario ID: merge-pull-requests.verified-head-patch-id-differs -->
  <!-- Scenario ID: merge-pull-requests.verified-head-rebased-pinned -->
  <!-- Scenario ID: merge-pull-requests.verified-head-absent -->
  - **Design decisions:** D5
  - Monkeypatch `validate_pr`, `capture_head`, `_default_pr_diff`-equivalent
    and `_try_merge`.
  - Cover these cases:
    - A stale head refuses even with `--force`.
    - A rebased head merges with `expected_head_sha`.
    - Missing evidence → `absent`.
- [ ] 3.2 Implement `_verified_head_check` and `--loop-state` in `merge_pr.py` (S)

## 4. Autopilot Gate.MERGE evidence

- [ ] 4.1 Write tests in `skills/tests/autopilot/test_merge_evidence_gate.py` (M)
  <!-- Scenario ID: skill-workflow.merge-evidence-recorded -->
  <!-- Scenario ID: skill-workflow.merge-gate-still-human -->
  - **Design decisions:** D4
  - Cover these cases:
    - `verified_head_context` on a throwaway repo.
    - `record_merge_authorization` stores `verified_head`.
    - Runner `gate-check --gate merge` parks with the context, and
      `gate-answer approved` records the evidence.
    - The default posture still parks.
- [ ] 4.2 Implement `verified_head_context` and extend `record_merge_authorization` and `_phase_submit_pr` (S)
- [ ] 4.3 Enrich merge gate context in `runner._evaluate_gate` and pass the pending context in `_cmd_gate_answer` (S)

## 5. Docs (line-neutral)

- [ ] 5.1 Write the guard tests `skills/tests/merge-pull-requests/test_skill_md_line_budget.py` (S)
  <!-- Scenario ID: skill-workflow.merge-skill-md-line-neutral -->
  - **Design decisions:** D6
  - Pin the line counts: autopilot 1062, cleanup-feature 764,
    merge-pull-requests 1128.
  - Check that each referenced page exists.
- [ ] 5.2 Add the three references pages:
  - `skills/merge-pull-requests/references/stack-prefix.md`
  - `skills/autopilot/references/merge-evidence.md`
  - `skills/cleanup-feature/references/verified-head-merge.md`
- [ ] 5.3 Rewrite the three SKILL.md lines in place

## 6. Verification

- [ ] 6.1 Run the change's tests, ruff on touched Python, and `openspec validate --strict`
- [ ] 6.2 Sync runtime copies (`bash skills/install.sh --mode rsync --deps none --python-tools none`)
