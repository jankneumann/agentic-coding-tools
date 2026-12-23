# Change: pin-verdict-binding-to-the-reviewed-diff

## Why

`bind-merge-verdicts-to-head-sha-and-patch-id` (#703, archived 2026-11-28) binds each
vendor-review verdict to a head SHA and a patch-id, so that a verdict can be reused
across a rebase but never across a content change. Independent post-merge review by
codex and grok found that the binding does not actually hold:

1. **Mismatched binding (critical, both vendors).** The merge kernel computes the
   patch-id from `gh pr diff <n>`, which reads whatever the head is *when it runs*, and
   stores it next to `reviewed_head_sha`, which was captured before dispatch
   (`execute_plan.py:705-708`). A push in that window stores head A with B's patch-id.
   The next run sees B live, computes B's patch-id, classifies the verdict `rebased`,
   and merges B on the strength of a review of A. The reuse path has the same gap:
   `stored_pid` is also read unpinned (`execute_plan.py:658`). The existing test
   `test_fresh_review_binds_the_pre_dispatch_head` pins the mismatch as correct.
2. **Incomplete author identities (high, both vendors).** `_identity_from_commit`
   (`verdict_binding.py:251-263`) returns after the first `*-Session:` trailer and
   recognises only `Co-Authored-By: Claude`. A commit carrying `Claude-Session` and
   `Codex-Session` excludes only `claude_code`, so Codex is dispatched to review a
   commit it co-authored. The spec already requires every trailer of every commit
   (Reviewer Independence); the code does not do it.
3. **Mutation before the head gate (medium).** `refresh_branch` (`execute_plan.py:531`)
   writes a merge commit to the PR before the live-head gate (`:602`) has established
   a full head SHA.
4. **Vendors read an unpinned diff (medium).** The review prompt tells each vendor to
   run `gh pr diff <n>` itself (`vendor_review.py:448`, `:539`). Only the endpoints of
   dispatch are compared, so a head that moves A→B→A during review is reported as
   unchanged while a vendor may have reviewed B.

Since discovery, `land-verified-stack-prefixes-via-gate-merge` (#784) added two more
readers of the same kind:

- the stack-prefix live view (`execute_plan.py:870-874`, used by `stack_prefix.py:116`);
- the Gate.MERGE verified-head check (`merge_pr.py:853-859`).

Both sample `gh pr diff` after the head was read and compare the result through
`verdict_currency`. The second one compares a `gh pr diff` patch-id against evidence
that `merge_evidence.head_evidence` computed from a local `git diff`.

All of these share one root cause: independent reads of "the PR" each observe a
different moment. The fix is to resolve the PR to one pinned revision and derive
every diff, patch-id, and review from that revision.

## What Changes

- **Pinned revision.**
  - Add `verdict_binding.pin_revision(pr, head_sha, *, base_ref, exclude=())`.
  - It fetches `refs/pull/<n>/head` and the base branch into the local object store
    without a checkout, then verifies that `head_sha` is present.
  - It computes `merge_base_sha` against the fetched base, then computes `patch_id`
    over `git diff <merge_base_sha> <head_sha>`, with the `exclude` paths removed.
  - It returns a frozen `PinnedRevision(head_sha, merge_base_sha, patch_id)`, or
    `None` when any step fails.
  - `merge_evidence.head_evidence` uses the same diff routine and gains
    `merge_base_sha` in its output.
  - `gh pr diff` is no longer used to compute any patch-id.
- **One dependency seam.**
  - `Dependencies.pr_diff` is replaced by `Dependencies.pin_revision`.
  - Every patch-id consumer goes through that seam:
    - the fresh-review bind;
    - the stored-verdict reuse;
    - the stack-prefix live view;
    - the `merge_pr.py` verified-head check.
- **BREAKING (internal interface).**
  - `bind(review, *, revision, author, now)` takes a `PinnedRevision` instead of
    separate `head_sha` and `patch_id` arguments, so a head can no longer be paired
    with another head's patch-id.
  - `verdict_currency(binding, live_head_sha, live_revision)`: the third argument
    changes from a patch-id string to a `PinnedRevision | None`.
  - A live revision whose `head_sha` is not `live_head_sha` never yields `rebased`.
  - `vendor_review_block_reason(..., live_revision=...)` changes the same way.
  - `merge_evidence.check_evidence` and the stack-prefix predicate are updated in the
    same PR.
  - The values `current`, `rebased`, and `stale` keep their meanings.
  - `add-orchestrator-adjudication-review-gate` gets its design coordination note
    updated to the new signature.
- **Legacy records: `current`, never `rebased`.**
  - A stored binding or evidence record that lacks `merge_base_sha` predates pinning,
    so its patch-id may belong to a different head.
  - Such a record still classifies `current` when its head equals the live head. That
    match needs no patch-id, and that head really was reviewed.
  - It never classifies `rebased`, so a moved head is re-reviewed or re-verified.
  - In-flight plans and in-flight Gate.MERGE evidence keep working for unchanged
    heads.
- **Every author identity.**
  - `_identity_from_commit` returns every identity on a commit:
    - every recognised `*-Session:` trailer;
    - every `Co-Authored-By:` line whose name or noreply address maps to a known
      vendor lane (Claude, Codex/OpenAI, Grok/xAI, Gemini, Antigravity, Pi).
  - A co-author identity without a session in the same commit is recorded with
    `session_id: null`. The existing rule then rejects a same-vendor reviewer.
  - An unrecognised co-author stays human.
  - `pi` gets no family entry in `shared/model_independence.py`, on purpose: it is
    multi-family and only a model id names its family. It is excluded by vendor, and
    `same_family` stays undetermined.
- **Gate before mutate.**
  - The live-head gate (a full 40-hex head SHA must be readable) runs before
    `refresh_branch`.
  - After a refresh, execution re-reads the head. Any later review or currency
    decision uses a revision pinned to that new head.
- **Vendors review the pinned diff.**
  - Through the existing `build_review_prompt(diff_command=...)` seam, the prompt's
    diff command becomes `git diff <merge_base_sha> <head_sha>`, the revision that
    execution pinned before dispatch.
  - The prompt's file list comes from the same SHA pair.
  - Vendors run in the repository checkout, which shares the object store the fetch
    wrote.
  - Head motion during dispatch, including A→B→A, can no longer change what was
    reviewed.
  - The endpoint comparison stays, as the guard against binding a review to a head
    that is no longer live.

## Non-Functional Requirements

| Attribute | Metric | Target | Verified by (phase) |
|-----------|--------|--------|---------------------|
| Correctness | Bindings or evidence whose `patch_id` is not the patch-id of `git diff merge_base_sha head_sha` | 0, pinned by construction. A race test pushes between every pair of reads in the fake | Unit + CI |
| Resilience | Outcome when fetch, merge-base, or patch-id fails | Fails closed: no `rebased` reuse and no fresh binding; the node stays pending with a named reason | Unit |
| Performance | Added wall time per node for `pin_revision` (fetch + diff + patch-id) on this repo | ≤ 5 s p95 on a warm object store; skipped when the head is unchanged and no review is needed | Manual timing during validate-feature |
| Compatibility | Stored records without `merge_base_sha` | `current` on an equal head, otherwise `stale`; never `rebased`; never a crash | Unit |
| Operability | Kernel checks out, commits to, or pushes the PR branch | Never: fetch into the object store only | Existing no-checkout guard test, extended to `pin_revision` |

## Approaches Considered

### Approach 1: Pinned revision value object (Recommended)

Resolve the PR once into a `PinnedRevision` produced by a single function, and make
`bind`, `verdict_currency`, the review predicate, the evidence check, and the vendor
prompt consume that object. The patch-id is computed locally from the fetched SHA
pair.

- **Pros**
  - A mismatched pair cannot be produced: `bind` accepts only a revision, and
    currency refuses a live revision for a different head. This is the class of bug
    behind finding 1 and the two newer readers.
  - One fix closes findings 1 and 4, the reuse-path gap, and both #784 readers.
  - Reuses the locally computed `git diff` that `merge_evidence.head_evidence` already
    uses, and the `review_worker.py:364` pattern.
  - Needs no `gh` feature that 2.45 lacks: there is no `baseRefOid`, so the merge base
    is computed locally.
- **Cons**
  - Changes the signatures of `bind`, `verdict_currency`, the predicate, and
    `check_evidence`. The adjudication change's design note must be amended.
  - Legacy records lose `rebased` reuse once.
  - Needs network fetches of PR refs.
- **Effort:** M

### Approach 2: Fix the scalar call sites

Keep every signature and compute a pinned patch-id at each call site, passing the
reviewed head explicitly.

- **Pros**
  - Smallest diff.
  - No interface change, so the adjudication change needs no rework.
- **Cons**
  - Nothing structural prevents the next call site from pairing a head with an
    unpinned patch-id again. #784 added two such sites within weeks.
  - The vendor prompt still needs its own separate fix for finding 4.
- **Effort:** S

### Approach 3: GitHub compare API

Read the pinned diff from `gh api repos/{o}/{r}/compare/<base>...<sha>`, using the
diff media type, instead of fetching objects.

- **Pros**
  - Pinned by URL.
  - Needs no local objects and no network fetch of refs.
- **Cons**
  - The compare API truncates large diffs (about 300 files), which would silently
    produce a wrong patch-id.
  - Its hunk format is not guaranteed to match local `git diff`, so `--stable`
    patch-ids could differ from the evidence that `head_evidence` records locally.
  - Vendors would still need a way to read the same content.
- **Effort:** M

### Selected Approach

**Approach 1: Pinned revision value object**, selected at Gate 1 (2026-12-22). The
operator chose it together with the interface change and the matching update to
`add-orchestrator-adjudication-review-gate`.

- Approach 2 is rejected: two new unpinned readers appeared within weeks. That is
  direct evidence that fixing call sites one at a time does not hold.
- Approach 3 is rejected at discovery, in favour of a local fetch and `git diff`.

The drift check at Gate 1 made three refinements:

- the scope adds the two #784 readers;
- legacy records are allowed `current` but never `rebased`, rather than counted
  wholly stale;
- `pi` stays out of the family table.

## Impact

- **Affected specs:** `merge-pull-requests`, delta at
  `specs/merge-pull-requests/spec.md`. It MODIFIES these requirements:
  - Verdict Binding and Currency
  - Reviewer Independence
  - Head-Pinned Merge
  - Plan-Driven Single-PR Execution (ordering)

  It ADDS the requirement "Pinned Review Revision".
- **Affected code** (`skills/merge-pull-requests/scripts/`):
  - `verdict_binding.py`: `PinnedRevision`, `pin_revision`, `bind`, currency,
    identities
  - `execute_plan.py`: the seam, the ordering, the fresh and reuse paths, the
    stack-prefix live view
  - `vendor_review.py`: the pinned diff command and file list
  - `merge_evidence.py`: shared diff routine, `merge_base_sha`, `check_evidence`
  - `merge_pr.py`: verified-head check
  - `stack_prefix.py`: predicate call
  - their tests in `scripts/tests/` and `skills/tests/merge-pull-requests/`
- **Coordinated changes:**
  - `add-orchestrator-adjudication-review-gate`: `design.md` D5 coordination note
    updated to the new `verdict_currency(binding, live_head_sha, live_revision)`
    signature.
  - `judge-multi-vendor-review-eligibility-for-pull-requests`: overlaps only at the
    file level in `vendor_review.py`; its eligibility code is not touched.
  - `scope-active-agent-guard-to-overlap` and
    `triage-merge-review-threads-by-required-response`: textual overlap in
    `execute_plan.py`. Whichever lands second rebases.
  - `skills/autopilot/scripts/autopilot.py:2006` calls `head_evidence` unchanged. The
    only change is one new key in its output.
- **Architecture layer:** Governance (merge gate) and Trust (reviewer independence).
- **Rollback:** revert the PR. Records written with `merge_base_sha` carry a superset
  of the legacy fields, so the reverted code reads them. The reverted code would again
  trust unpinned patch-ids, which is the bug.
