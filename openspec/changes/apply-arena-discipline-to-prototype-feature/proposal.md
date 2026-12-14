---
deployable: false
---

# Apply arena discipline to prototype-feature

> Parent roadmap: `verification-enforcement-discipline` (item `ri-10`)
> Change ID: `apply-arena-discipline-to-prototype-feature`
> Effort: L
> Depends on: `ri-08` (the shared cross-family rule in `skills/shared/model_independence.py`)

## Why

`/prototype-feature` runs N competing variants and then lets a human choose among them. Today it does four things that weaken that arena:

1. **The rubric is visible.** The variant prompt says the skeleton must be cheap enough for ``/validate-feature --phase smoke,spec`` to score. A variant that knows its exam fits the exam rather than the problem.
2. **There is no held-out check.** Every score comes from checks the variants were told about.
3. **The human has no independent second read.** The only machine opinion comes from the variant authors themselves.
4. **Synthesis is unbounded.** The pick-and-choose step can take a part from every variant. Nothing distinguishes "this variant won, plus one idea from another" from "a new design stitched from all of them". When variants disagree about everything, the honest signal is that the plan was underspecified. Today that signal is lost in a per-aspect merge.

## What Changes

- **Hidden rubric.**
  - `dispatch_variants.render_variant_prompt()` builds the variant prompt in code, and SKILL.md step 4 calls it.
  - `assert_prompt_hides_rubric()` refuses to dispatch any prompt that names a scoring mechanism: the validate-feature phases, scores, held-out checks, the judge, or the rubric. This applies to custom angle text too.
- **Held-out check set.** The new `prototype-feature/scripts/held_out.py` handles a set of checks written before dispatch, either by the orchestrator from the acceptance outcomes or by the operator via `--held-out-checks <file>`.
  - **Sealing.** The set is sealed outside every variant worktree, and its sha256 digest is recorded.
  - **Unseen check.** Before dispatch, the module verifies that no variant prompt mentions the set.
  - **Scoring.** It runs the set only once every variant is terminal (finished or failed), and refuses if the sealed file changed.
  - **Recording.** Results go to an optional `automated_scores.held_out`.
- **Optional cross-family judge** (`--judge`), in the new `prototype-feature/scripts/judge.py`.
  - **Selection.** It takes the judge's tier from the `reviewer` archetype in `archetypes.yaml`, and the provider from ri-08's `pick_cross_family_provider()`. It confirms the result with ri-08's `check_independence()` against every variant's identity.
  - **When no judge is independent.** If no provider qualifies, or independence cannot be shown, the judge is recorded as `unavailable` with the reason, and it does not run.
  - **Where the verdict goes.** It is recorded beside the human pick in a new `## Selection` section and in an arena-record JSON block in `prototype-findings.md`.
  - **The pick stays human.** The operator does not see the verdict until the human pick is recorded. No code path derives the winner from the judge.
- **Winner plus at most two grafts, enforced in convergence.**
  - **The operator's pick.** The operator names one winner. The existing per-aspect pick-and-choose is kept, and the operator can add named parts.
  - **What counts as a graft.** Any part taken from a non-winning variant counts as a graft, whether it is a per-aspect pick or a named part.
  - **The cap.** `synthesize_variants()` (the convergence step) raises `GraftLimitExceeded` when a recorded selection carries more than two grafts. `collect_outcomes.build_arena_record()` refuses the same selection before anything is written.
- **Divergence becomes a reframe finding.**
  - **The score.** The arena record stores each variant's changed-path set. `synthesize_variants()` recomputes divergence from those sets as the mean pairwise Jaccard distance.
  - **The finding.** When divergence passes the threshold (default 0.7, set with `--divergence-threshold`), it emits a high-criticality `convergence.reframe` finding. `/iterate-on-plan --prototype-context` already seeds `recommended_findings` into its iteration, so the finding reaches the plan without a new consumer path.
- **Schemas**, all additions optional:
  - **variant-descriptor:** `model` and `automated_scores.held_out`.
  - **synthesis-plan:** `winner`, `grafts` (`maxItems: 2`) and `divergence`.
  - **New arena-record schema.**
- **Docs.**
  - The `prototype-feature` SKILL.md gets new steps 4–8 and new arguments.
  - The `iterate-on-plan` SKILL.md gets three rows in its convergence taxonomy table and nothing else.

## Discovery Answers (delegated)

The operator approved this roadmap wave at roadmap altitude. The approval covers the discovery questions, Gate 1 and Gate 2: `gate-decision:e1406a51-919f-4024-9139-8e6ab599cd57`. I answered each question from the roadmap item and its acceptance outcomes.

| Question | Answer | Basis |
|---|---|---|
| Extend the existing `skill-workflow` prototype requirements, or create a new capability? | Extend `skill-workflow` with ADDED requirements. The existing prototype requirements stay true. | The prototype requirements already live in `skill-workflow`. A roadmap-named capability would orphan them, and ri-08 made the same call. |
| Reuse ri-08's rule or write a judge-specific one? | Reuse `model_independence` (`archetype_tier`, `pick_cross_family_provider`, `check_independence`). | Roadmap constraint: "REUSE that function … do not duplicate". |
| Does the judge ever pick? | No. Its verdict is advisory and stays hidden until the human pick is recorded. | Acceptance outcome 2: "the pick itself stays human". |
| What counts toward the two-graft cap? | Every part from a non-winning variant: each per-aspect pick of a non-winner, plus each named part. Duplicates count once. | Acceptance outcome 3: "at most two named parts … enforced in the convergence step". |
| How is divergence measured? | Mean pairwise Jaccard distance of the changed-path sets of usable variants. The default threshold is 0.7. | It is deterministic and computable from git alone, and testable with synthetic path sets. |
| Do we run the real variant fan-out in tests? | No. All fixtures are synthetic, and the git and check runners are injected. | Roadmap constraint. |

## Approaches Considered

### A. Code-enforced arena in the existing modules (Recommended)

Put each rule in the module that already owns that step:

- prompt rendering and the rubric guard in `dispatch_variants`;
- sealing and post-run scoring in a new `held_out`;
- judge selection in a new `judge` that calls ri-08;
- the graft cap and divergence in `synthesize_variants`.

SKILL.md calls these functions and no longer carries the rules as prose.

- Pros:
  - Every acceptance outcome is testable without running a single agent.
  - The cap holds even for a hand-edited findings file, because the convergence step itself refuses it.
  - It reuses ri-08 directly.
  - `iterate-on-plan` needs no new loader path.
- Cons:
  - It touches four modules and two schemas.
  - The new arena record has to stay out of descriptor parsing.
- Effort: L

### B. Prose-only discipline in SKILL.md

Rewrite steps 4–6 to tell the orchestrator to hide the rubric, limit grafts and call a judge, with no code changes.

- Pros:
  - Smallest diff, and no schema changes.
- Cons:
  - It fails acceptance outcome 3, which says the cap is "enforced in the convergence step", not only in prose.
  - Nothing tests the hidden rubric.
  - The judge's family check would be re-described in prose rather than reusing ri-08's function.
- Effort: S

### C. A separate `arena` skill wrapping prototype-feature

Leave `prototype-feature` as it is, and add a new orchestrator that drives it, seals checks, runs the judge, and post-processes the findings.

- Pros:
  - The existing skill stays untouched.
- Cons:
  - Two entry points to the same fan-out.
  - The visible-rubric prompt still exists in the wrapped skill, so outcome 1 is not met unless that skill changes anyway.
  - It adds a new skill for a change the roadmap scopes as tightening an existing one.
- Effort: L

**Recommended: A.** It is the only approach that meets outcome 3 as written ("enforced in the convergence step"), and the only one that reuses ri-08's function rather than restating it. B is cheaper but leaves the cap and the rubric guard untested. C duplicates the entry point and still has to change the wrapped skill's prompt.

## Selected Approach

**A: code-enforced arena in the existing modules.** Gate 1 was approved under `gate-decision:e1406a51-919f-4024-9139-8e6ab599cd57`, which covers this direction. Approaches B and C were rejected for the reasons above.

## Out of Scope

- Running the real `/prototype-feature` fan-out in CI or in tests.
- Sandboxing variant agents' filesystem reads. A variant could still find the sealed set by searching outside its worktree. The design records this as a known limit, and the unseen check covers prompts and worktree contents only.
- Changing the vendor-diversity policy, the worktree prefix scheme, or `/cleanup-feature`.
- Changing `docs/enforcement/rules.yaml` or `AGENTS.md`. Sibling items ri-06 and ri-07 own those files.

## Acceptance Outcomes

1. The variant prompt no longer names the scoring phases, and a held-out check set the variants never saw is scored after they finish.
2. When enabled, the judge's model family, resolved from archetypes.yaml tiers, differs from every variant's, and its recommendation is recorded beside the human pick in prototype-findings.md; the pick itself stays human.
3. Grafting from non-winning variants is limited to at most two named parts, and the limit is enforced in the convergence step.
4. Divergence past the threshold emits a reframe finding that /iterate-on-plan --prototype-context consumes.

## Impact

- Capability: `skill-workflow` (prototype requirements, ADDED only).
- Code:
  - `skills/prototype-feature/scripts/`: `dispatch_variants.py` and `collect_outcomes.py`, plus the new `held_out.py` and `judge.py`.
  - `skills/parallel-infrastructure/scripts/variant_descriptor.py`
  - `skills/iterate-on-plan/scripts/prototype_context.py`
- Contracts: in `openspec/contracts/prototyping/schemas/`, `variant-descriptor` and `synthesis-plan` get optional fields, and `arena-record` is new.
- Docs:
  - `skills/prototype-feature/SKILL.md`
  - `skills/iterate-on-plan/SKILL.md`: taxonomy rows only.
- Compatibility:
  - Findings files written before this change still load, with the old behaviour. The loader adds one low-criticality `convergence.arena-unrecorded` finding to them.
  - Every schema addition is optional.
