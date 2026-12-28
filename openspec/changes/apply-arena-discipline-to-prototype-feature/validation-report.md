# Validation Report: apply-arena-discipline-to-prototype-feature

## Spec Compliance
**Status**: pass
`openspec validate apply-arena-discipline-to-prototype-feature --strict` reports the change valid. All tasks in `tasks.md` are checked. Each scenario in `specs/skill-workflow/spec.md` maps to a test (fixtures are synthetic):

| Scenario | Covering test(s) |
|---|---|
| Default variant prompt hides the scoring phases | `prototype-feature/test_hidden_rubric.py::TestDefaultPrompt::test_default_prompts_hide_scoring`, `test_every_default_angle_renders` |
| Angle text that names the rubric is refused before dispatch | `test_hidden_rubric.py::TestLeakGuard::test_angle_naming_the_rubric_is_refused`, `test_benign_words_pass` |
| SKILL step 4 delegates to the renderer | `test_hidden_rubric.py::TestSkillStep4::test_step4_calls_renderer`, `test_step4_prompt_block_has_no_scoring_terms` |
| Check set is sealed outside variant worktrees | `prototype-feature/test_held_out.py::TestSeal::*`, `TestVerifyUnseen::test_holdout_inside_a_worktree_is_refused` |
| A prompt that reveals a check is refused | `test_held_out.py::TestVerifyUnseen::test_prompt_revealing_a_check_is_refused`; `integration/test_prototype_arena.py::TestOutcome1HiddenRubricAndHeldOut::test_leaked_check_blocks_dispatch` |
| Scoring before every variant finishes is refused | `test_held_out.py::TestScore::test_scoring_while_a_variant_runs_is_refused` |
| Held-out results are recorded per variant after the run | `test_held_out.py::TestScore::test_results_per_variant`; `test_arena_record.py::TestDescriptorExtensions::test_model_and_held_out_recorded` |
| A tampered check set is refused | `test_held_out.py::TestScore::test_tampered_set_is_refused` |
| Judge comes from a family no variant uses | `prototype-feature/test_judge.py::test_judge_from_a_family_no_variant_uses`, `test_judge_skips_every_variant_family`, `test_judge_module_hardcodes_no_model_ids`, `test_judge_defines_no_family_table` |
| No independent judge is available | `test_judge.py::test_no_independent_judge_available`, `test_unknown_variant_family_blocks_the_judge` |
| Judge recommendation is recorded beside the human pick | `test_arena_record.py::TestSelectionSection::test_both_columns_present`; `integration/test_prototype_arena.py::TestOutcome2JudgeBesideHumanPick` |
| The pick stays human | `test_arena_record.py::TestBuildArenaRecord::test_human_pick_wins_over_judge_recommendation`, `test_non_human_pick_refused`, `TestWriteFindingsFile::test_judge_pick_never_reaches_disk`; `contracts/test_arena_record_schema.py::test_pick_must_be_human` |
| Two grafts converge | `parallel-infrastructure/test_arena_convergence.py::TestGraftCap::test_two_grafts_converge` |
| A third graft is refused in convergence | `test_arena_convergence.py::TestGraftCap::test_third_graft_fails_closed_in_convergence`, `test_hand_edited_grafts_still_rechecked`; `iterate-on-plan/test_prototype_context_arena.py::TestArenaConsumed::test_hand_edited_excess_grafts_fail_closed` |
| The writer refuses an excess selection before writing | `test_arena_record.py::TestWriteFindingsFile::test_excess_grafts_never_reach_disk` |
| Legacy findings without an arena record still load | `test_prototype_context_arena.py::TestLegacyFindings::test_legacy_file_loads_and_flags_missing_arena`; `contracts/test_arena_record_schema.py::test_legacy_descriptor_still_valid`, `test_legacy_synthesis_plan_still_valid` |
| Divergence past the threshold emits a reframe | `test_arena_convergence.py::TestDivergence::test_reframe_emitted_past_threshold`; `test_prototype_context_arena.py::TestArenaConsumed::test_reframe_reaches_recommended_findings`; `integration/test_prototype_arena.py::TestOutcome4DivergenceReframe` |
| Divergence below the threshold emits no reframe | `test_arena_convergence.py::TestDivergence::test_no_reframe_at_or_below_threshold`; `test_prototype_context_arena.py::TestArenaConsumed::test_no_reframe_below_threshold` |
| Score is recomputed from the recorded paths | `test_arena_convergence.py::TestDivergence::test_score_recomputed_from_paths` |
| Too few usable variants | `test_arena_convergence.py::TestDivergence::test_fewer_than_two_usable_variants_is_none` |

## Evidence
**Status**: pass
`skills/.venv/bin/python -m pytest` over `skills/tests/integration`, `skills/tests/prototype-feature`, `skills/tests/iterate-on-plan`, `skills/tests/parallel-infrastructure`, `skills/shared/tests`, `skills/tests/openspec_paths`, `skills/tests/_shared/test_skill_loader_frontmatter.py` and `skills/tests/ci_coverage`: 3019 passed, 2 skipped, 2 failed. Both failures are pre-existing and unrelated to this change:
- `parallel-infrastructure/test_vendor_probe_cache.py::test_unwritable_cache_does_not_fail_probe`: the sandbox runs as root, so a read-only directory is still writable.
- `parallel-infrastructure/test_vacuous_results.py::TestVacuousResultEndToEnd::test_validated_pass_completes_and_passes_the_gate`: fails identically on a `git archive` snapshot of the base commit.

SKILL.md guard sweep (`-k "skill_md or invariant or frontmatter or path_stability or ci_test_coverage"` over `skills/tests`): 2350 passed. `roadmap-runtime/test_cross_host_reconcile.py` errors at collection only when every test tree is collected in one process (a module-name collision); on its own it passes (8 passed), and this change does not touch it.

`ruff check` on every touched script and test: all checks passed.

## Deploy
**Status**: skipped
This change edits skill scripts, JSON schemas and SKILL.md prose. There is no service to deploy.

## Smoke Tests
**Status**: skipped
There is no deployable surface. The real `/prototype-feature` fan-out was deliberately not run; `integration/test_prototype_arena.py` drives the same data path with injected runners and a fixture roster.

## Security
**Status**: pass
The held-out runner takes an argv tuple and never uses a shell (`test_held_out.py::TestScore::test_default_runner_runs_without_shell`). A shell-string command is refused when the set is sealed. There is no network, auth or secret surface.

## E2E Tests
**Status**: skipped
There is no UI or API surface. `integration/test_prototype_arena.py` covers acceptance outcomes 1 to 4 end to end with synthetic data.

## Overall
**Status**: pass

## Process Notes
**Status**: pass
The following degraded paths were recorded in `loop-state.json`:
- **No sub-agent dispatch.** No dispatch adapter was available, so GATEKEEPER, PLAN_ITERATE, PLAN_REVIEW, IMPLEMENT, IMPL_ITERATE and VALIDATE ran inline (`phase_fallback_inline`). GATEKEEPER gave an inline, signal-only verdict.
- **No multi-vendor review.** Only one review lane could be dispatched, so PLAN_REVIEW and IMPL_REVIEW were skipped (`review_skipped`).
- **Coordinator degraded.** Its database was unreachable. Handoffs were written locally (`handoff_local_fallback`).
- **Architecture refresh skipped.** The refresh was not run; architecture-derived context is unverified.
