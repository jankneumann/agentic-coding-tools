# Validation Report: land-verified-stack-prefixes-via-gate-merge

## Spec Compliance
**Status**: pass
`openspec validate land-verified-stack-prefixes-via-gate-merge --strict` is valid, and all tasks in `tasks.md` are checked. Each spec scenario ID cited in `tasks.md` has a test:
- Stack prefix (`stack-prefix-third-unverified`, `stack-prefix-stale-blocks`, `stack-prefix-rebased-lands`): `tests/merge-pull-requests/test_stack_prefix.py` (pure planner, real `verdict_binding` predicate).
- Stack execution (`stack-prefix-third-unverified`, `stack-prefix-execution-stops`): `tests/merge-pull-requests/test_land_stack.py`. Nodes 1 and 2 merge; node 3 never reaches `review_vendor` or `merge`; a dry run merges nothing; a verdict that goes stale mid-walk blocks without dispatching; CLI exit 2 when blocked.
- Verified-head merge (`verified-head-patch-id-differs`, `verified-head-rebased-pinned`, `verified-head-absent`): `tests/merge-pull-requests/test_verified_head_merge.py`. A changed diff refuses with `--force` and with `--force-approval`; a rebased head merges pinned to the live head; no evidence is `absent`; unreadable loop state refuses.
- Bookkeeping-stable evidence (`merge-evidence-bookkeeping-stable`): `tests/merge-pull-requests/test_merge_evidence.py` and `tests/autopilot/test_merge_evidence_gate.py`, both against real git repositories.
- Gate.MERGE evidence (`merge-evidence-recorded`, `merge-gate-still-human`): `tests/autopilot/test_merge_evidence_gate.py`. `gate-check --gate merge` parks under both the default and the `block` posture with `verified_head_sha`/`verified_patch_id` in the pending context; the approved answer records `goal_gate.evidence.verified_head`.
- Line-neutral docs (`merge-skill-md-line-neutral`): `tests/merge-pull-requests/test_skill_md_line_budget.py` pins autopilot 1062, cleanup-feature 764 and merge-pull-requests 1128 lines, and checks each linked references page exists.

No live PR is merged in tests: `gh` is mocked at the `ExecutionDependencies`, `validate_pr`, `_pr_diff` and `_try_merge` seams.

## Evidence
**Status**: pass
All runs were made from `skills/` with the shared skills venv, one pytest process per suite (the suites have a known conftest plugin-name clash when combined), with `AGENT_EXECUTION_ENV=local`.
- New tests for this change: 59 passed
- `tests/merge-pull-requests`: 451 passed
- `tests/autopilot`: 614 passed
- `tests/cleanup-feature`: 47 passed
- `merge-pull-requests/scripts/tests`: 300 passed
- `autopilot/scripts/tests`: 227 passed; `autopilot/tests`: 27 passed
- `tests/openspec_paths` (path-stability guard): 1819 passed
- `ruff check` on every touched Python file: all checks passed
- `validate-feature/scripts/linters/dependency_direction.py --skills-root skills`: passed
- `bash skills/install.sh --check`: exit 0 after an rsync sync
- Remaining default test paths (`pytest -q` from `skills/`, excluding the two trees above): 6596 passed, 39 skipped, 1 failed
- Environment notes, not caused by this change: `tests/parallel-infrastructure/test_vendor_probe_cache.py::test_unwritable_cache_does_not_fail_probe` fails because the sandbox runs as root, so a chmod-protected cache is still writable (it also fails alone, and `parallel-infrastructure` is untouched); `tests/cleanup-feature/test_submodule_teardown.py` fails without `AGENT_EXECUTION_ENV=local` (cloud-harness short-circuit), and `tests/install_sh/test_no_rsync_fallback.py` fails here because its stripped PATH has no `rm`.

## Deploy
**Status**: skipped
This is a skill library change with no deployable service.

## Smoke
**Status**: skipped
Not applicable, because there is no service.

## Security
**Status**: not applicable
The change narrows the merge path: a merge whose diff differs from the authorized one is refused, and stack mode never dispatches reviews. No network, auth or secret handling is added.

## E2E
**Status**: skipped
There is no UI or API surface.

## Gatekeeper
**Status**: degraded
No sub-agent dispatch adapter was available, so the GATEKEEPER risk and verifiability judgment did not run; a signal-only permissive verdict stood in for it. Multi-vendor PLAN_REVIEW and IMPL_REVIEW were skipped because only one review lane (`claude_code`) was dispatchable.

## Overall
**Status**: pass
