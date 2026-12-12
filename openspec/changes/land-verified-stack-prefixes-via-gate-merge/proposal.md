# Land verified stack prefixes via Gate.MERGE

> Parent roadmap: `verification-enforcement-discipline` (item `ri-03`)
> Change ID: `land-verified-stack-prefixes-via-gate-merge`
> Effort: M
> Priority: 2
> Depends on: `ri-01` `bind-merge-verdicts-to-head-sha-and-patch-id` (merged)

## Why

ri-01 bound every merge verdict to the PR head SHA and its `git patch-id`, but
two merge paths still cannot prove they merge what was verified.

1. **Stacks merge node by node, not as a verified prefix.**
   - `execute_plan.py --execute PLAN --pr N` handles exactly one node. Its
     prerequisite check (`definition.depends_on` must be `merged`) stops an
     upper node from merging *before* a lower one, but nothing answers "which
     part of this stack is safe to land right now?".
   - Asked to land a node whose stored verdict is missing or stale,
     `execute_node` dispatches a fresh vendor review in the middle of the
     merge loop. An operator who wanted "land what was verified" gets
     "review and maybe merge everything" instead.
2. **Autopilot's merge authorization names no head.**
   - `autopilot.record_merge_authorization` writes
     `goal_gate.evidence = {merge_authorized, pr_url}`. A human approves
     Gate.MERGE for a PR URL, not for a commit.
   - `/cleanup-feature` step 3 calls `merge_pr.py merge` without
     `--match-head-commit` and with no idea which head was authorized. A
     commit pushed after the approval merges unverified.
   - ri-01 explicitly deferred this: "Routing /cleanup-feature and autopilot
     Gate.MERGE merges through the vendor gate … That is ri-03."

## What Changes

- **Stack-prefix planner (new pure module).**
  `skills/merge-pull-requests/scripts/stack_prefix.py` orders a stack (a top
  node plus its transitive `depends_on` ancestors), classifies each unmerged
  node with ri-01's total predicate (`vendor_review_block_reason` plus
  `independence_violation`, live head SHA and patch-id), and returns the
  longest contiguous prefix of valid nodes, the first invalid node as
  `blocked` with its reason, and the rest as `unreached`.
- **`execute_plan.py --land-stack TOP`.** Mutually exclusive with `--pr`.
  `--dry-run` prints the prefix plan and changes nothing. Without it, the
  command runs `execute_node` on prefix nodes only, in order, and stops at the
  first node that does not merge. The blocked node is never reviewed or merged
  by this command. Running it is an explicit operator decision, like `--pr`.
- **Verified-head evidence at Gate.MERGE.** A new helper
  (`skills/merge-pull-requests/scripts/merge_evidence.py`) computes
  `{head_sha, patch_id, base, bound_at}` for the change's branch. The
  `git patch-id` excludes autopilot's own bookkeeping files (`loop-state.json`,
  `dispatch-results/`) so recording a gate answer does not invalidate the
  evidence. `runner.py gate-check --gate merge` adds it to the gate context,
  so the human sees the head they are authorizing. `gate-answer --decision
  approved` copies it into `goal_gate.evidence.verified_head`. The in-process
  `_phase_submit_pr` does the same.
- **`/cleanup-feature` refuses a changed head.** `merge_pr.py merge` reads
  `loop-state.json` next to the `--validation-report`, or the path given in a
  new `--loop-state` option. When that file holds `verified_head` evidence,
  `merge_pr.py` compares it with the live PR head and diff using ri-01's
  `verdict_currency`:
  - `stale` (the patch-id differs) → refuse, naming both short SHAs. `--force`
    does not bypass this.
  - `current` or `rebased` → merge pinned to the live head with
    `--match-head-commit`.
  - No evidence → today's behaviour, plus a note in the result.
- **SKILL.md edits are line-neutral.** Changed lines are rewritten in place
  and point to new `references/` pages:
  - cleanup-feature `references/verified-head-merge.md`
  - autopilot `references/merge-evidence.md`
  - merge-pull-requests `references/stack-prefix.md`

  Guard tests pin the line counts.

## Non-Goals

- Autopilot merging anything. The loop still stops at Gate.MERGE, and the
  `merge` posture stays `block`. `--land-stack` is never called by autopilot.
- Changing the ri-01 binding shape, currency rule, or `verdict_binding.py`.
- Making squash-merged stacks keep their verdicts. Squashing a lower node
  rewrites the upper node's diff against `main`. Its patch-id then changes,
  and the upper node fails closed to `blocked` until it is re-reviewed. The
  rebase strategy (the OpenSpec default) preserves patch-ids.
- Checking that the authorized head equals the VALIDATE commit. The goal gate
  already owns validation freshness.
- New skills, autonomy defaults that bypass gates, correction mining.

## Acceptance Outcomes

1. Given a stack whose third node lacks a valid verdict, the merge plan lands
   only the first two nodes and reports the third as blocked with its reason.
2. Autopilot's Gate.MERGE evidence records the verified head SHA and patch-id,
   and /cleanup-feature refuses to merge when the live head's patch-id differs.
3. Autopilot never merges on its own; the human merge gate is unchanged, and
   autopilot and cleanup SKILL.md edits are line-neutral or go into references/.

## Impact

- Specs: `merge-pull-requests` (stack prefix landing, verified-head merge
  refusal), `skill-workflow` (Gate.MERGE verified-head evidence).
- Code:
  - `skills/merge-pull-requests/scripts/{stack_prefix,merge_evidence}.py` (new)
  - `execute_plan.py`, `merge_pr.py`
  - `skills/autopilot/scripts/{autopilot,runner}.py`
- Docs: three `references/` pages; line-neutral SKILL.md edits in autopilot,
  cleanup-feature, and merge-pull-requests.
