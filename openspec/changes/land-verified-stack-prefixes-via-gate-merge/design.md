# Design: Land verified stack prefixes via Gate.MERGE

## Context

ri-01 (`bind-merge-verdicts-to-head-sha-and-patch-id`, archived 2026-11-28)
gave `merge-pull-requests` one currency rule:

- `verdict_binding.verdict_currency(binding, live_head_sha, live_patch_id)`
  classifies a verdict as `current`, `rebased` or `stale`.
- `execution_safety.vendor_review_block_reason` is a total predicate over a
  stored review.

This change reuses both. It adds no second patch-id or currency
implementation.

## Decisions

### D1. The stack prefix is computed by a pure function before any merge

`stack_prefix.plan_stack_prefix(plan, top_pr, live)` takes these inputs:

- `plan`: a loaded merge plan (schema 1.2).
- `top_pr`: the top node of the stack.
- `live`: `{pr: {head_sha, patch_id, author}}`, gathered by the caller.

The function returns
`{top, stack, merged, land, blocked, unreached}`.

- **Stack order.** The stack is the top node plus every transitive
  `depends_on` ancestor. They are ordered topologically, with plan node order
  as the tie-break so the result is deterministic. Nodes whose `outcome` is
  already `merged` go to `merged` and are skipped.
- **Classification.** Each remaining node is classified in order. The first
  node that is not landable becomes `blocked` with a reason, and every later
  node becomes `unreached`. A node is landable when all of these hold:
  - its outcome is `pending` or `in_progress`, not `closed`, `failed` or
    `deferred`;
  - its live head SHA is a full SHA (fail closed);
  - it is either a cheap-path automation node (`kind == automation` or
    `remediation_skill == none`, mirroring `execute_node`, which waives
    review by policy there), or its stored `vendor_verdict` passes
    `vendor_review_block_reason`. That check uses the live head, the live
    patch-id (looked up only when the head moved, exactly as `execute_node`
    does). Stored waivers are not consulted for reviewed nodes:
    `execute_node` honours a stored operator waiver only on a replay of the
    same claim, so counting one would promise a landing execution would not
    deliver. Waive a node with `--pr <n> --waive-review` first;
  - `independence_violation` over the binding plus the live author returns
    `None`.

  A missing verdict blocks with the predicate's own reason: "no vendor review
  result and no review waiver recorded".
- **Why pure.** The acceptance outcome is about which nodes land, and a pure
  function makes that testable without `gh`. Live data is gathered by a thin
  adapter in `execute_plan.py`.

### D2. `--land-stack` only ever executes prefix nodes

`execute_plan.py --execute PLAN --land-stack TOP` works in two steps.

1. It computes D1 from the plan and live data.
2. It calls `execute_node` for each `land` node in order, passing the
   operator's `--approve-gate`, `--proposal-accepted` and `--claim-id`.

Execution stops at the first node whose outcome is not `merged`. That node
becomes `blocked` with the `execute_node` reason, and the rest of the prefix
plus the D1 `blocked` node become `unreached`.

- **Blocked nodes are never touched.** The D1 `blocked` node is never handed
  to `execute_node`, so this command never dispatches a fresh review for it.
- **No review dispatch at all.** Prefix nodes run with a `review_vendor` that
  refuses instead of dispatching. A verdict that goes stale between planning
  and execution therefore blocks its node; it never starts a new review.
- **Dry run.** `--dry-run` stops after step 1.
- **Exit status.** Exit 0 iff no node is blocked, i.e. the whole stack is
  landed or (in a dry run) landable. Otherwise the exit status is 2.
- **Flags.** `--waive-review` is refused with `--land-stack`: a waiver is a
  per-PR decision. Use `--pr`.

Downstream nodes are marked `needs_revalidation` by `_mark_downstream` when a
lower node merges. `execute_node` already refreshes them, and the binding is
carried as `rebased` when the diff is unchanged.

### D3. Verified-head evidence excludes autopilot bookkeeping from the patch-id

`merge_evidence.head_evidence(repo, base, head, change_id)` returns
`{head_sha, patch_id, base, bound_at, excluded}`.

- **What is hashed.** `patch_id` is `git patch-id --stable` over
  `git diff $(merge-base base head) head`, with the file sections for
  `openspec/changes/<change-id>/loop-state.json` and
  `openspec/changes/<change-id>/dispatch-results/**` stripped out.
- **Why strip them.** Answering Gate.MERGE writes `loop-state.json`. If that
  file is committed, the head SHA moves and the raw patch-id moves with it,
  so cleanup would refuse every autopilot merge.
- **Why stripping is safe.** Those files are runtime bookkeeping, not code. A
  change to anything else, including other files in the change directory,
  still changes the patch-id.
- **Live side.** `merge_evidence.diff_patch_id(diff_text, change_id)` applies
  the same strip to `gh pr diff` output.
- **Same algorithm on both sides.** Both sides call ri-01's
  `patch_id_from_diff`. `gh pr diff` and `git diff merge-base..head` produce
  the same file hunks, and `--stable` patch-ids ignore the `index` header
  lines that may differ between them.

### D4. The merge gate shows the head it authorizes; the answer records it

- **`gate-check --gate merge`.** When the `--context` pairs carry no
  `verified_head_sha`, `runner.py gate-check --gate merge` computes D3 for
  the worktree HEAD against `origin/<base>` (default base `main`, falling
  back to the local `main` ref). It adds `verified_head_sha`,
  `verified_patch_id` and `verified_base` to the gate context before
  evaluation, so the pending request shows the human the exact head they are
  authorizing.
- **Approved answer.** `gate-answer --gate merge --decision approved` passes
  the pending context to
  `record_merge_authorization(state, pr_url, verified_head=...)`, which
  writes `goal_gate.evidence.verified_head = {head_sha, patch_id, base,
  bound_at}` alongside `merge_authorized` and `pr_url`.
- **In-process loop.** `_phase_submit_pr` builds the same context through the
  same helper (`autopilot.verified_head_context`).
- **Cross-skill import.** Autopilot loads `merge_evidence.py` by file path
  (`importlib`, from `<skill-base-dir>/../merge-pull-requests/scripts/`).
  That module *appends* its own directory to `sys.path` to import
  `verdict_binding`, so no autopilot module can be shadowed.
- **Fail closed.** If evidence cannot be computed (not a git repo, no base
  ref), the context carries `verified_head_error`. The authorization is
  recorded without `verified_head`, and cleanup then falls back to the
  no-evidence path. The gate itself is unchanged; `merge` stays `block`.
- **Re-authorizing a moved head.** Run `gate-check --gate merge` again. The
  evidence is recomputed, and the posture asks the human again.

### D5. Cleanup enforces the evidence inside `merge_pr.py`

- **Where the evidence is read.** `merge_pr.merge_pr(..., loop_state=None)`
  reads `goal_gate.evidence.verified_head`. The file is `loop_state` when
  given, otherwise `<report.parent>/loop-state.json` when
  `--validation-report` names a `validation-report.md`. This mirrors how
  `_check_pre_merge_gate` derives `--change-dir`. The change id is the
  loop-state `change_id`.
- **Comparison.** With evidence present, `merge_pr` compares it to the live
  head (`validate_pr` → `head_sha`) and the live stripped patch-id
  (`gh pr diff`). It does this through
  `verdict_currency({"head_sha", "patch_id"}, live_head, live_pid)`:
  - `stale` → `success: False`,
    `reason: "verified head mismatch: authorized <sha7> (patch-id <pid7>), live <sha7> (patch-id <pid7|unknown>)"`,
    and `verified_head` evidence in the result. A dry run reports
    `would_merge: False`. `--force` (validation gate) and `--force-approval`
    do not bypass it.
  - `current` or `rebased` → the merge is pinned with
    `expected_head_sha=<live head>`, so a push between check and merge fails
    as `head_mismatch`.
  - **No evidence** (no loop-state, or no `verified_head`) → unchanged
    behaviour. The result carries
    `verified_head: {"status": "absent", ...}` so the gap is visible.
- **Why this location.** Putting the check in `merge_pr.py` rather than in
  SKILL.md prose makes it executable and testable, and `merge_with_pipeline`
  inherits it.
- **The direct `gh pr merge` fallback.** Cleanup-feature's fallback line
  keeps its place. It is rewritten in place to say it skips this check, so it
  must not be used when loop-state carries Gate.MERGE evidence.

### D6. SKILL.md line budgets are pinned by tests

These lines are rewritten in place:

- the autopilot "Autopilot never merges" paragraph lines;
- the cleanup-feature step 3 fallback comment;
- the merge-pull-requests Step 3 merge bullet.

Each points to a new references page. `skills/tests/*/test_skill_md.py`-style
guards assert the line counts: autopilot 1062, cleanup-feature 764,
merge-pull-requests 1128. They also assert that each referenced page exists.

## Alternatives considered

- **Reuse `vendor_verdict` bindings as the Gate.MERGE evidence.** Rejected.
  Autopilot's IMPL_REVIEW verdicts are not ri-01 bindings: they have no
  reviewers or author tuple, and forcing that shape would fake an
  independence record. The evidence binds only what the human authorized: a
  head SHA plus patch-id.
- **Hash the raw PR diff without stripping bookkeeping.** Rejected. Every
  committed gate answer would invalidate the evidence (D3).
- **Make `--land-stack` dispatch review for the first unreviewed node and
  keep going.** Rejected. That is today's per-node behaviour, and acceptance
  outcome 1 requires the third node to be reported blocked, not reviewed.
- **Enforce the head check in cleanup-feature SKILL.md prose.** Rejected. It
  is not testable, and outcome 3 caps SKILL.md growth.

## Risks

- **Squash merges in a stack.** Squash-merging a lower node changes the upper
  nodes' patch-ids, so they become `blocked` (stale) until they are
  re-reviewed. This fails closed and is documented in
  `references/stack-prefix.md`.
- **Cost of `gh pr diff`.** `merge_pr` makes one extra `gh pr diff` call, and
  only when evidence exists.
