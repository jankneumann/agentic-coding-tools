# Tasks: Apply arena discipline to prototype-feature

> Change ID: `apply-arena-discipline-to-prototype-feature`

Each section is test-first: write the failing test, then the code that makes it pass. All fixtures are synthetic.

## 1. Contracts

- [x] 1.1 Add optional `model` and `automated_scores.held_out` to `variant-descriptor.schema.json`; drop literal model ids from its `vendor` description
- [x] 1.2 Add optional `winner`, `grafts` (maxItems 2), `divergence` to `synthesis-plan.schema.json`
- [x] 1.3 Add `arena-record.schema.json` (`picked_by` const `human`, grafts maxItems 2)
- [x] 1.4 Contract tests: legacy documents still validate; a third graft or a non-human pick is rejected

## 2. Graft cap in convergence

- [x] 2.1 Tests for `count_grafts`, `GraftLimitExceeded`, and `synthesize_variants(..., arena=...)`
- [x] 2.2 Add `MAX_GRAFTS`, `GraftLimitExceeded`, `count_grafts` to `variant_descriptor.py`
- [x] 2.3 Extend `synthesize_variants` with the arena path: winner validation, graft cap, `convergence.graft-*` findings
- [x] 2.4 Add optional `model` and `held_out` to `VariantDescriptor` / `AutomatedScores`

## 3. Divergence reframe

- [x] 3.1 Tests for `divergence_score` and the `convergence.reframe` finding
- [x] 3.2 Add `divergence_score` (mean pairwise Jaccard distance) to `variant_descriptor.py`
- [x] 3.3 Recompute divergence in `synthesize_variants`; emit `convergence.reframe` past the threshold

## 4. Hidden rubric

- [x] 4.1 Tests for `render_variant_prompt` and `assert_prompt_hides_rubric`
- [x] 4.2 Add `RubricLeak`, `assert_prompt_hides_rubric`, `render_variant_prompt` to `dispatch_variants.py`

## 5. Held-out check set

- [x] 5.1 Tests for sealing, leak detection, ordering, tamper detection, per-variant scoring
- [x] 5.2 Add `skills/prototype-feature/scripts/held_out.py`

## 6. Cross-family judge

- [x] 6.1 Tests for `select_judge` (reusing `shared.model_independence`), verdict parsing, the human-pick rule, plus a no-hardcoded-model-id guard
- [x] 6.2 Add `skills/prototype-feature/scripts/judge.py`

## 7. Findings artifact

- [x] 7.1 Tests for the Selection section and the arena JSON block
- [x] 7.2 Add `build_arena_record`, `changed_paths`; extend `write_findings_file` with `arena=`

## 8. Iterate-on-plan consumption

- [x] 8.1 Tests: the arena block is loaded; the reframe finding reaches `recommended_findings`; legacy files add `convergence.arena-unrecorded`
- [x] 8.2 Extend `prototype_context.load_prototype_context`
- [x] 8.3 Add taxonomy rows to `iterate-on-plan` SKILL.md (rows only)

## 9. Docs

- [x] 9.1 `prototype-feature` SKILL.md: step 4 uses the renderer; add the held-out, judge, selection, divergence steps; new flags
- [x] 9.2 Integration test in `skills/tests/integration/` covering acceptance outcomes 1–4

## 10. Validation

- [x] 10.1 pytest over the touched test trees, plus the path and frontmatter guards
- [x] 10.2 `ruff check` on the touched scripts
- [x] 10.3 `openspec validate apply-arena-discipline-to-prototype-feature --strict`
