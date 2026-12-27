## MODIFIED Requirements

### Requirement: Gate.MERGE Verified-Head Evidence

Autopilot's merge gate SHALL carry the head it authorizes. When the merge gate
is evaluated, its context SHALL include `verified_head_sha`,
`verified_merge_base_sha`, `verified_patch_id` and `verified_base` for the
change branch's HEAD, with the patch-id computed over the diff against the
merge-base with the base branch, excluding the change's `loop-state.json` and
`dispatch-results/` bookkeeping. An approved merge answer SHALL record
`goal_gate.evidence.verified_head = {head_sha, merge_base_sha, patch_id, base, bound_at}`
alongside `merge_authorized` and `pr_url`. When the evidence cannot be computed
the context SHALL carry `verified_head_error` and the authorization SHALL be
recorded without `verified_head`. Autopilot SHALL write `loop-state.json` under
the same advisory lock that `merge_pr.py` uses, with an atomic replace. When the
file on disk holds a valid `verified_head` chain that extends the one in memory,
the save SHALL keep the on-disk chain, so that a version appended by
`merge_pr.py` is never lost. Autopilot SHALL NOT merge: the merge gate's
posture, prompt and stop-at-DONE behaviour are unchanged, and no autopilot code
path SHALL invoke a merge or stack-landing command.

<!-- Scenario ID: skill-workflow.merge-evidence-recorded -->
#### Scenario: Approved merge records the verified head

- **WHEN** the operator approves the pending merge gate
- **THEN** `goal_gate.evidence.verified_head.head_sha` SHALL equal the branch head shown in the gate context
- **AND** `goal_gate.evidence.verified_head.patch_id` SHALL equal the context's `verified_patch_id`
- **AND** `goal_gate.evidence.verified_head.merge_base_sha` SHALL equal the context's `verified_merge_base_sha`

<!-- Scenario ID: skill-workflow.merge-evidence-survives-rebase -->
#### Scenario: Recorded evidence survives a pure rebase

- **WHEN** the branch is rebased after approval and its diff is unchanged
- **THEN** the shared currency rule SHALL classify the recorded evidence `rebased`, not `stale`

<!-- Scenario ID: skill-workflow.merge-evidence-bookkeeping-stable -->
#### Scenario: Committing loop-state does not change the evidence patch-id

- **WHEN** only the change's `loop-state.json` is modified and committed after the evidence was computed
- **THEN** the recomputed patch-id SHALL equal the recorded one

<!-- Scenario ID: skill-workflow.loop-state-save-keeps-appended-versions -->
#### Scenario: A later autopilot save keeps a version appended by merge_pr

- **WHEN** `merge_pr.py` appends a version to the on-disk evidence chain and autopilot then saves a state loaded before that append
- **THEN** the saved `loop-state.json` SHALL still contain the appended version

<!-- Scenario ID: skill-workflow.merge-gate-still-human -->
#### Scenario: The merge gate still asks a human

- **WHEN** the merge gate is evaluated under the default trust posture
- **THEN** the gate SHALL park awaiting a human answer and autopilot SHALL NOT merge

<!-- Scenario ID: skill-workflow.merge-skill-md-line-neutral -->
#### Scenario: SKILL.md edits are line-neutral

- **WHEN** this change's SKILL.md edits are applied
- **THEN** the autopilot, cleanup-feature and merge-pull-requests SKILL.md line counts SHALL be unchanged
- **AND** each new explanation SHALL live in a `references/` page linked from the rewritten line
