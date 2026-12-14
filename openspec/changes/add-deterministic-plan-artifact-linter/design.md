# Design: Add deterministic plan-artifact linter

## Context

Roadmap `verification-enforcement-discipline`, item `ri-07`. The enforcement
registry from `ri-05` (`docs/enforcement/rules.yaml`, `scripts/prove_enforcer.py`)
is on `main`. `ri-08` (`add-verification-signals-contract-to-plan-feature`) will
add one more check to this linter, so the rule set must be easy to extend.

## Discovery answers (recorded by the implementer)

The operator approved the wave at roadmap altitude
(`gate-decision:e1406a51-919f-4024-9139-8e6ab599cd57`); per that approval the
implementer answered plan-feature's discovery questions from the roadmap item
and the preliminary proposal:

1. *Latent intent.* Stop relying on an agent noticing malformed plans; give the
   planner, reviewer and CI the same deterministic answer.
2. *Scope.* In: proposal sections, task fields, reference resolution, a
   verification task per requirement, grandfathering, skill wiring, registry row.
   Out: rewriting legacy plans (they are grandfathered), checking prose quality,
   the `ri-08` verification-signals check.
3. *Trade-off.* Strict grammar for new plans over accepting every legacy form;
   legacy forms are handled by the baseline, not by loosening rules.
4. *Constraints.* SKILL.md edits line-neutral; Gate 1 and Gate 2 untouched;
   tests use `change_dir()`; no edits to the roadmap or its checkpoint.
5. *Success.* The four roadmap acceptance outcomes, checked by tests, the CI
   step and `prove_enforcer.py`.

## Decisions

### D1: One stdlib script owned by plan-feature

`skills/plan-feature/scripts/plan_lint.py` holds the parser, the rules and the
CLI. It imports only the standard library so the installed skill works in
consumer repositories, and `plan-feature` owns the `feature-workflow` templates
the rules mirror. `iterate-on-plan` reaches it as
`<skill-base-dir>/../plan-feature/scripts/plan_lint.py` and declares the
sibling in `skills/install-manifest.json`.

### D2: Rules are a list of functions over a parsed plan

The script parses a change once into a `Plan` (proposal sections, tasks with
fields and line numbers, scenarios per capability, requirements with their
scenario indexes, design decision ids) and runs each function in `RULES`
against it. Each finding carries `rule`, `path`, `line` and `message`. Adding a
check (as `ri-08` will) means appending one function. Mandatory proposal
sections are the `REQUIRED_PROPOSAL_SECTIONS` constant; `--require-section`
adds more for one run.

### D3: Field and reference grammar follows the template

- A task is a checkbox line whose first token is a dotted number (`1.1`,
  `2.3.1`). Unnumbered checkboxes (checkpoints, status lists) are not tasks.
- A field is a continuation line `**Name**: value` (plain `Name: value` is
  accepted too). An empty inline value counts if the following lines carry it.
- A verification task is one whose title contains `test`, `tests`, `verify` or
  `verification` as a word. It needs `**Spec scenarios**`; an explicit `None` is
  accepted, and requirement coverage (D4) still applies.
- A scenario reference is `<capability>.<N>`, optionally followed by a
  parenthesised label, items separated by commas or semicolons. `N` indexes the
  `#### Scenario:` headings of the change's `specs/<capability>/spec.md` in
  document order, starting at 1.
- A dependency is `None` or a list of task numbers in the same file.
- A design reference `D<n>` resolves when `design.md` contains `D<n>` as a word.
- HTML comments, `GENERATED` blocks and fenced code are skipped before parsing.

### D4: Verification task per requirement means a cited scenario

A requirement under `## ADDED Requirements` or `## MODIFIED Requirements` is
covered when at least one task cites one of its scenarios. `REMOVED` and
`RENAMED` requirements need no coverage.

### D5: Grandfather baseline that can only shrink

`docs/enforcement/plan-lint-baseline.txt` lists, one per line, the active
changes that fail on the day the linter lands. `--all` lints every directory
under `openspec/changes/` except `archive/`. Findings in a baselined change are
warnings; any other finding blocks. `--base-ref <rev>` reads the baseline at
`<rev>` with `git show`; an entry not present there is a blocking
`baseline-growth` finding, and a missing file at `<rev>` skips the comparison
(the landing PR). Entries for changes that pass or no longer exist are
`baseline-stale` warnings, so the list is pruned as plans are fixed or archived.

Alternative rejected: grandfathering by creation date (git history lookups per
change, and a rewritten legacy plan would stay exempt forever).

### D6: CI runs the linter in the enforcement-proofs job

A step in the existing `enforcement-proofs` job (already full-history and
already classified in `.github/runner-lanes.yaml`) runs
`plan_lint.py --all --github --base-ref origin/<base>`. A new job was rejected:
it would need its own runner-lane entry and setup for a sub-second check.

### D7: The registry enforcer is a self-contained gate test

`skills/tests/plan-feature/test_plan_lint_gate.py::test_active_changes_pass_plan_lint_or_are_grandfathered`
lints the repository's active changes with the baseline and fails listing every
non-grandfathered finding. It loads the linter by a path relative to its own
file and needs no other test helper, so `prove_enforcer.py` can overlay it with
`prove.support` = the linter and the baseline onto a past commit. The recorded
commit is a real `main` commit on which a since-archived change carried a
malformed plan. Tests that touch this change's own directory live in a separate
file and resolve it through `change_dir()`.

### D8: Skill wiring is line-neutral

`plan-feature` Step 9 and `iterate-on-plan` Steps 3 and 8 each append
`; python3 "<skill-base-dir>/…/plan_lint.py" <change-id>` to the existing
`openspec validate` line, and an adjacent prose line is rewritten to point at
`references/plan-lint.md`, which explains the finding format, the exit codes and
how each skill surfaces findings (plan-feature fixes them before Gate 2;
iterate-on-plan records them as critical findings). No line is added or removed
and no Gate section is edited.

The guide lives in the shared `skills/references/` library, which `install.sh`
syncs next to the installed skills, rather than in `skills/plan-feature/references/`.
Both skills then cite the same `references/plan-lint.md`, and the
`assert_references_resolve` invariant (skill-local or shared library) holds for
each; a `../plan-feature/references/` citation from `iterate-on-plan` would not
resolve under that invariant.
