# Design: Apply arena discipline to prototype-feature

## Context

`/prototype-feature` dispatches N variant agents, scores them with ``/validate-feature --phase smoke,spec``, and records per-aspect human picks in `prototype-findings.md`. `/iterate-on-plan --prototype-context` then parses that file through `prototype_context.load_prototype_context()`. That function calls `parallel-infrastructure.synthesize_variants()` and seeds the plan's `recommended_findings` into the iteration.

ri-08 added `skills/shared/model_independence.py` and made it the single cross-family rule. This item adds the "arena" disciplines on top of the existing flow:

- a hidden rubric;
- a held-out check set;
- an independent judge;
- a bounded graft;
- a divergence signal.

Capability: `skill-workflow`, ADDED requirements only. The existing prototype requirements remain true. Scoring still runs smoke and spec, and the per-aspect pick-and-choose is still asked.

## Goals / Non-Goals

**Goals**

- Each acceptance outcome is enforced by code and proven by a test with synthetic fixtures.
- Judge selection reuses ri-08's functions without adding a second family table.

**Non-Goals**

- Running real variant agents in tests.
- OS-level sandboxing of variant reads. See D2.
- Changing the vendor-diversity policy, worktree naming, `/cleanup-feature`, `docs/enforcement/rules.yaml`, or `AGENTS.md`.

## Decisions

### D1. The variant prompt is rendered in code and guarded

`dispatch_variants.render_variant_prompt(spec, change_id, angle_prompt, variation=None)` returns the full Task prompt. It states:

- the angle;
- the context (the proposal artifacts, the worktree and the branch);
- the goal, which is to produce a working skeleton that builds and starts with the project's ordinary commands;
- the constraints.

It does not say how the skeleton will be judged.

`assert_prompt_hides_rubric(text)` raises `RubricLeak` when the text matches any of these case-insensitive patterns:

- `validate-feature`
- `--phase`
- `\bsmoke\b`
- `\bscor(e|es|ed|ing)\b`
- `held[- ]?out`
- `check[- ]set`
- `rubric`
- `\bjudge`
- `spec[- ]coverage`
- `evaluat(e|ed|ion|or)`

The renderer calls the guard on its own output, which covers operator-supplied angle text as well as the default angles. A bare "spec" stays allowed, because `specs/` is legitimate context.

A SKILL invariant test asserts two things about step 4:

- it calls `render_variant_prompt`;
- it contains no inline scoring phrase.

Step 5 keeps ``--phase smoke,spec``, because scoring is unchanged and only the variants' view of it is hidden. An existing invariant test requires that string.

### D2. The held-out check set is sealed before dispatch and scored after every variant is terminal

The new module `prototype-feature/scripts/held_out.py` provides the following:

- **`HeldOutCheck(id, description, command)`.** The command is an argv list run without a shell, so an operator-authored command cannot inject through quoting.
- **`seal_check_set(checks, holdout_dir) -> SealedCheckSet`.**
  - It writes `checks.json` under `holdout_dir` and records `sha256`, `sealed_at`, the check count and the path.
  - The SKILL passes `$(git rev-parse --git-common-dir)/prototype-holdout/<change-id>/`. That directory is inside no worktree, so no variant branch can commit it, and it is never named in a prompt.
  - Sealing refuses an empty set and duplicate ids.
- **`verify_unseen(sealed, prompts, worktree_paths)`.** It raises `HeldOutLeak` in either of two cases:
  - a prompt contains a check id, a description, a command string, or the holdout path;
  - the holdout directory sits inside a variant worktree.

  It runs before dispatch.
- **`score_held_out(sealed, variant_status, worktrees, runner)`.**
  - It raises `HeldOutOrderError` unless every variant's status is `finished` or `failed`.
  - It re-hashes `checks.json` and raises `HeldOutTampered` on a mismatch.
  - A failed variant scores 0 out of `total` without running anything.
  - Otherwise it runs each check in that variant's worktree through the injected `runner(argv, cwd) -> exit_code`. The default runner is `subprocess.run` with a timeout.
  - It returns `{variant_id: {"passed", "total", "failed": [ids]}}` plus `scored_at`.

The results are stored per descriptor as the optional `automated_scores.held_out`. The seal metadata (digest, `sealed_at`, `scored_at`, ids) goes in the arena record. Check commands and descriptions are written only after scoring.

**Known limit.** A variant agent could read the holdout file through the filesystem if it searched outside its worktree. The guarantee this design gives is narrower:

- the set is never in the prompt;
- it is never in a variant tree;
- it is never revealed before scoring;
- it is detectably unchanged.

### D3. The judge is selected by ri-08's rule from archetype tiers, and it never picks

The new module `prototype-feature/scripts/judge.py` imports `archetype_tier`, `model_family`, `pick_cross_family_provider` and `check_independence` from `shared.model_independence`. It uses the same `sys.path` pattern as `audit-choices/scripts/auditor_selection.py`. It contains no family table and no model ids. A test greps the real roster's model ids against the module's source.

`select_judge(variant_identities, archetype="reviewer", available=None, archetypes_path=None)`:

1. Resolves the tier with `archetype_tier(archetype)`, falling back to `premium`, as ri-08 does.
2. Computes the excluded families with `model_family(vendor=, model=)` for each variant identity.
3. Gets a candidate from `pick_cross_family_provider(excluded_families, tier, available)`.
4. Confirms the candidate with `check_independence(authors=variant_identities, checker={vendor, model})`.

Only `independent` yields `status: selected`. Every other path returns `status: unavailable` with the verdict's reason:

- no candidate;
- `same_family`;
- `unknown`, which covers a variant whose family cannot be determined.

The judge does not run in any of those cases.

A variant identity is `{vendor: <vendor_type>, model: <resolved model>}`.

- `vendor_type` comes from `vendor_health`.
- The model comes from `resolve_tier_identity(vendor_type, archetype_tier("implementer"))`.
- The descriptor records it in the new optional `model` field.

`render_judge_prompt(change_id, variant_ids)` asks for exactly one variant id and a rationale, and asks for JSON. `parse_judge_verdict(text, variant_ids)` accepts only a known id. Anything else gives `status: invalid` with a reason, and it is recorded rather than raised.

**Human pick first.** `build_arena_record()` requires a `human_pick` with `picked_by == "human"` before it accepts a judge verdict. The SKILL withholds the verdict from the operator until the human pick is recorded, then writes both together. The winner field is copied from the human pick only. A test gives a judge recommendation that differs from the human pick and asserts that the recorded winner is the human's.

### D4. The arena record lives beside the descriptors in prototype-findings.md

`collect_outcomes.build_arena_record(...)` returns a dict that conforms to the new `arena-record.schema.json` and has `"record": "arena"`. Its fields:

- **`rubric`:** `{"visibility": "hidden"}`
- **`held_out`:** the seal metadata, the per-variant results and the check ids. It is null when no set was supplied.
- **`judge`:** `status` (`disabled`, `unavailable`, `recorded` or `invalid`), `vendor`, `model`, `tier`, `family`, `independence` (the verdict dict), `recommendation` and `rationale`.
- **`human_pick`:** `winner`, `grafts` (`[{variant_id, part}]`) and `picked_by: "human"`.
- **`divergence`:** `metric: "mean-pairwise-jaccard"`, `threshold`, `score` and `changed_paths` (`{variant_id: [paths]}`).

`write_findings_file(change_dir, descriptors, arena=None)` renders the record in two forms:

- a `## Selection` table with two columns, **Human pick (decides)** and **Judge recommendation (advisory)**;
- a fenced JSON block.

`prototype_context` extracts that block by its `"record": "arena"` key before descriptor parsing, so it can never be mistaken for a descriptor or silently dropped.

### D5. The graft cap is enforced in `synthesize_variants`, with a mirror check before writing

`variant_descriptor` gains `MAX_GRAFTS = 2`, `GraftLimitExceeded(ValueError)`, and `count_grafts(descriptors, winner, named_grafts)`.

A graft is either of these, deduplicated:

- a `(variant_id, aspect)` pair where a non-winner has `human_picks[aspect]` set to true;
- an explicit named part `{variant_id, part}` from a non-winner.

A named part whose `part` equals an aspect is the same graft as that aspect pick. Two further rules:

- A named graft that cites the winner, or a variant id that does not exist, raises `ValueError`.
- A blank part name raises `ValueError`.

`synthesize_variants(descriptors, change_id, arena=None)`:

- **No arena** (legacy files and existing callers): the behaviour is unchanged.
- **With an arena:**
  - It validates that the winner is a known variant, counts the grafts, and raises `GraftLimitExceeded` when there are more than 2. It fails closed, so no plan is returned.
  - For each aspect, the source is the winner if the winner was picked for it. Otherwise it is the lowest non-winner picker, which is a counted graft. If neither applies, the source is `rewrite`.
  - The existing merge and rewrite findings are kept.
  - Each named non-aspect graft emits `convergence.graft-<vid>-<part-slug>` (medium).
  - It adds `winner` and `grafts` to the plan.

`build_arena_record()` calls the same `count_grafts`, so the operator hears about an excess before the file is written. The convergence step still re-checks the cap, because the file can be edited by hand.

### D6. Divergence is mean pairwise Jaccard distance over changed paths, and a breach emits a reframe

`variant_descriptor.divergence_score(changed_paths)`:

- considers only variants with a non-empty path set;
- returns `None` when fewer than 2 such variants exist;
- otherwise returns the mean of `1 - |A∩B| / |A∪B|` over all pairs, rounded to 4 places.

`collect_outcomes.changed_paths(branch, base, runner)` collects each set with `git diff --name-only <base>...<branch>`. The runner is injected.

`synthesize_variants` recomputes the score from `arena.divergence.changed_paths`, so a hand-edited score cannot hide a breach. When `score > threshold`, it emits `convergence.reframe` (high) with:

- `source_variants` set to every usable variant;
- a description that names the score and the threshold, and recommends reframing the plan before converging.

It also adds `divergence {score, threshold, reframe}` to the plan. The default threshold is 0.7, and `--divergence-threshold` overrides it. The value must be in `[0, 1]`.

`/iterate-on-plan` consumes the reframe through its existing path. Step 3.7 seeds `ctx.synthesis_plan["recommended_findings"]`, and its SKILL.md gains a taxonomy row for `convergence.reframe` and the other two new types. That is the only edit to that SKILL.md.

### D7. Legacy findings stay loadable, and the missing arena is made visible

A findings file without an arena block loads exactly as it did before. `prototype_context` then appends a low-criticality `convergence.arena-unrecorded` finding. That makes it visible that no winner, graft cap or divergence check applied, while existing `synthesize_variants` callers stay byte-compatible.

### D8. The schemas grow only optional fields

- **variant-descriptor:**
  - optional `model` (string);
  - optional `automated_scores.held_out` `{passed, total, failed[]}`.

  The vendor description loses its literal model-id examples.
- **synthesis-plan:**
  - optional `winner`;
  - optional `grafts` (`maxItems: 2`, items `{variant_id, part}`);
  - optional `divergence` `{score|null, threshold, reframe}`.
- **New `arena-record.schema.json`:** closed with `additionalProperties: false`. `human_pick.picked_by` uses `const: "human"`, and `grafts` has `maxItems: 2`.

Contract tests validate both the old fixtures and the new ones.

## Risks / Trade-offs

- **The cap could block a legitimate synthesis.** If a human genuinely wants three parts, the convergence step refuses. The error message points to re-running with a different winner, or to letting `/iterate-on-plan` rewrite the aspect. This is intended, because the roadmap asks for a hard limit.
- **Jaccard over paths is coarse.** Two variants that edit the same files in opposite ways score as close. The metric is a tripwire for structural disagreement, not a semantic diff. The threshold is configurable, and the findings record the paths for review.
- **Concurrent sibling edits.** `scope-active-agent-guard-to-overlap` also edits `prototype-feature/SKILL.md` and `collect_outcomes.py`, to unpin worktrees after the pick. This change keeps its edits to separate functions and steps, so a rebase stays mechanical.

## Sequencing

This is the sequential tier, with a single work package, `wp-main`. The order is:

1. contracts (schemas)
2. `variant_descriptor` (cap and divergence)
3. `held_out`
4. `judge`
5. `dispatch_variants` (renderer and guard)
6. `collect_outcomes` (arena record and selection)
7. `prototype_context`
8. SKILL docs

Each module step is test-first.
