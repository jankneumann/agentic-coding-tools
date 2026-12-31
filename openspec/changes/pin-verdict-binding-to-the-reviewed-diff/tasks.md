# Tasks: pin-verdict-binding-to-the-reviewed-diff

Test-first throughout. Paths are relative to `skills/merge-pull-requests/scripts/`
unless they start with `skills/` or `openspec/`. Scenario IDs drop the
`merge-pull-requests.` prefix.

## 1. Pinned revision (D1, D2)

- [x] 1.1 Write tests for `PinnedRevision` / `pin_revision` against a throwaway git
  repo with a bare "origin" that publishes `refs/pull/<n>/head`. Cover these cases:
  - the head advances after the call starts, and the revision still describes the
    requested SHA;
  - each of fetch, `cat-file`, and merge-base fails and returns `None`;
  - an empty diff gives `patch_id is None`;
  - `exclude` strips bookkeeping paths;
  - the git argv never contains `checkout`, `commit`, `push`, or `refs/heads/<pr-branch>`.

  **Spec scenarios**: merge-pull-requests.1 (pinned-revision-names-its-head),
    merge-pull-requests.2 (pinned-revision-fails-closed),
    merge-pull-requests.3 (pinned-revision-no-checkout)
  **Design decisions**: D1, D2
  **Dependencies**: None
  **Files**: tests/test_pinned_revision.py

- [x] 1.2 Implement `PinnedRevision` (frozen dataclass) and
  `pin_revision(pr, head_sha, *, base_ref, exclude=(), repo=".", git=...)`, plus the
  shared `_pinned_patch_id` diff-and-strip routine in `verdict_binding.py`. Move
  `strip_paths` behind it, or import it, so evidence and bindings hash identical bytes.

  **Dependencies**: 1.1
  **Files**: verdict_binding.py

- [x] 1.3 Write tests asserting that `head_evidence` output gains `merge_base_sha`,
  that its patch-id equals `pin_revision(..., exclude=bookkeeping_paths(id)).patch_id`
  for the same SHA pair, and that the autopilot caller's keys are a superset of
  today's.

  **Spec scenarios**: merge-pull-requests.1 (pinned-revision-names-its-head)
  **Design decisions**: D2
  **Dependencies**: 1.2
  **Files**: skills/tests/merge-pull-requests/test_merge_evidence.py

- [x] 1.4 Switch `head_evidence` to `_pinned_patch_id` and add `merge_base_sha`.

  **Dependencies**: 1.3
  **Files**: merge_evidence.py

- [x] Checkpoint: run tests, review diff, verify scope

## 2. Binding and currency (D3, D4)

- [x] 2.1 Rewrite the currency tests in `test_verdict_binding.py` to the new signature
  and add:
  - a live revision whose head differs from `live_head_sha` is never `rebased`;
  - a legacy binding (no `merge_base_sha`) is `current` on an equal head and `stale`
    on a moved head even when its patch-id equals the live one;
  - a `None` live revision on a moved head is `stale`;
  - `bind` rejects anything but a `PinnedRevision` (`TypeError`);
  - `validate_binding` accepts an optional 40-hex `merge_base_sha` and rejects a
    malformed one.

  **Spec scenarios**: merge-pull-requests.4 (verdict-current),
    merge-pull-requests.5 (verdict-rebased),
    merge-pull-requests.6 (verdict-stale),
    merge-pull-requests.7 (verdict-unbound-stale),
    merge-pull-requests.9 (live-revision-for-other-head-stale),
    merge-pull-requests.10 (legacy-record-never-rebased)
  **Design decisions**: D3, D4
  **Dependencies**: 1.2
  **Files**: tests/test_verdict_binding.py

- [x] 2.2 Implement the new `bind(review, *, revision, author, now)`,
  `verdict_currency(binding, live_head_sha, live_revision)`,
  `vendor_review_block_reason(..., live_head_sha, live_revision)`, and the
  `validate_binding` change. Delete `patch_id(repo, base, head)` if `pin_revision`
  has absorbed its only test use; otherwise keep it.

  **Dependencies**: 2.1
  **Files**: verdict_binding.py

- [x] 2.3 Update the tests for `check_evidence`, the stack-prefix predicate, and the
  total review predicate to pass `live_revision`. Add a legacy-evidence case: an
  unchanged head matches, and a moved head is a mismatch even with an equal patch-id.

  **Spec scenarios**: merge-pull-requests.10 (legacy-record-never-rebased),
    merge-pull-requests.5 (verdict-rebased)
  **Design decisions**: D3, D4
  **Dependencies**: 2.2
  **Files**: skills/tests/merge-pull-requests/test_merge_evidence.py,
  skills/tests/merge-pull-requests/test_stack_prefix.py,
  skills/tests/merge-pull-requests/test_review_predicate_total.py

- [x] 2.4 Update `check_evidence` and `stack_prefix` to the new signatures.

  **Dependencies**: 2.3, 1.4
  **Files**: merge_evidence.py, stack_prefix.py

- [x] Checkpoint: run tests, review diff, verify scope

## 3. Author identities (D8)

- [x] 3.1 Write `derive_author` tests:
  - one commit with `Claude-Session` and `Codex-Session` yields both identities;
  - `Co-Authored-By: Codex <noreply@openai.com>` yields `(codex, None)`;
  - `Co-Authored-By` matching on a noreply email alone works;
  - a session trailer plus a co-author for the same vendor gives no `(vendor, None)`
    duplicate;
  - a human co-author contributes nothing;
  - `Pi` matches only as a whole name;
  - a `pi` author excludes and rejects a `pi` reviewer with `same_family` undetermined.

  Add a dispatch-exclusion test showing that `codex` is excluded for the
  multi-trailer commit.

  **Spec scenarios**: merge-pull-requests.15 (multi-trailer-commit-all-identities),
    merge-pull-requests.16 (vendor-coauthor-recognised),
    merge-pull-requests.17 (human-coauthor-ignored),
    merge-pull-requests.11 (self-review-rejected),
    merge-pull-requests.12 (unknown-author-same-vendor-rejected),
    merge-pull-requests.13 (earlier-commit-author-rejected),
    merge-pull-requests.14 (same-family-recorded)
  **Design decisions**: D8
  **Dependencies**: 2.2
  **Files**: tests/test_verdict_binding.py,
  skills/tests/merge-pull-requests/test_vendor_review_identity.py

- [x] 3.2 Implement the multi-identity `_identity_from_commit`, the co-author vendor
  table, and the `derive_author` aggregation. Make sure the dispatch exclusion set is
  `{claude_code} ∪ authors' vendors`.

  **Dependencies**: 3.1
  **Files**: verdict_binding.py, vendor_review.py

- [x] Checkpoint: run tests, review diff, verify scope

## 4. Execution ordering and the seam (D5, D6)

- [x] 4.1 Replace the fakes' `pr_diff` with a `pin_revision` fake whose result is keyed
  by head SHA, then add these tests:
  - no `refresh_branch` call when the live head is missing or not 40-hex;
  - after a refresh from `A` to `R`, the reuse path and the bind both use the revision
    for `R`;
  - the fresh path binds the **pre-dispatch** revision's patch-id, which replaces
    `test_fresh_review_binds_the_pre_dispatch_head`, the test that encoded the bug;
  - the final predicate on the fresh path receives that revision, not `None`;
  - a `None` pre-dispatch revision prevents dispatch and leaves the node pending with
    a reason naming the unpinnable revision.

  Extend `test_execute_plan_source_does_not_checkout_or_commit_pr_branch` to cover
  `pin_revision`.

  **Spec scenarios**: merge-pull-requests.35 (head-gate-before-refresh),
    merge-pull-requests.36 (refresh-repins-revision),
    merge-pull-requests.8 (push-race-cannot-launder-a-review),
    merge-pull-requests.23 (unpinnable-head-no-dispatch),
    merge-pull-requests.30 (vendor-review-fails-closed),
    merge-pull-requests.31 (skip-pr-diff-review-after-iterate),
    merge-pull-requests.32 (skip-path-without-binding-or-waiver-blocks),
    merge-pull-requests.20 (missing-live-head-blocks)
  **Design decisions**: D5, D6
  **Dependencies**: 2.4
  **Files**: tests/test_execute_plan.py,
  skills/tests/merge-pull-requests/test_execute_plan_review_evidence.py

- [x] 4.2 Write the race property test, `test_pinned_revision_race.py`. It uses a fake
  PR whose head advances on every `get_live_status` and every `pin_revision` call.
  Across the fresh, reuse, and stack-prefix paths it asserts that every stored binding
  equals `pin_revision(binding.head_sha)` recomputed, and that nothing merges with a
  `rebased` classification across differing content.

  **Spec scenarios**: merge-pull-requests.8 (push-race-cannot-launder-a-review)
  **Design decisions**: D3, D5
  **Dependencies**: 4.1
  **Files**: skills/tests/merge-pull-requests/test_pinned_revision_race.py

- [x] 4.3 Implement the changes in `execute_plan.py`:
  - `Dependencies.pin_revision` replaces `pr_diff`, and its default is bound to the
    node's base ref;
  - the live-head gate moves before the refresh;
  - the head is re-read after the refresh and the memo is dropped;
  - the pre-dispatch pin;
  - `bind(revision=...)`;
  - the final predicate gets `live_revision`;
  - the `_LiveView.patch_id` stack-prefix view pins the head captured in `_fetch`.

  **Dependencies**: 4.1, 4.2
  **Files**: execute_plan.py

- [x] 4.4 Write tests in which `_verified_head_check` pins `live_head_sha` with the
  bookkeeping exclusions and never calls `gh pr diff`. Cover two outcomes: a pin
  failure is a mismatch with a named reason, and a rebased identical head is a match.

  **Spec scenarios**: merge-pull-requests.10 (legacy-record-never-rebased),
    merge-pull-requests.5 (verdict-rebased),
    merge-pull-requests.2 (pinned-revision-fails-closed)
  **Design decisions**: D5
  **Dependencies**: 2.4
  **Files**: skills/tests/merge-pull-requests/test_verified_head_merge.py

- [x] 4.5 Implement the `merge_pr._verified_head_check` change. Delete `_pr_diff` if
  nothing else uses it. After a merge or close, delete `refs/merge-pr/pin/<n>`.

  **Dependencies**: 4.4
  **Files**: merge_pr.py

- [x] Checkpoint: run tests, review diff, verify scope

## 5. Vendors review the pinned diff (D7)

- [x] 5.1 Write prompt and dispatch tests:
  - when a revision is given, the prompt contains `git diff <mb> <head>` and no
    `gh pr diff`;
  - the file list and size come from `--name-only` / `--numstat` over the same pair;
  - with no revision, today's prompt is byte-identical;
  - the `head_after` endpoint guard still discards a moved-head review.

  **Spec scenarios**: merge-pull-requests.22 (vendor-prompt-pinned-diff),
    merge-pull-requests.21 (head-moved-during-review-blocks)
  **Design decisions**: D7
  **Dependencies**: 3.2
  **Files**: skills/tests/merge-pull-requests/test_vendor_review_prompt.py,
  skills/tests/merge-pull-requests/test_vendor_review_identity.py

- [x] 5.2 Implement `review_pr(..., revision=None)` and the pinned size and file list,
  and pass the revision from `execute_plan`'s fresh path.

  **Dependencies**: 5.1, 4.3
  **Files**: vendor_review.py, execute_plan.py

- [x] Checkpoint: run tests, review diff, verify scope

## 6. Coordination, docs, and gates

- [x] 6.1 Update the D5 coordination note in
  `openspec/changes/add-orchestrator-adjudication-review-gate/design.md` to
  `verdict_currency(binding, live_head_sha, live_revision)` (`current`/`rebased`
  reused, `stale` re-adjudicated, legacy records never `rebased`).

  **Dependencies**: 2.2
  **Files**: openspec/changes/add-orchestrator-adjudication-review-gate/design.md

- [x] 6.2 Document the pinned revision in the skill's reference page, keeping
  `SKILL.md` line-neutral per `test_skill_md_line_budget.py`. Cover what is fetched,
  the `refs/merge-pr/pin/*` namespace, and the rule that legacy records are never
  `rebased`.

  **Dependencies**: 4.3, 5.2
  **Files**: skills/merge-pull-requests/references/verdict-binding.md

- [x] 6.3 Run the local gate set:
  - `skills/.venv/bin/python -m pytest skills/merge-pull-requests/scripts/tests -q`
  - `skills/.venv/bin/python -m pytest skills/tests/merge-pull-requests -q`
  - `skills/.venv/bin/python -m pytest skills/tests/autopilot -q` (the `head_evidence`
    caller)
  - `ruff check` on changed files
  - `bash skills/install.sh --check`
  - `openspec validate pin-verdict-binding-to-the-reviewed-diff --strict`

  **Dependencies**: 6.1, 6.2
  **Files**: (none: verification only)

- [x] Checkpoint: run tests, review diff, verify scope
