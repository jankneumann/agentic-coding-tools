# Add deterministic plan-artifact linter

> Parent roadmap: `verification-enforcement-discipline` (item `ri-07`)
> Change ID: `add-deterministic-plan-artifact-linter`
> Effort: M · Priority: 2 · Depends on: `ri-05` (enforcement registry, landed)

## Why

Plan artifacts are checked today only by an agent reading prose: `plan-feature`
tells the planner what `proposal.md` and `tasks.md` must contain, and
`iterate-on-plan` asks a reviewer to notice when they do not. Nothing fails when
a proposal has no `## Impact` section, a test task cites no spec scenario, a task
names a dependency that does not exist, or a requirement has no task that
verifies it. A survey of the 127 active changes found that only 24 `tasks.md`
files use the `**Spec scenarios**` field the template prescribes, and the forms
in use vary (`cap.N`, `cap.2b`, prose requirement names).

A deterministic linter turns those prose expectations into a check that gives
the same answer every time, for the planner, the reviewer and CI. It is also the
host that `add-verification-signals-contract-to-plan-feature` (`ri-08`) extends
with its own check, and, once registered in `docs/enforcement/rules.yaml`, it
becomes a registry-backed enforcer with a recorded failing commit.

## What Changes

- **New linter** `skills/plan-feature/scripts/plan_lint.py` (standard library
  only) that checks one change or every active change:
  - `proposal.md` has non-empty `## Why`, `## What Changes` and `## Impact`
    sections; the list is a module constant and callers can add sections with
    `--require-section`.
  - every numbered task in `tasks.md` has `**Files**` and `**Dependencies**`;
    every verification task (its title names tests or verification) also has
    `**Spec scenarios**`.
  - references resolve: each `<capability>.<N>` scenario reference names the
    N-th `#### Scenario:` of that capability's delta spec in the change, each
    dependency names a task in the same file, each `D<n>` names a decision in
    `design.md`.
  - every ADDED or MODIFIED requirement has at least one of its scenarios cited
    by a task (a verification task per requirement).
- **Grandfather baseline** `docs/enforcement/plan-lint-baseline.txt` listing the
  active changes that fail the linter when it lands. In `--all` mode a failure in
  a baselined change is a warning; a failure anywhere else blocks. The baseline
  may only shrink: CI rejects entries added relative to the base branch, and
  stale entries (a change now passing or archived) are reported as warnings.
- **CI**: a step in the `enforcement-proofs` job runs the linter in `--all`
  mode with GitHub annotations, so a newly created change that fails blocks the
  PR and grandfathered changes only warn.
- **Skills**: `plan-feature` Step 9 and `iterate-on-plan` Steps 3 and 8 run the
  linter next to `openspec validate --strict`, with line-neutral `SKILL.md`
  edits; how to read and surface findings lives in
  `skills/plan-feature/references/plan-lint.md`. Gate 1 and Gate 2 text is not
  touched. `iterate-on-plan` declares `plan-feature` as a cross-skill dependency
  in `skills/install-manifest.json`.
- **Registry**: a `plan-artifact-lint` row in `docs/enforcement/rules.yaml`
  whose enforcer is the repository gate test, proven by `prove_enforcer.py`
  against a real past commit, and the regenerated AGENTS.md rule table.

## Non-Functional Requirements

| Attribute | Metric | Target | Verifying phase |
|-----------|--------|--------|-----------------|
| Determinism | identical findings for identical input | 100%, no network, no clock, no randomness | IMPLEMENT (unit tests) |
| Performance | wall time of `--all` over the active changes | under 5 s on a CI runner | VALIDATE (CI step timing) |
| Compatibility | runtime dependencies | Python 3.12 standard library only, so the installed skill runs in consumer repositories | IMPLEMENT (import check in tests) |
| Operability | finding format | one line per finding: `path:line: rule: message`, plus `::error`/`::warning` annotations with `--github` | IMPLEMENT (unit tests) |

## Approaches Considered

### Approach 1: Standalone stdlib script owned by plan-feature, baseline file in the registry directory (Recommended)

A single script under `skills/plan-feature/scripts/`, invoked by both planning
skills and by CI, with a plain-text baseline next to `rules.yaml`.

- Pros: ships with the skill that owns the template, so the rules and the
  template evolve together; runs in consumer repositories without extra
  dependencies; one implementation for skills, CI and the registry enforcer;
  the baseline is reviewable in a diff and can only shrink.
- Cons: `iterate-on-plan` gains a sibling-skill dependency; the rules are code,
  so extending them needs a code change (acceptable: `ri-08` is planned as such).
- Effort: M

### Approach 2: Extend `openspec validate` through a custom schema

Encode the field rules in the `feature-workflow` OpenSpec schema so the
OpenSpec CLI rejects non-conforming plans.

- Pros: one validation command; no new script.
- Cons: the OpenSpec CLI validates spec deltas, not free-form `tasks.md`
  fields or cross-file references; it has no grandfather mechanism, so every
  legacy change would fail `openspec validate --strict --all` on the day it
  lands; the CLI version is pinned outside this repository.
- Effort: L

### Approach 3: Pytest-only guard with an allowlist inside the test

Write the checks as a test in `skills/tests/` with a hard-coded allowlist.

- Pros: smallest change; CI already runs it.
- Cons: skills cannot invoke a test to surface findings to a planner; consumer
  repositories do not get the check; the allowlist hides in test code instead of
  a reviewable baseline.
- Effort: S

### Recommended

Approach 1, because it is the only option that gives skills, CI and the
registry one implementation (Approach 3 cannot be invoked by skills, Approach 2
cannot see `tasks.md` fields or grandfather legacy changes).

### Selected Approach

Approach 1, selected under the operator's roadmap-altitude wave approval
(`gate-decision:e1406a51-919f-4024-9139-8e6ab599cd57`) relayed by the
supervisor. No modifications were requested. Approaches 2 and 3 are rejected for
the reasons recorded above.

## Impact

- New capability spec: `plan-artifact-lint`.
- New files: `skills/plan-feature/scripts/plan_lint.py`,
  `skills/plan-feature/references/plan-lint.md`,
  `docs/enforcement/plan-lint-baseline.txt`, tests and fixtures under
  `skills/tests/plan-feature/`.
- Modified files: `skills/plan-feature/SKILL.md` and
  `skills/iterate-on-plan/SKILL.md` (line-neutral), `skills/install-manifest.json`,
  `.github/workflows/ci.yml` (one step in `enforcement-proofs`),
  `docs/enforcement/rules.yaml`, the generated table in `AGENTS.md`,
  `docs/enforcement/README.md`.
- Shared files with sibling `ri-06`: `docs/enforcement/rules.yaml` and the
  generated AGENTS.md table. This change appends one row and regenerates the
  table with `render --write`; a merge conflict there is resolved by keeping both
  rows and regenerating.
- No API, database or event contracts change.
