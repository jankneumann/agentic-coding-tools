# Tasks: add-deterministic-plan-artifact-linter

Sequential tier, single package `wp-main`. Test tasks precede the code they
cover. Sizes: every task is S or M; none is L or XL.

## 1. Linter core

- [ ] 1.1 Write tests for proposal-section and task-field rules (size S)
  **Spec scenarios**: plan-artifact-lint.1 (missing Impact), plan-artifact-lint.2 (caller-added section), plan-artifact-lint.3 (verification task without Spec scenarios), plan-artifact-lint.4 (task without Files), plan-artifact-lint.5 (template-shaped plan passes)
  **Contracts**: None (contracts/README.md)
  **Design decisions**: D2, D3
  **Dependencies**: None
  **Files**: skills/tests/plan-feature/test_plan_lint.py, skills/tests/plan-feature/fixtures/plan_lint/

- [ ] 1.2 Implement the parser, proposal rule, task-field rule and CLI (size M)
  **Design decisions**: D1, D2, D3
  **Dependencies**: 1.1
  **Files**: skills/plan-feature/scripts/plan_lint.py

- [ ] 1.3 Write tests for reference resolution and requirement coverage (size S)
  **Spec scenarios**: plan-artifact-lint.6 (unresolvable scenario reference), plan-artifact-lint.7 (unknown dependency), plan-artifact-lint.8 (unknown design decision), plan-artifact-lint.9 (uncovered requirement)
  **Design decisions**: D3, D4
  **Dependencies**: 1.2
  **Files**: skills/tests/plan-feature/test_plan_lint.py

- [ ] 1.4 Implement the reference-resolution rules (size S)
  **Design decisions**: D3
  **Dependencies**: 1.3
  **Files**: skills/plan-feature/scripts/plan_lint.py

- [ ] 1.5 Implement the requirement-coverage rule (size S)
  **Design decisions**: D4
  **Dependencies**: 1.3
  **Files**: skills/plan-feature/scripts/plan_lint.py

- [ ] Checkpoint: run tests, review diff, verify scope

## 2. Grandfather baseline and CI

- [ ] 2.1 Write tests for the baseline modes (size S)
  **Spec scenarios**: plan-artifact-lint.10 (new failing change blocks), plan-artifact-lint.11 (grandfathered change warns), plan-artifact-lint.12 (baseline growth rejected), plan-artifact-lint.13 (stale entry warns)
  **Design decisions**: D5
  **Dependencies**: 1.2
  **Files**: skills/tests/plan-feature/test_plan_lint_baseline.py

- [ ] 2.2 Implement `--all`, `--github`, `--baseline` and `--base-ref` (size M)
  **Design decisions**: D5
  **Dependencies**: 2.1
  **Files**: skills/plan-feature/scripts/plan_lint.py

- [ ] 2.3 Generate the landing baseline from the active changes (size XS)
  **Dependencies**: 1.4, 1.5, 2.2
  **Files**: docs/enforcement/plan-lint-baseline.txt

- [ ] 2.4 Add the plan-lint step to the enforcement-proofs CI job (size XS)
  **Design decisions**: D6
  **Dependencies**: 2.3
  **Files**: .github/workflows/ci.yml

- [ ] Checkpoint: run tests, review diff, verify scope

## 3. Skill wiring

- [ ] 3.1 Write tests for the skill invocations and manifest dependency (size S)
  **Spec scenarios**: plan-artifact-lint.14 (skills invoke the installed linter), plan-artifact-lint.15 (iterate-on-plan sibling dependency)
  **Design decisions**: D1, D8
  **Dependencies**: 1.2
  **Files**: skills/tests/plan-feature/test_plan_lint_wiring.py

- [ ] 3.2 Write the plan-lint reference guide (size XS)
  **Design decisions**: D8
  **Dependencies**: 3.1
  **Files**: skills/plan-feature/references/plan-lint.md

- [ ] 3.3 Wire the linter into plan-feature Step 9, line-neutral (size XS)
  **Design decisions**: D8
  **Dependencies**: 3.2
  **Files**: skills/plan-feature/SKILL.md

- [ ] 3.4 Wire the linter into iterate-on-plan Steps 3 and 8, line-neutral (size XS)
  **Design decisions**: D8
  **Dependencies**: 3.2
  **Files**: skills/iterate-on-plan/SKILL.md

- [ ] 3.5 Declare plan-feature as an iterate-on-plan dependency (size XS)
  **Design decisions**: D1
  **Dependencies**: 3.4
  **Files**: skills/install-manifest.json

- [ ] Checkpoint: run tests, review diff, verify scope

## 4. Registry enforcement

- [ ] 4.1 Write the repository gate test over active changes (size S)
  **Spec scenarios**: plan-artifact-lint.16 (recorded commit proven)
  **Design decisions**: D7
  **Dependencies**: 2.3
  **Files**: skills/tests/plan-feature/test_plan_lint_gate.py

- [ ] 4.2 Write the dogfood test for this change's own plan (size XS)
  **Spec scenarios**: plan-artifact-lint.17 (own plan passes)
  **Design decisions**: D7
  **Dependencies**: 1.5
  **Files**: skills/tests/plan-feature/test_plan_lint_dogfood.py

- [ ] 4.3 Add the plan-artifact-lint row and run prove_enforcer (size S)
  **Design decisions**: D7
  **Dependencies**: 4.1
  **Files**: docs/enforcement/rules.yaml, docs/enforcement/README.md

- [ ] 4.4 Regenerate the AGENTS.md rule table with render --write (size XS)
  **Dependencies**: 4.3
  **Files**: AGENTS.md

- [ ] Checkpoint: run tests, review diff, verify scope
