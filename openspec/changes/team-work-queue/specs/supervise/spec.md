## ADDED Requirements

### Requirement: Queue-Drawn Roadmap Execution

In queue mode the supervise `execute` path SHALL publish the team-queue projection after canonical state is committed and SHALL obtain work by claiming team-queue entries instead of selecting a per-roadmap ready batch. It SHALL publish, claim, list its own claims and release only through one work tracker, obtained once per run from the work tracker port or injected by the caller, and MUST NOT call a coordinator team-queue route or bridge helper directly. Queue mode SHALL be active when the ownership mode is `team` and the coordinator offers queue work, or when the operator passes `--from-queue`. From a claim the supervisor MUST use only the entry key, roadmap id, item id, change id and task id as locators; it MUST re-derive the entry from a fresh local projection and proceed only when that state is `ready`, and it MUST then run the item through the existing roadmap approval check and the delegated prepare, child-start and apply lifecycle, recording the claim on the attempt. The supervisor MUST NOT read phase, status, state, rank or any other execution fact from a claim result, and MUST NOT complete a queue entry directly.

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
