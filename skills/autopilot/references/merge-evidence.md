# Merge Evidence: the Verified Head

Autopilot never merges. The Gate.MERGE answer authorizes **one diff**, and the
authorization names it, so `/cleanup-feature` can refuse a PR whose diff moved
after the human said yes.

## What the gate shows

`runner.py gate-check <change-id> --gate merge` computes, when the caller
passes no `verified_head_sha`:

| Context key | Value |
|---|---|
| `verified_head_sha` | The worktree `HEAD` commit. |
| `verified_merge_base_sha` | `merge-base(base, HEAD)`. Without it a record matches only an unchanged head. |
| `verified_patch_id` | `git patch-id --stable` of `merge-base(base, HEAD)..HEAD`, excluding this change's `loop-state.json` and `dispatch-results/`. |
| `verified_base` | `origin/main`, or `main` when there is no remote-tracking ref. |
| `verified_bound_at` | UTC timestamp. |

Excluding the loop bookkeeping keeps the patch-id stable when the run commits
`loop-state.json` after the answer. If the evidence cannot be computed, the
context carries `verified_head_error` instead and the gate is asked as before.

The in-process loop (`_phase_submit_pr`) builds the same context through
`autopilot.verified_head_context`. The merge gate's posture is unchanged
(`block`): nothing proceeds without a human answer.

## What the answer records

`gate-answer <change-id> --gate merge --decision approved` writes:

```json
"goal_gate": {"evidence": {
  "merge_authorized": true, "pr_url": "...",
  "verified_head": {"head_sha": "...", "merge_base_sha": "...", "patch_id": "...", "base": "origin/main", "bound_at": "..."}
}}
```

No `verified_head` is recorded when the context carried an error.

## How it is enforced

`merge_pr.py merge` reads `goal_gate.evidence.verified_head` from
`--loop-state`, or from `loop-state.json` next to `--validation-report`:

- same head → merge, pinned with `--match-head-commit`;
- different head, same patch-id (a rebase) → merge, pinned to the live head;
- different patch-id, or unreadable loop state → refuse; `--force` and
  `--force-approval` do not override it. Re-run `gate-check --gate merge` to
  authorize the new head.
- no evidence → unchanged behaviour.
