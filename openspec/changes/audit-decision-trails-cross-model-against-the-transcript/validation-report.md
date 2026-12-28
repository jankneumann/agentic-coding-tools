# Validation Report: audit-decision-trails-cross-model-against-the-transcript

**Date**: 2026-12-10 · **Branch**: openspec/audit-decision-trails-cross-model-against-the-transcript · **Result**: PASS (on-branch scope)

**Provenance**: VALIDATE ran on code commit `5331348`, the last code change. This report is committed on top of it, together with the regenerated decision index.

## Phase Status

| Phase | Status | Note |
|-------|--------|------|
| GATEKEEPER | DEGRADED | No sub-agent dispatch adapter was exposed and the dispatch cache was missing. The permissive, signal-only verdict `proceed` stood in for the verifiability and risk judgment, which did not run. |
| PLAN_REVIEW | skipped | Only one vendor lane was dispatchable, below the quorum of 2 (`review_skipped`). |
| IMPL_REVIEW | skipped | Only one vendor lane was dispatchable, below the quorum of 2 (`review_skipped`). |
| VAL_REVIEW | not applicable | `val_review_enabled` is false: there are no db-migration or security signals. |

## Deploy
**Status**: not applicable
Skills library code, schemas and docs only (`deployable: false`, derived from the changed paths against `origin/main`).

## Smoke Tests
**Status**: not applicable
Nothing is deployed. The end-to-end CLI tests in `skills/tests/audit-choices/test_cross_model_trail.py` are the static equivalent.

## Security
**Status**: not applicable
No deployable surface. For context only, this is not a pass:
- the transcript comparison redacts secrets before quoting a transcript statement, and a test pins this;
- fixture transcripts and rosters are synthetic.

## E2E Tests
**Status**: not applicable
No deployed service or browser surface.

## Spec Compliance
**Status**: pass
- `openspec validate audit-decision-trails-cross-model-against-the-transcript --strict` reports the change as valid.
- Every task in `tasks.md` is checked.
- Each of the four requirements is pinned by tests:
  - Cross-family auditor: `TestIndependence`, `TestAuditorSelection`, `test_model_independence.py`.
  - Resolvable evidence: `TestEvidencePointers`.
  - Trail compared with the transcript: `TestTrailComparison`.
  - Attention section: `TestAttention`.

## Evidence
**Status**: pass
- `skills/tests/audit-choices` (including the new `test_cross_model_trail.py`, 28 tests) and `skills/shared/tests` (including the new `test_model_independence.py`, 23 tests) were run in one combined session with these suites:
  - the openspec-paths and ci-coverage guards
  - `skills/tests/plan-feature`, `skills/tests/session-log` and `skills/session-log/scripts`
  - `skills/tests/install_sh` and `skills/tests/evidence-ledger`
- Result: 2619 passed, 15 skipped and 2 failed.
  - Both failures are in `install_sh/test_no_rsync_fallback.py` and come from the environment: the sandbox's stripped PATH has no `rm` (`rm: command not found`), and `install.sh` is untouched.
- `skills/merge-pull-requests/scripts/tests` ran in a separate session because of a conftest plugin clash: 300 passed.
- `ruff check` on the touched Python is clean.
- The audit-choices vendor-name grep over `skills/audit-choices/scripts/` finds nothing.
- `make context-drift-gate CONTEXT_GATE_EVENT=pull_request` is fresh after `make decisions`.

## CI Status
**Status**: skipped
PR #783 is open. `context-drift-gate` failed on `d9cb1fc` because the decision index was stale. This commit regenerates the index; CI is re-checked on the new head.
