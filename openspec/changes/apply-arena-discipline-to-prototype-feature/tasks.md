# Tasks: Apply arena discipline to prototype-feature

> Change ID: `apply-arena-discipline-to-prototype-feature`

Each section is test-first: write the failing test, then the code that makes it pass. All fixtures are synthetic.

## 1. Contracts

- [ ] 1.1 Add optional `model` and `automated_scores.held_out` to `variant-descriptor.schema.json`; drop literal model ids from its `vendor` description
- [ ] 1.2 Add optional `winner`, `grafts` (maxItems 2), `divergence` to `synthesis-plan.schema.json`
- [ ] 1.3 Add `arena-record.schema.json` (`picked_by` const `human`, grafts maxItems 2)
- [ ] 1.4 Contract tests: legacy documents still validate; a third graft or a non-human pick is rejected

## 2. Graft cap in convergence

- [ ] 2.1 Tests for `count_grafts`, `GraftLimitExceeded`, and `synthesize_variants(..., arena=...)`
- [ ] 2.2 Add `MAX_GRAFTS`, `GraftLimitExceeded`, `count_grafts` to `variant_descriptor.py`
- [ ] 2.3 Extend `synthesize_variants` with the arena path: winner validation, graft cap, `convergence.graft-*` findings
- [ ] 2.4 Add optional `model` and `held_out` to `VariantDescriptor` / `AutomatedScores`

## 3. Divergence reframe

- [ ] 3.1 Tests for `divergence_score` and the `convergence.reframe` finding
- [ ] 3.2 Add `divergence_score` (mean pairwise Jaccard distance) to `variant_descriptor.py`
- [ ] 3.3 Recompute divergence in `synthesize_variants`; emit `convergence.reframe` past the threshold

## 4. Hidden rubric

- [ ] 4.1 Tests for `render_variant_prompt` and `assert_prompt_hides_rubric`
- [ ] 4.2 Add `RubricLeak`, `assert_prompt_hides_rubric`, `render_variant_prompt` to `dispatch_variants.py`

## 5. Held-out check set

- [ ] 5.1 Tests for sealing, leak detection, ordering, tamper detection, per-variant scoring
- [ ] 5.2 Add `skills/prototype-feature/scripts/held_out.py`

## 6. Cross-family judge

- [ ] 6.1 Tests for `select_judge` (reusing `shared.model_independence`), verdict parsing, the human-pick rule, plus a no-hardcoded-model-id guard
- [ ] 6.2 Add `skills/prototype-feature/scripts/judge.py`

## 7. Findings artifact

- [ ] 7.1 Tests for the Selection section and the arena JSON block
- [ ] 7.2 Add `build_arena_record`, `changed_paths`; extend `write_findings_file` with `arena=`

## 8. Iterate-on-plan consumption

- [ ] 8.1 Tests: the arena block is loaded; the reframe finding reaches `recommended_findings`; legacy files add `convergence.arena-unrecorded`
- [ ] 8.2 Extend `prototype_context.load_prototype_context`
- [ ] 8.3 Add taxonomy rows to `iterate-on-plan` SKILL.md (rows only)

## 9. Docs

- [ ] 9.1 `prototype-feature` SKILL.md: step 4 uses the renderer; add the held-out, judge, selection, divergence steps; new flags
- [ ] 9.2 Integration test in `skills/tests/integration/` covering acceptance outcomes 1–4

## 10. Validation

- [ ] 10.1 pytest over the touched test trees, plus the path and frontmatter guards
- [ ] 10.2 `ruff check` on the touched scripts
- [ ] 10.3 `openspec validate apply-arena-discipline-to-prototype-feature --strict`
