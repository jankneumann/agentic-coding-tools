# Validation Report: add-deterministic-plan-artifact-linter

**Date**: 2026-12-14 · **Branch**: openspec/add-deterministic-plan-artifact-linter · **PR**: #792 · **Result**: PASS (on-branch scope)

**Provenance**: VALIDATE ran on code commit `d610298bf`. A follow-up commit adds the `apis` surface to wp-main's `context_impact` block, which fixes the CI context-drift-gate. This report is committed on top of it.

## Phase Status

| Phase | Status | Note |
|-------|--------|------|
| GATEKEEPER | DEGRADED | No sub-agent dispatch tool was exposed. The permissive, signal-only fallback verdict `proceed` stood in for the verifiability and risk judgment, which did not run. |
| PLAN_REVIEW | skipped (single vendor) | Only one review lane was dispatchable, so `review_skipped` and `single_vendor_review` were recorded. Self-review ran in PLAN_ITERATE. |
| IMPL_REVIEW | single vendor | Inline self-review only. No other vendor lane was dispatchable. |
| VALIDATE | DEGRADED (inline) | Ran inline (`phase_fallback_inline`). No sub-agent dispatch tool was available. |
| VAL_REVIEW | not applicable | `val_review_enabled` is false: there are no db-migration or security signals. |

## Deploy
**Status**: not applicable
The change is a stdlib CLI script, tests, docs and a CI step. No deployable service exists.

## Smoke Tests
**Status**: not applicable
Nothing is deployed. As the static equivalent, the CLI is exercised end to end by `test_plan_lint.py` (JSON and exit codes) and by `plan_lint.py --all` on the real repository.

## Security
**Status**: not applicable
No deployable surface. For context, not as a pass: the linter only reads files under `openspec/changes/`, and it invokes `git` without a shell and only to resolve `--base-ref`. It introduces no secrets and makes no network access.

## E2E Tests
**Status**: not applicable
No deployed service or browser surface.

## Spec Compliance
**Status**: pass
- `openspec validate add-deterministic-plan-artifact-linter --strict` reports the change as valid.
- `plan_lint.py add-deterministic-plan-artifact-linter` reports 0 errors and 0 warnings (dogfood).
- All tasks in `tasks.md` are checked. Each spec scenario is pinned by the test named in its task.
- Acceptance 1: on the fixtures, the malformed fixture reports `task-field` (missing Spec scenarios) and `scenario-ref` (unresolvable), and the template fixture passes.
- Acceptance 2: CI blocks a new failing change and only warns for grandfathered ones, as `test_plan_lint_baseline.py` shows.
- Acceptance 3: the SKILL.md edits are line-neutral (plan-feature 2/2, iterate-on-plan 4/4) and Gates 1 and 2 are unchanged, as `test_plan_lint_wiring.py` shows.
- Acceptance 4: `prove_enforcer.py plan-artifact-lint` reports PROVEN on `7254cf980d9e`. The tests use `change_dir()`.

## Evidence
**Status**: pass
- `skills/tests/plan-feature` and `skills/tests/iterate-on-plan`: 72 passed.
- Together with `openspec_paths` and `ci_coverage`: 2057 passed.
- enforcement, ci_runners, install_sh, _shared and plan-feature: 482 passed, 15 skipped and 2 failed.
  - The 2 failures are in `tests/install_sh/test_no_rsync_fallback.py`: `rm: command not found`.
  - The cause is the harness rm-guard shadowing `rm`, so they are environmental and unrelated to this change.
- `ruff check`: clean.
- `enforcement_registry.py check` and `render --check`: OK.
- `plan_lint.py --all --base-ref origin/main`: exit 0. It found 128 active changes, 127 of them grandfathered, and 0 errors.
- `make context-drift-gate CONTEXT_GATE_EVENT=pull_request`: fresh (exit 0) after the context_impact fix.

## CI Status
**Status**: pass (partial at time of writing)
- On `d610298bf`, `enforcement-proofs` (which includes the new plan-lint step), `validate-specs` and `test-skills` succeeded.
- `context-drift-gate` failed because the `apis` surface was undeclared; the follow-up commit fixes it.
- The remaining jobs were still running when this report was written.
