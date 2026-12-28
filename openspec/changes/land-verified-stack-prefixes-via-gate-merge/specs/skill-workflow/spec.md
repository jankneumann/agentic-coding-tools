## ADDED Requirements

### Requirement: Gate.MERGE Verified-Head Evidence

Autopilot's merge gate SHALL carry the head it authorizes. When the merge gate
is evaluated, its context SHALL include `verified_head_sha`,
`verified_patch_id` and `verified_base` for the change branch's HEAD, with the
patch-id computed over the diff against the merge-base with the base branch,
excluding the change's `loop-state.json` and `dispatch-results/` bookkeeping.
An approved merge answer SHALL record
`goal_gate.evidence.verified_head = {head_sha, patch_id, base, bound_at}`
alongside `merge_authorized` and `pr_url`. When the evidence cannot be computed
the context SHALL carry `verified_head_error` and the authorization SHALL be
recorded without `verified_head`. Autopilot SHALL NOT merge: the merge gate's
posture, prompt and stop-at-DONE behaviour are unchanged, and no autopilot code
path SHALL invoke a merge or stack-landing command.

<!-- Scenario ID: skill-workflow.merge-evidence-recorded -->
#### Scenario: Approved merge records the verified head

- **WHEN** the operator approves the pending merge gate
- **THEN** `goal_gate.evidence.verified_head.head_sha` SHALL equal the branch head shown in the gate context
- **AND** `goal_gate.evidence.verified_head.patch_id` SHALL equal the context's `verified_patch_id`

<!-- Scenario ID: skill-workflow.merge-evidence-bookkeeping-stable -->
#### Scenario: Committing loop-state does not change the evidence patch-id

- **WHEN** only the change's `loop-state.json` is modified and committed after the evidence was computed
- **THEN** the recomputed patch-id SHALL equal the recorded one

<!-- Scenario ID: skill-workflow.merge-gate-still-human -->
#### Scenario: The merge gate still asks a human

- **WHEN** the merge gate is evaluated under the default trust posture
- **THEN** the gate SHALL park awaiting a human answer and autopilot SHALL NOT merge

<!-- Scenario ID: skill-workflow.merge-skill-md-line-neutral -->
#### Scenario: SKILL.md edits are line-neutral

- **WHEN** this change's SKILL.md edits are applied
- **THEN** the autopilot, cleanup-feature and merge-pull-requests SKILL.md line counts SHALL be unchanged
- **AND** each new explanation SHALL live in a `references/` page linked from the rewritten line
