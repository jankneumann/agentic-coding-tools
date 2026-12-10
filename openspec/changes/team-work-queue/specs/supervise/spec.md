## ADDED Requirements

### Requirement: Queue-Drawn Roadmap Execution

In queue mode the supervise `execute` path SHALL publish the team-queue projection after canonical state is committed and SHALL obtain work by claiming team-queue entries instead of selecting a per-roadmap ready batch. Every publication SHALL follow one order: read the tracker's head, derive the projection for publication with that head's entry states as the declared base (or the explicit no-head declaration), then publish with that head as the base. On a `stale_base` outcome the supervisor SHALL fetch and repeat that order once, starting from a new read of the head. When the projector refuses the projection with `projection_regresses_published_queue` the supervisor SHALL stop and report the refused entries without retrying, and it MUST NOT merge, rebase or pass the allow-regression option to make a publication succeed. It SHALL read the head, publish, claim, list its own claims and release only through one work tracker, obtained once per run from the work tracker port or injected by the caller, and MUST NOT call a coordinator team-queue route or bridge helper directly. Queue mode SHALL be active when the ownership mode is `team` and the coordinator offers queue work, or when the operator passes `--from-queue`. From a claim the supervisor MUST use only the entry key, roadmap id, item id, change id and task id as locators; it MUST re-derive the entry from a fresh local projection and proceed only when that state is `ready`, and it MUST then run the item through the existing roadmap approval check and the delegated prepare, child-start and apply lifecycle, recording the claim on the attempt. The supervisor MUST NOT read phase, status, state, rank or any other execution fact from a claim result, and MUST NOT complete a queue entry directly.

#### Scenario: Team mode draws from one queue across roadmaps

- **GIVEN** ownership mode `team`, a reachable coordinator, and approved roadmaps owned by two principals
- **WHEN** the supervisor executes
- **THEN** it SHALL reconcile the projection before claiming
- **AND** the item it prepares SHALL be the one named by the claimed entry, whichever roadmap it belongs to

#### Scenario: A claim that is not ready in git is released

- **WHEN** the claimed entry's state in a fresh local projection is not `ready`
- **THEN** the supervisor SHALL release its claim and prepare no attempt for it

#### Scenario: An unapproved roadmap is never prepared from a claim

- **WHEN** the roadmap approval check for the claimed entry's roadmap yields no durable approval
- **THEN** the supervisor SHALL release the claim and SHALL NOT call `ExecutionAdapter.prepare`

#### Scenario: Canonical transitions are published after commit

- **WHEN** an attempt is prepared or a result is applied in queue mode
- **THEN** the checkpoint transition SHALL be committed before the projection is published
- **AND** the entry SHALL become `in_flight`, `completed`, `failed`, or `ready` in the queue only through that publication

#### Scenario: The publication base is read before the projection is derived

- **WHEN** the supervisor publishes in queue mode
- **THEN** it SHALL call the tracker's `head` before it runs the projector
- **AND** it SHALL pass that head's entry states to the projector as the declared base and the same head to `publish` as the base
- **AND** it SHALL NOT read the head again between deriving and publishing

#### Scenario: A stale projection cannot overwrite a newer publisher's head

- **GIVEN** two supervisors on different branches that both contain the canonical ref's tip, where the first has committed and published a result that completes an item and the second's checkout does not contain that commit
- **WHEN** the second supervisor runs its publication, in which that item is still ready
- **THEN** it SHALL report `Degraded: team-queue` with reason `projection_regresses_published_queue`, naming that item, and stop
- **AND** it SHALL NOT have called `publish` or passed the allow-regression option
- **AND** the tracker SHALL still hold the item as completed, and no claim for it SHALL succeed

#### Scenario: A supervisor on the merged result publishes whatever the merge method

- **GIVEN** a first supervisor that published a completed item from a branch, and that branch then squash-merged into the canonical ref
- **WHEN** a second supervisor runs its publication from the canonical ref's tip
- **THEN** its publication SHALL be accepted with no operator option
- **AND** the tracker SHALL hold the item as completed

#### Scenario: A head that moved during derivation is re-read once

- **GIVEN** a supervisor that read head H0 and derived its projection, after which another publisher's document was accepted
- **WHEN** its publish returns `stale_base`
- **THEN** it SHALL fetch, read the head again, derive again against the new head and publish once more
- **AND** when the second attempt is refused it SHALL report `Degraded: team-queue` and SHALL NOT try a third time

#### Scenario: Own claims are resumed before new claims

- **GIVEN** the supervisor's agent holds a claimed entry with no canonical attempt bound to it
- **WHEN** the supervisor starts a claim loop
- **THEN** it SHALL resume that entry before claiming another

#### Scenario: An unreachable coordinator stops queue mode

- **WHEN** queue mode is active and the work tracker raises `TrackerUnavailable` while publishing or claiming
- **THEN** the supervisor SHALL report `Degraded: team-queue` and stop
- **AND** it SHALL NOT fall back to per-roadmap direct dispatch

#### Scenario: Solo mode is unchanged

- **GIVEN** one human principal and no `--from-queue` flag
- **WHEN** the supervisor executes
- **THEN** it SHALL make no team-queue call and import neither the work tracker port nor any tracker adapter
- **AND** batch selection, prompts and gates SHALL be identical to the behavior before this change

#### Scenario: Solo mode opts in explicitly

- **GIVEN** one human principal
- **WHEN** the operator passes `--from-queue`
- **THEN** the supervisor SHALL use queue mode with every entry attributed to the sole principal and no additional prompt

#### Scenario: Queue mode runs unchanged against a substituted tracker

- **GIVEN** queue mode and a work tracker other than the coordinator adapter injected into the supervisor
- **WHEN** the supervisor executes
- **THEN** it SHALL publish, resume its own claims, claim, re-derive, check approval and prepare exactly as it does with the default tracker
- **AND** it SHALL make no coordinator team-queue call
