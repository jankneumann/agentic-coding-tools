# Verified-Head Merge

When autopilot's Gate.MERGE was approved, the change's `loop-state.json`
holds `goal_gate.evidence.verified_head`: the head SHA and patch-id the human
authorized ([merge evidence](../../autopilot/references/merge-evidence.md)).

`merge_pr.py merge <pr> --validation-report openspec/changes/<id>/validation-report.md`
reads that file from the same directory (or from `--loop-state <path>`) and
compares it with the live PR before merging:

| Live PR | Result |
|---|---|
| Same head SHA | Merges, pinned to that head. |
| New head, same patch-id (rebased) | Merges, pinned to the live head. |
| Different patch-id | Refuses: `verified head mismatch: authorized <sha> (patch-id <id>), live <sha> (patch-id <id>)`. |
| Loop state unreadable | Refuses (fails closed). |
| No `verified_head` | Merges as before (`verified_head.status = absent`). |

The refusal is not bypassed by `--force` or `--force-approval`. To merge the
new diff, re-authorize it: run autopilot's `gate-check --gate merge` again
from the change worktree and answer it.

The direct `gh pr merge` fallback performs none of these checks, so use it
only when the gate passed in step 2.5a and the loop state records no
`verified_head`.
