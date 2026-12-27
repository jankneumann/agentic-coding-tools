## ADDED Requirements

### Requirement: Versioned Merge Evidence Records

A verdict binding and a Gate.MERGE verified-head evidence record SHALL each be
readable as a version chain. A record without `schema_version`, or with
`schema_version` 1, SHALL be read as a chain of exactly one version, itself. A
`schema_version` 2 record SHALL be `{schema_version: 2, versions: [...]}`, where
`versions[0]` is the authorized record in the version 1 shape and each later
version is `{head_sha, merge_base_sha, patch_id, bound_at, link}` with
`link = {from, relation, checked_at}`. A chain SHALL be valid only when all of
these hold: `link.from` equals the previous version's `head_sha`,
`link.relation` is `rebased`, every version's `patch_id` equals `versions[0]`'s,
every version after `versions[0]` carries a 40-hex `merge_base_sha`, no
`head_sha` appears twice, and the chain has at most 64 versions. An invalid
chain SHALL classify `stale` against any live head. Currency SHALL be computed
against `versions[0]`. A version SHALL be appended only when currency against
`versions[0]` is `rebased` and the live head SHA is not already in the chain;
the appended version SHALL take its `head_sha`, `merge_base_sha` and `patch_id`
from the live pinned revision. Writers SHALL emit `schema_version` 2 only when
they append, and SHALL never modify or remove an existing version. A single
shared helper SHALL implement reading, validation and appending for both record
kinds.

<!-- Scenario ID: merge-pull-requests.chain-v1-reads-as-one-version -->
#### Scenario: A version 1 record reads as a one-version chain

- **WHEN** a stored binding or evidence record has no `schema_version`
- **THEN** it SHALL be read as a chain whose only version is the record itself
- **AND** classifying it SHALL give the same currency as before this change
- **AND** a check on an unchanged head SHALL leave the stored bytes unchanged

<!-- Scenario ID: merge-pull-requests.chain-append-on-rebase -->
#### Scenario: A rebased head is appended with a link

- **WHEN** currency against `versions[0]` is `rebased` and the live head is not in the chain
- **THEN** the writer SHALL append a version naming the live head, the live merge-base and the authorized patch-id
- **AND** its `link.from` SHALL be the previous version's head SHA and `link.relation` SHALL be `rebased`
- **AND** `versions[0]` SHALL be byte-identical before and after the append

<!-- Scenario ID: merge-pull-requests.chain-no-append-when-current -->
#### Scenario: A current or already-recorded head appends nothing

- **WHEN** currency is `current`, or the live head SHA already appears in the chain
- **THEN** no version SHALL be appended

<!-- Scenario ID: merge-pull-requests.chain-no-append-when-stale -->
#### Scenario: A stale head appends nothing

- **WHEN** currency against `versions[0]` is `stale`
- **THEN** no version SHALL be appended and the merge SHALL be blocked as before

<!-- Scenario ID: merge-pull-requests.chain-invalid-is-stale -->
#### Scenario: A chain that breaks an invariant is stale

- **WHEN** a stored chain has a broken link, a differing patch-id, a later version without `merge_base_sha`, a duplicate head, or more than 64 versions
- **THEN** currency SHALL be `stale` for every live head, including one equal to `versions[0]`'s head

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
record against the live head SHA and a live pinned revision. A stored record
SHALL first be read as a version chain (see Versioned Merge Evidence Records);
an invalid chain SHALL classify `stale`, and a valid chain SHALL be classified by
its authorized version, `versions[0]`. The function SHALL return `current` when
the authorized head SHA equals the live head SHA. It SHALL return `rebased` only
when the head differs, the authorized record carries `merge_base_sha`, the live
revision is present and names the live head SHA, and both patch-ids are known
and equal. It SHALL return `stale` otherwise. A record that lacks
`merge_base_sha` predates pinning and SHALL classify `current` or `stale`, never
`rebased`. A `stale` verdict SHALL block the merge with a reason of the form
`stale verdict: reviewed <sha7>, live <sha7>`, naming the authorized head. When
execution reuses a stored verdict whose currency is `rebased`, it SHALL append
the live revision to the binding's chain and persist the plan under the plan
lock before it merges.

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
- **AND** the persisted binding SHALL gain a version naming the live head

<!-- Scenario ID: merge-pull-requests.verdict-rebased-twice -->
#### Scenario: A second rebase is classified against the authorized version

- **WHEN** a binding already holds a version for head `R1` and the branch is rebased again to `R2` with an identical diff
- **THEN** currency SHALL be `rebased`
- **AND** the appended version's `link.from` SHALL be `R1`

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

### Requirement: Verified-Head Merge Refusal

`merge_pr.py merge` SHALL read Gate.MERGE verified-head evidence
(`goal_gate.evidence.verified_head`) from the change's `loop-state.json`, located
next to `--validation-report` or given by `--loop-state`. When evidence is
present it SHALL classify the live PR head and a live revision pinned to that
head (computed with the same bookkeeping exclusions as the evidence) against it
using the shared verdict currency rule. A `stale` result SHALL refuse the merge
with a reason naming the authorized and live short SHAs and patch-ids, and
neither `--force` nor `--force-approval` SHALL bypass it. A `current` or
`rebased` result SHALL pin the merge to the live head. On a `rebased` result,
before any merge command runs, it SHALL append the live revision to the evidence
chain and write `loop-state.json` under the shared loop-state lock with an
atomic replace; when that write fails the merge SHALL be refused with a reason
naming the failed evidence write. Without evidence the merge SHALL behave as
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
- **AND** `loop-state.json` SHALL record a version for the live head before the merge command runs

<!-- Scenario ID: merge-pull-requests.verified-head-append-failure-refuses -->
#### Scenario: A failed evidence write refuses the merge

- **WHEN** the result is `rebased` and the locked write of `loop-state.json` fails
- **THEN** the merge SHALL be refused and no merge command SHALL run

<!-- Scenario ID: merge-pull-requests.verified-head-absent -->
#### Scenario: No evidence keeps today's behaviour

- **WHEN** no loop-state file or no verified-head evidence exists
- **THEN** the merge SHALL proceed as before and its result SHALL report the evidence status as `absent`
