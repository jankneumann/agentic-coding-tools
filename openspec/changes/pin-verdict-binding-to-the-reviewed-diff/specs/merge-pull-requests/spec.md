## ADDED Requirements

### Requirement: Pinned Review Revision

Every patch-id that the skill stores or compares SHALL be computed from a pinned
revision: a head SHA, the merge base of that head with the PR's base branch, and
`git patch-id --stable` over `git diff <merge_base_sha> <head_sha>`, all resolved
from objects fetched into the local object store for that exact head SHA. A single
function SHALL produce the pinned revision. It SHALL fetch `refs/pull/<n>/head` and
the base branch without checking out, committing to, or pushing the PR branch, and
SHALL verify that the requested head SHA is present before diffing. It SHALL return
no revision when the fetch, the head lookup, the merge-base, or the diff fails. The
skill SHALL NOT compute a patch-id from `gh pr diff` or any other read whose head is
not named by SHA. Paths excluded from a patch-id, such as change bookkeeping in
verified-head evidence, SHALL be removed from the pinned diff and not from a
separately read diff.

<!-- Scenario ID: merge-pull-requests.pinned-revision-names-its-head -->
#### Scenario: A pinned revision describes exactly the head it names

- **WHEN** the pinned revision is computed for head SHA `A` while the PR head has already moved to `B`
- **THEN** the revision's `head_sha` SHALL be `A`
- **AND** its `patch_id` SHALL equal the patch-id of `git diff <merge_base_sha> A`, not of `B`

<!-- Scenario ID: merge-pull-requests.pinned-revision-fails-closed -->
#### Scenario: An unresolvable revision yields no revision

- **WHEN** the fetch fails, the requested head SHA is absent after the fetch, or no merge base exists
- **THEN** the function SHALL return no revision
- **AND** no binding SHALL be written and no currency SHALL classify `rebased` from it

<!-- Scenario ID: merge-pull-requests.pinned-revision-no-checkout -->
#### Scenario: Pinning never touches the PR branch

- **WHEN** the pinned revision is computed
- **THEN** the git operations SHALL be limited to fetch, object lookup, merge-base, and diff
- **AND** SHALL NOT include checkout, commit, or push

## MODIFIED Requirements

### Requirement: Verdict Binding and Currency

Every review result that execution stores in `state.vendor_verdict` SHALL carry
a verdict binding recording `head_sha`, `merge_base_sha`, and `patch_id`, all
taken from one pinned revision (see Pinned Review Revision) of the head that was
reviewed, together with `reviewer` (`vendor`, `family`, `model`, `agent_id` per
successful reviewer), `author` (`login`, `vendor`, `session_id`, each `null` when
it cannot be derived), `authors`, and `bound_at`. A binding SHALL be constructed
only from a pinned revision, never from a separately supplied head and patch-id. A
single pure function SHALL classify a stored binding or verified-head evidence
record against the live head SHA and a live pinned revision. It SHALL return
`current` when the stored head SHA equals the live head SHA. It SHALL return
`rebased` only when the head differs, the stored record carries `merge_base_sha`,
the live revision is present and names the live head SHA, and both patch-ids are
known and equal. It SHALL return `stale` otherwise. A record that lacks
`merge_base_sha` predates pinning and SHALL classify `current` or `stale`, never
`rebased`. A `stale` verdict SHALL block the merge with a reason of the form
`stale verdict: reviewed <sha7>, live <sha7>`.

<!-- Scenario ID: merge-pull-requests.verdict-current -->
#### Scenario: Unchanged head is current

- **WHEN** the binding's `head_sha` equals the live PR head SHA
- **THEN** currency SHALL be `current`

<!-- Scenario ID: merge-pull-requests.verdict-rebased -->
#### Scenario: A rebase with an identical diff keeps the verdict

- **WHEN** a branch is rebased onto a moved base so its head SHA changes but its diff is identical
- **AND** the stored binding carries `merge_base_sha` and the live revision is pinned to the live head
- **THEN** currency SHALL be `rebased`
- **AND** execution SHALL accept the stored verdict without re-dispatching vendor review

<!-- Scenario ID: merge-pull-requests.verdict-stale -->
#### Scenario: A changed diff makes the verdict stale

- **WHEN** a commit that changes the diff is pushed after the verdict was bound
- **THEN** currency SHALL be `stale`
- **AND** the blocking reason SHALL name the reviewed and live short SHAs

<!-- Scenario ID: merge-pull-requests.verdict-unbound-stale -->
#### Scenario: An uncomputable patch-id is stale

- **WHEN** the head SHA differs and either the stored patch-id is missing or no live revision could be pinned
- **THEN** currency SHALL be `stale`

<!-- Scenario ID: merge-pull-requests.push-race-cannot-launder-a-review -->
#### Scenario: A push during binding cannot pair one head with another head's diff

- **WHEN** a review of head `A` completes and head `B` is pushed before the binding is written
- **THEN** the binding SHALL record `A`'s patch-id, computed from the revision pinned to `A`
- **AND** a later execution with `B` live SHALL classify the verdict `stale` unless `B`'s pinned diff is identical to `A`'s

<!-- Scenario ID: merge-pull-requests.live-revision-for-other-head-stale -->
#### Scenario: A live revision for a different head is not evidence

- **WHEN** the live revision's `head_sha` differs from the live head SHA passed alongside it
- **THEN** currency SHALL NOT be `rebased`

<!-- Scenario ID: merge-pull-requests.legacy-record-never-rebased -->
#### Scenario: A pre-pinning record is current or stale, never rebased

- **WHEN** a stored binding or verified-head evidence record has no `merge_base_sha`
- **THEN** currency SHALL be `current` when its head SHA equals the live head SHA
- **AND** SHALL be `stale` otherwise, even when its patch-id equals the live patch-id

### Requirement: Reviewer Independence

Vendor review dispatch SHALL exclude both `claude_code` and every vendor among
the PR's author identities. Independently of dispatch, the review predicate SHALL
reject a verdict when any successful reviewer's `(vendor, agent_id)` equals an
author identity's `(vendor, session_id)`, and SHALL reject it when a successful
reviewer's vendor equals an author identity's vendor while that identity's
session is unknown. A reviewer in the same model family as an author but with a
different identity SHALL be accepted and recorded as `same_family: true`. The
author identities SHALL be derived from the PR author login and from every
`*-Session:` trailer and every recognised `Co-Authored-By:` line of every commit
in the PR. A single commit SHALL contribute every identity it carries, not only
the first. A `Co-Authored-By:` line SHALL be recognised when its name or noreply
address maps to a known vendor lane (`claude_code`, `codex`, `grok`, `gemini`,
`antigravity`, `pi`). It SHALL contribute that vendor with `session_id: null`
unless the same commit carries a session trailer for that vendor. An unrecognised
co-author SHALL be treated as human. A vendor with no fixed model family, such as
`pi`, SHALL still be excluded and rejected by vendor, and its family SHALL be
taken from the reviewer's model id only.

<!-- Scenario ID: merge-pull-requests.self-review-rejected -->
#### Scenario: A self-review is rejected

- **WHEN** a successful reviewer's `(vendor, agent_id)` equals the author's `(vendor, session_id)`
- **THEN** the predicate SHALL block the merge with a reason naming the independence violation

<!-- Scenario ID: merge-pull-requests.unknown-author-same-vendor-rejected -->
#### Scenario: Same vendor with unknown author session is rejected

- **WHEN** a successful reviewer's vendor equals the author's vendor and the author `session_id` is `null`
- **THEN** the predicate SHALL block the merge because independence cannot be shown

<!-- Scenario ID: merge-pull-requests.earlier-commit-author-rejected -->
#### Scenario: A reviewer that authored an earlier commit is rejected

- **WHEN** the PR has two commits from different author sessions
- **AND** a successful reviewer's `(vendor, agent_id)` equals the session of the earlier commit
- **THEN** the predicate SHALL block the merge on independence

<!-- Scenario ID: merge-pull-requests.same-family-recorded -->
#### Scenario: A same-family reviewer is accepted and recorded

- **WHEN** a successful reviewer shares the author's model family but not its identity
- **THEN** the predicate SHALL NOT block on independence
- **AND** the binding SHALL record `same_family: true`

<!-- Scenario ID: merge-pull-requests.multi-trailer-commit-all-identities -->
#### Scenario: Every session trailer on one commit counts

- **WHEN** one commit carries both `Claude-Session:` and `Codex-Session:` trailers
- **THEN** the author identities SHALL include both `claude_code` and `codex`
- **AND** dispatch SHALL exclude `codex`, and a successful `codex` reviewer SHALL be rejected on independence

<!-- Scenario ID: merge-pull-requests.vendor-coauthor-recognised -->
#### Scenario: A known-vendor co-author is an author identity

- **WHEN** a commit carries `Co-Authored-By: Codex <noreply@openai.com>` and no `Codex-Session:` trailer
- **THEN** the author identities SHALL include `codex` with `session_id: null`
- **AND** a successful `codex` reviewer SHALL be rejected because independence cannot be shown

<!-- Scenario ID: merge-pull-requests.human-coauthor-ignored -->
#### Scenario: An unrecognised co-author stays human

- **WHEN** a commit carries `Co-Authored-By:` naming a person with no vendor mapping
- **THEN** no vendor identity SHALL be derived from that line
- **AND** dispatch exclusions SHALL be unchanged by it

### Requirement: Head-Pinned Merge

The merge operation SHALL pass the live head SHA that the review predicate
evaluated to GitHub as `--match-head-commit <sha>`, on both the direct
`gh pr merge` path and the merge-queue path, so a push between the check and
the merge makes the merge fail instead of landing unreviewed code. Live PR
status SHALL include the head SHA (`headRefOid`). Execution SHALL NOT invoke the
merge without a valid live head SHA, on waived and verified paths alike. Before
vendor dispatch, execution SHALL pin a revision to the head SHA captured before
dispatch. It SHALL give vendors that revision's diff by SHA, never a command that
resolves the PR's current head, and SHALL take the prompt's file list from the
same revision. A vendor review SHALL be bound only to that pinned revision, and
only when the head is unchanged after dispatch.

<!-- Scenario ID: merge-pull-requests.merge-pinned -->
#### Scenario: The merge command is pinned to the checked head

- **WHEN** execution invokes the merge for a node whose live head SHA is `abc1234…`
- **THEN** the `gh pr merge` arguments SHALL include `--match-head-commit abc1234…`
- **AND** the merge-queue path SHALL pass the same SHA

<!-- Scenario ID: merge-pull-requests.merge-push-race-fails -->
#### Scenario: A push after the check fails the merge

- **WHEN** GitHub rejects the merge because the head no longer matches the pinned SHA
  (the merge response carries `head_mismatch: true`)
- **THEN** execution SHALL keep the node pending with a blocking reason naming the head mismatch
- **AND** SHALL NOT record `outcome: merged`

<!-- Scenario ID: merge-pull-requests.missing-live-head-blocks -->
#### Scenario: A missing live head SHA blocks the merge

- **WHEN** live PR status has no head SHA, or an empty one, for a node with a recorded waiver
- **THEN** execution SHALL keep the node pending with a blocking reason naming the missing head SHA
- **AND** SHALL NOT invoke the merge

<!-- Scenario ID: merge-pull-requests.head-moved-during-review-blocks -->
#### Scenario: A push during vendor review discards the review

- **WHEN** the head SHA read after vendor dispatch differs from the one read before it
- **THEN** the review SHALL NOT be bound
- **AND** the node SHALL stay pending with a blocking reason naming the head movement

<!-- Scenario ID: merge-pull-requests.vendor-prompt-pinned-diff -->
#### Scenario: Vendors read the pinned diff, not the live PR

- **WHEN** vendor review is dispatched for a revision pinned to head `A` with merge base `M`
- **THEN** the prompt's diff command SHALL be `git diff M A`
- **AND** SHALL NOT be `gh pr diff` or any command that resolves the PR's current head

<!-- Scenario ID: merge-pull-requests.unpinnable-head-no-dispatch -->
#### Scenario: A head that cannot be pinned is not reviewed

- **WHEN** no revision can be pinned for the pre-dispatch head
- **THEN** execution SHALL NOT dispatch vendor review
- **AND** the node SHALL stay pending with a blocking reason naming the unpinnable revision

### Requirement: Plan-Driven Single-PR Execution

The skill SHALL support executing a single PR from a plan with fresh context,
decoupled from the analysis round. Invoked as `--execute <plan> --pr <n>`,
execution SHALL re-check live PR and CI state (never trusting the snapshot
alone), including the live head SHA. It SHALL establish a valid live head SHA
before any branch refresh or other mutation of the PR. It SHALL then refresh the
branch if stale, and after a refresh SHALL re-read the live head SHA and make
every later review and currency decision against a revision pinned to that new
head. It SHALL skip merge-time `vendor_review.py` when the node's stored
`vendor_verdict` has currency `current` or `rebased` against the live PR, and
otherwise run vendor review. It SHALL merge using the node's strategy subject to
gate rules, and write the resulting `outcome` back to the plan. After a
successful merge, execution SHALL mark every downstream node depending on the
merged node for re-validation before it is executed.
Execution SHALL invoke helper scripts via canonical `skills/...` paths and
SHALL NOT rely on `.agents/skills`, `.claude/skills`, or other runtime mirrors.
File-tier execution SHALL run the skill's active-agent sync-point guard before
any refresh or merge side effect. It SHALL atomically persist an `in_progress`
claim before those side effects, serialize every same-host file-tier mutation
under the same lock, reject writes based on a stale plan revision or expected
node outcome, reject an unowned replay, and reconcile a claimed node from live
terminal GitHub state before prerequisite, human, or sync-point gates so a
crash after the remote merge cannot cause a duplicate merge or require the
prior approval to be supplied again. Every execution attempt SHALL recompute
live staleness even when the snapshot says `fresh`. After refreshing a
historically-overlapping PR, execution SHALL require a current CI merge base,
fresh passing CI, and a live mergeable state; historical overlap alone SHALL
NOT permanently block the refreshed PR. Every path to the merge operation,
including the skip path, SHALL pass through the same total review predicate:
the merge SHALL be blocked unless the node carries a bound, current-or-rebased,
independent consensus verdict with zero blocking findings, or a recorded
`review_waiver`. Dispatch failure, the absence of a consensus verdict, an
ineligible review without a waiver, a stale verdict, and a non-independent
verdict SHALL each block the merge. Execution SHALL NOT check out, commit, or
push to the PR branch.

#### Scenario: Executing one node updates the plan and flags downstream nodes

- **WHEN** the operator runs `--execute <plan> --pr <n>` and the merge succeeds
- **THEN** the node's `outcome` SHALL be set to `merged` in the plan
- **AND** every node with a dependency edge to `n` SHALL be flagged for re-validation
- **AND** a subsequent execution of a flagged node SHALL recompute its mergeability before merging

#### Scenario: Gated node halts for human decision

- **WHEN** a node is marked `auto_executable: false` or carries a `requires_human_approval` gate
- **THEN** execution SHALL stop before merging and surface the gate to the operator
- **AND** SHALL NOT merge the node without explicit operator approval

#### Scenario: OpenSpec acceptance cannot be bypassed by generic approval

- **WHEN** an OpenSpec node is executed, including with the generic execution approval flag
- **THEN** the node SHALL remain non-auto-executable with a `proposal_acceptance` gate
- **AND** execution SHALL halt for the dedicated proposal-acceptance workflow

#### Scenario: Interrupted execution reconciles instead of replaying the merge

- **WHEN** a node is durably claimed and the process stops after GitHub merges the PR but before the final plan write
- **THEN** a subsequent execution SHALL observe the live merged state and persist `outcome: merged`
- **AND** SHALL NOT invoke the merge operation again

#### Scenario: Historical overlap is safe after current-base revalidation

- **WHEN** the overlap classifier remains `stale` after a successful branch refresh because it measures changes since PR creation
- **THEN** execution SHALL accept the refreshed node only when its CI merge base is current, CI is fresh and passing, and the live PR state is mergeable
- **AND** SHALL NOT require the historical overlap classification itself to become `fresh`

#### Scenario: Stale gate writer cannot overwrite a winning claim

- **WHEN** one file-tier executor reads a pending node and another executor atomically claims it before the first persists a gate result
- **THEN** the stale gate write SHALL be rejected using the current plan revision or expected outcome
- **AND** the winning `in_progress` claim SHALL remain durable

<!-- Scenario ID: merge-pull-requests.vendor-review-fails-closed -->
#### Scenario: Eligible vendor review fails closed

- **WHEN** a node is eligible for vendor review, its stored verdict is absent or `stale`, and dispatch errors or returns no consensus verdict
- **THEN** execution SHALL keep the node pending with the blocking reason recorded
- **AND** SHALL NOT invoke the merge operation

<!-- Scenario ID: merge-pull-requests.skip-pr-diff-review-after-iterate -->
#### Scenario: A current or rebased stored verdict skips merge-time PR-diff review

- **WHEN** a node's stored `vendor_verdict` carries a binding whose currency against the live PR is `current` or `rebased`, and the verdict is independent with zero blocking findings
- **THEN** `--execute` SHALL skip `vendor_review.py` for that node
- **AND** the skip SHALL pass through the same total review predicate as a fresh review
- **AND** SHALL still enforce `proposal_acceptance`, security-check, and `can_merge` gates

<!-- Scenario ID: merge-pull-requests.skip-path-without-binding-or-waiver-blocks -->
#### Scenario: A skipped review with no current binding and no waiver blocks

- **WHEN** a node's stored review is the skip-path placeholder `{"skipped": true}`
- **AND** no stored verdict classifies `current` or `rebased` against the live head
- **AND** no policy or operator waiver applies
- **THEN** execution SHALL keep the node pending with a blocking reason naming the missing review
- **AND** SHALL NOT invoke the merge operation

<!-- Scenario ID: merge-pull-requests.ineligible-without-waiver-blocks -->
#### Scenario: An ineligible review without a waiver blocks

- **WHEN** vendor review eligibility is `draft_pr`, `changes_requested`, missing, or a reason outside the policy-waivable set, and the node has no operator waiver
- **THEN** execution SHALL keep the node pending with a blocking reason naming the eligibility reason
- **AND** SHALL NOT invoke the merge operation

#### Scenario: Execution respects the security-check backstop

- **WHEN** a node would be merged past a failing required security check
- **THEN** execution SHALL defer to the auto-mode classifier and SHALL NOT bypass it automatically
- **AND** the node `outcome` SHALL remain `pending` with the blocking reason recorded

<!-- Scenario ID: merge-pull-requests.head-gate-before-refresh -->
#### Scenario: No refresh without a valid live head

- **WHEN** a stale node's live status carries no valid 40-hex head SHA
- **THEN** execution SHALL NOT call the branch refresh
- **AND** the node SHALL stay pending with a blocking reason naming the missing head SHA

<!-- Scenario ID: merge-pull-requests.refresh-repins-revision -->
#### Scenario: A refresh re-pins the revision

- **WHEN** a branch refresh moves the head from `A` to `R`
- **THEN** every later currency decision, review dispatch, and binding SHALL use a revision pinned to `R`
- **AND** no patch-id computed for `A` SHALL be compared against `R`
