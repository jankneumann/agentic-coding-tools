## ADDED Requirements

### Requirement: Verified Stack Prefix Landing

Plan execution SHALL offer a stack mode that lands only the longest contiguous
prefix of a stack whose nodes each carry a valid SHA-bound verdict. A stack
SHALL be a top node plus its transitive `depends_on` ancestors, ordered
dependencies first. A node SHALL be valid when it is pending, its live head
SHA is known, its stored verdict passes the total review predicate against the
live head and patch-id (or it is a cheap-path automation node), and its review
is independent of its live author. The first invalid node SHALL be reported as
`blocked` with its reason, every later node as `unreached`, and neither SHALL
be reviewed or merged by stack mode. A dry run SHALL report the prefix without
merging anything. Stack mode SHALL stop at the first prefix node that does not
merge and report it as blocked.

<!-- Scenario ID: merge-pull-requests.stack-prefix-third-unverified -->
#### Scenario: Third node without a valid verdict

- **WHEN** a three-node stack has bound, current verdicts on its first two nodes and no verdict on its third
- **THEN** the prefix plan SHALL land the first two nodes in dependency order
- **AND** report the third node as `blocked` with the reason "no vendor review result and no review waiver recorded"
- **AND** stack mode SHALL merge only the first two nodes and never dispatch a review for the third

<!-- Scenario ID: merge-pull-requests.stack-prefix-stale-blocks -->
#### Scenario: A stale verdict blocks and later nodes are unreached

- **WHEN** the second node of a three-node stack has a verdict whose patch-id differs from the live diff
- **THEN** only the first node SHALL be in the landing prefix
- **AND** the second node SHALL be blocked with a `stale verdict` reason
- **AND** the third node SHALL be `unreached`

<!-- Scenario ID: merge-pull-requests.stack-prefix-rebased-lands -->
#### Scenario: A rebased verdict stays in the prefix

- **WHEN** a node's head moved but its live patch-id equals the bound patch-id
- **THEN** the node SHALL remain in the landing prefix

<!-- Scenario ID: merge-pull-requests.stack-prefix-execution-stops -->
#### Scenario: Execution stops at the first prefix node that does not merge

- **WHEN** stack mode executes a prefix and a node's execution returns an outcome other than `merged`
- **THEN** execution SHALL stop, report that node as blocked with the execution reason, and report the remaining nodes as unreached
- **AND** the command SHALL exit non-zero

### Requirement: Verified-Head Merge Refusal

`merge_pr.py merge` SHALL read Gate.MERGE verified-head evidence
(`goal_gate.evidence.verified_head`) from the change's `loop-state.json`, located
next to `--validation-report` or given by `--loop-state`. When evidence is
present it SHALL classify the live PR head and the live patch-id (computed with
the same bookkeeping exclusions as the evidence) against it using the shared
verdict currency rule. A `stale` result SHALL refuse the merge with a reason
naming the authorized and live short SHAs and patch-ids, and neither `--force`
nor `--force-approval` SHALL bypass it. A `current` or `rebased` result SHALL
pin the merge to the live head. Without evidence the merge SHALL behave as
before and report the evidence as absent.

<!-- Scenario ID: merge-pull-requests.verified-head-patch-id-differs -->
#### Scenario: Live patch-id differs from the authorized one

- **WHEN** loop-state records verified-head evidence and a later commit changed the PR diff
- **THEN** the merge SHALL be refused with a `verified head mismatch` reason
- **AND** no merge command SHALL run, even with `--force`

<!-- Scenario ID: merge-pull-requests.verified-head-rebased-pinned -->
#### Scenario: A bookkeeping-only or rebased head merges pinned

- **WHEN** the live head differs from the authorized head only by autopilot bookkeeping files or by a rebase with an identical diff
- **THEN** the merge SHALL proceed pinned with `--match-head-commit` to the live head

<!-- Scenario ID: merge-pull-requests.verified-head-absent -->
#### Scenario: No evidence keeps today's behaviour

- **WHEN** no loop-state file or no verified-head evidence exists
- **THEN** the merge SHALL proceed as before and its result SHALL report the evidence status as `absent`
