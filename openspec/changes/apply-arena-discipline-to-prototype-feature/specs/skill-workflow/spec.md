## ADDED Requirements

### Requirement: Hidden Rubric for Prototype Variants

The `prototype-feature` skill SHALL build every variant prompt with a code-level renderer. A guard SHALL refuse any variant prompt that names how variants are scored: the validation phases, scores, held-out checks, the judge, or the rubric. The guard SHALL apply before any variant is dispatched, including to operator-supplied angle text.

#### Scenario: Default variant prompt hides the scoring phases
- **WHEN** the skill renders the prompt for a variant with a default angle
- **THEN** the prompt SHALL NOT contain `validate-feature`, `--phase`, `smoke`, or any form of the word "score"
- **AND** the prompt SHALL still name the angle, the change id, the variant's worktree and branch, and the goal of producing a working skeleton

#### Scenario: Angle text that names the rubric is refused before dispatch
- **WHEN** an angle prompt mentions a scoring mechanism such as "make sure the smoke phase passes"
- **THEN** rendering SHALL raise a rubric-leak error naming the matched term
- **AND** no variant SHALL be dispatched

#### Scenario: SKILL step 4 delegates to the renderer
- **WHEN** the `prototype-feature` SKILL.md dispatch step is read
- **THEN** it SHALL call `render_variant_prompt`
- **AND** its prompt block SHALL contain no inline scoring phase names

### Requirement: Held-Out Check Set Scored After Variants Finish

The `prototype-feature` skill SHALL accept a held-out check set, written before dispatch by the orchestrator from the acceptance outcomes or supplied with `--held-out-checks <file>`. It SHALL seal the set outside every variant worktree and record its sha256 digest. It SHALL verify that no variant prompt reveals the set. It SHALL score the set only after every variant has reached a terminal state.

#### Scenario: Check set is sealed outside variant worktrees
- **WHEN** a check set is sealed for a change
- **THEN** the sealed file SHALL be written under a directory that is not inside any variant worktree
- **AND** the seal SHALL record the file's sha256 digest, the seal time, and the check ids

#### Scenario: A prompt that reveals a check is refused
- **WHEN** any variant prompt contains a sealed check's id, description, command, or the holdout path
- **THEN** the unseen check SHALL raise a leak error before dispatch

#### Scenario: Scoring before every variant finishes is refused
- **WHEN** held-out scoring is requested while any variant is still running
- **THEN** scoring SHALL raise an ordering error and SHALL run no check

#### Scenario: Held-out results are recorded per variant after the run
- **WHEN** every variant is finished or failed
- **THEN** each finished variant SHALL run every check in its own worktree
- **AND** each failed variant SHALL score zero passed checks without running any
- **AND** each descriptor SHALL record `automated_scores.held_out` with `passed`, `total`, and the failed check ids

#### Scenario: A tampered check set is refused
- **WHEN** the sealed file's digest no longer matches the recorded digest at scoring time
- **THEN** scoring SHALL raise a tamper error and SHALL record no results

### Requirement: Optional Cross-Family Prototype Judge

When `--judge` is enabled, the `prototype-feature` skill SHALL select a judge whose model family differs from every variant's. The judge's tier SHALL be resolved from its archetype in `archetypes.yaml`, never from a hardcoded model id. The skill SHALL decide the family with the shared cross-family rule in `skills/shared/model_independence.py`, and SHALL NOT define a second family table. The judge's recommendation SHALL be recorded beside the human pick in `prototype-findings.md`. The judge SHALL NOT decide the winner.

#### Scenario: Judge comes from a family no variant uses
- **WHEN** every variant ran in the anthropic family and an openai-family provider is available for the judge archetype's tier
- **THEN** judge selection SHALL return that provider with the model its tier resolves to in `archetypes.yaml`
- **AND** the recorded independence verdict SHALL be `independent`

#### Scenario: No independent judge is available
- **WHEN** every available provider shares a family with some variant, or a variant's family cannot be determined
- **THEN** judge selection SHALL return `unavailable` with the reason from the shared rule
- **AND** no judge SHALL run

#### Scenario: Judge recommendation is recorded beside the human pick
- **WHEN** the judge recommends a variant and the human has recorded a pick
- **THEN** `prototype-findings.md` SHALL contain a Selection section that shows the human pick and the judge recommendation side by side
- **AND** the arena record SHALL carry the judge's vendor, model, tier, family, independence verdict, recommendation, and rationale

#### Scenario: The pick stays human
- **WHEN** the judge recommends `v2` and the human picks `v1`
- **THEN** the recorded winner SHALL be `v1` with `picked_by` set to `human`
- **AND** a judge verdict SHALL NOT be recorded without a human pick

### Requirement: Graft Cap Enforced in Prototype Convergence

The prototype convergence step (`synthesize_variants`) SHALL limit parts taken from non-winning variants to at most two. A part counts as a graft whether it is a per-aspect pick or a named part. When the recorded selection exceeds the limit, the convergence step SHALL fail closed. The findings writer SHALL apply the same limit before writing.

#### Scenario: Two grafts converge
- **WHEN** the human picks winner `v1` and takes `tests` from `v2` and a named part `retry-helper` from `v3`
- **THEN** the synthesis plan SHALL record winner `v1` and exactly those two grafts
- **AND** the `tests` aspect source SHALL be `v2`

#### Scenario: A third graft is refused in convergence
- **WHEN** a recorded selection carries three parts from non-winning variants
- **THEN** `synthesize_variants` SHALL raise a graft-limit error
- **AND** SHALL return no synthesis plan

#### Scenario: The writer refuses an excess selection before writing
- **WHEN** an arena record is built with more than two grafts
- **THEN** building the record SHALL raise the same graft-limit error
- **AND** `prototype-findings.md` SHALL NOT be written

#### Scenario: Legacy findings without an arena record still load
- **WHEN** `/iterate-on-plan --prototype-context` loads a findings file that has no arena record
- **THEN** synthesis SHALL behave as it did before this change
- **AND** a low-criticality `convergence.arena-unrecorded` finding SHALL be added

### Requirement: Divergence Reframe Finding

The prototype convergence step SHALL compute variant divergence as the mean pairwise Jaccard distance of the changed-path sets recorded for the variants. When divergence exceeds the threshold (default 0.7, configurable), it SHALL emit a high-criticality `convergence.reframe` finding. `/iterate-on-plan --prototype-context` SHALL consume that finding through its synthesis-plan findings.

#### Scenario: Divergence past the threshold emits a reframe
- **WHEN** the recorded changed-path sets of the variants share no paths and the threshold is 0.7
- **THEN** the synthesis plan SHALL contain a `convergence.reframe` finding with criticality `high` naming the score and threshold
- **AND** `load_prototype_context` SHALL return that finding in `synthesis_plan.recommended_findings`

#### Scenario: Divergence below the threshold emits no reframe
- **WHEN** the variants' changed-path sets mostly overlap so the score is at or below the threshold
- **THEN** no `convergence.reframe` finding SHALL be emitted

#### Scenario: Score is recomputed from the recorded paths
- **WHEN** an arena record states a low divergence score but its changed-path sets are disjoint
- **THEN** the convergence step SHALL recompute the score from the paths and emit the reframe finding

#### Scenario: Too few usable variants
- **WHEN** fewer than two variants have a non-empty changed-path set
- **THEN** the divergence score SHALL be null and no reframe SHALL be emitted
