# Add rule-to-enforcer registry with expiring waivers

> Parent roadmap: `verification-enforcement-discipline` (item `ri-05`)
> Change ID: `add-rule-to-enforcer-registry-with-expiring-waivers`
> Effort: L · Priority: 2 · Depends on: `ri-01`, `ri-02`, `ri-04` (all merged)

## Why

Project rules live in prose (`AGENTS.md`, `docs/guides/*.md`) with no index to
what enforces them. A reader cannot tell whether "never pin an OpenSpec change
path in a test" is held by a test, a lint, or only by goodwill, and nobody can
show that an enforcer still detects the violation it was written for. Exceptions
are worse: today they are either a hard-coded allowlist inside a guard
(`ALLOWED`, `_EXEMPT`) or nothing, and neither carries a reason, an owner or an
end date.

The roadmap (`verification-enforcement-discipline`) builds Phase 2 on top of
this: principle files link to rule ids (`ri-06`), the plan linter registers as a
registry-backed enforcer (`ri-07`), and intervention records cite rule ids so a
docs-level rule that keeps being corrected can be promoted. All three need one
small, stable index of rules first.

## What Changes

- **Registry** — `docs/enforcement/rules.yaml` (schema version 1): one row per
  rule with `id`, `statement`, `level` (`architecture` > `types` > `lint` >
  `test` > `docs`), `enforcer` (repo-relative path), `proven_failing_commit`
  (full SHA on `main`), `source` (the prose that states the rule), and an
  optional `prove` block (`select`, `expect`, `support`). Row keys are a closed
  set, so the file cannot grow a correction store.
- **Registry guard** — a test fails when a non-`docs` row names an enforcer
  path that does not exist or lacks a recorded failing commit, plus structural
  checks (unique kebab-case ids, known level, existing source). It ships with
  self-tests that feed it violating registries.
- **`prove_enforcer <rule-id>`** — exports the recorded commit with
  `git archive` into a scratch directory (no worktree), overlays the current
  enforcer and its declared support files, runs it with the current
  interpreter, and passes only when the enforcer *fails* there: pytest exit
  code 1 (not a collection error) and, when declared, the expected text in its
  output. `--all` proves every non-`docs` row; a new CI job with full history
  runs it.
- **Generated AGENTS.md table** — a rule-to-enforcer table between
  `<!-- GENERATED: begin enforcement-rules -->` markers, rendered from the
  registry; `render --check` and a drift test fail when they diverge.
- **Line-level waivers** — an inline comment
  `enforcement-waiver: rule=<id> expires=<YYYY-MM-DD> approver=<who> reason=<text>`
  that waives one rule on one line (its own line, or the next line when the
  comment stands alone). A waiver guard fails on an unknown rule id, a past or
  malformed expiry, or a missing reason or approver. The openspec-path-stability
  guard is wired as the first consumer; an invalid waiver never suppresses.
- **Escalation interface** — the registry documents the escalation rule (a
  `docs`-level rule corrected twice is flagged for promotion) as a contract
  intervention records consume by citing rule ids. It adds a pure predicate
  only; no correction store and no mining logic.
- **Seeds** — six registry-backed rules, each proven against a real commit on
  `main`: `openspec-path-stability`, `ci-test-coverage`,
  `skill-loader-frontmatter`, and the Phase 1 fail-closed guards
  `expedite-fails-closed-without-validation` (ri-02),
  `vacuous-worker-result-rejected` (ri-04) and `merge-pinned-to-reviewed-head`
  (ri-01); plus two `docs`-level rules. The skill-loader-frontmatter guard is
  not on `main` yet (it exists only on the unmerged
  `fix/cite-requirements-frontmatter` branch), so this change lands it together
  with the `cite-requirements` frontmatter fix it found.

## Approaches Considered

### Approach 1: Repo-level registry + one CLI module under `scripts/` (Recommended)

`docs/enforcement/rules.yaml` plus `scripts/enforcement_registry.py`
(validate, render, waivers, prove) with a thin `scripts/prove_enforcer.py`
entry point. Guard tests live in `skills/tests/enforcement/` (already in the
pytest tree CI runs) and load the module by path.

- **Pros**: no new skill (operator constraint: tighten, do not add); not shipped
  to consumers by `install.sh` (the registry is about *this* repo); one module
  for ri-06/ri-07 to import; tests run in the existing `test-infra-skills` job.
- **Cons**: root `scripts/` has no CI test job of its own, so the tests must
  live under `skills/tests/`; history-dependent proofs need a separate
  full-history CI job.
- **Effort**: L

### Approach 2: A project-context-refresh producer

Render the AGENTS.md table as a `project-context-refresh` producer
(`ProducerResult`, `make context-refresh-check`) and keep prove/waivers as
separate scripts.

- **Pros**: reuses the generated-block engine and the existing drift gate.
- **Cons**: splits one small feature across a producer contract built for
  derived inventories under `docs/architecture-analysis/`; the producer
  registry, manifest and freshness accounting are heavy for a ten-row table;
  ri-06/ri-07 would need to know both locations.
- **Effort**: L

### Approach 3: A shared library in `skills/shared/`

Put the registry module in `skills/shared/` next to `checkout_policy.py`.

- **Pros**: the conventional home for cross-skill Python; tested by
  `shared/tests`.
- **Cons**: `skills/shared/` is shipped to every consumer install and must stay
  dependency-free (`payload_hash.py`), yet the registry reads PyYAML and
  describes this repository only; it would change the install payload hash for
  no consumer benefit.
- **Effort**: L

### Recommended

Approach 1. It satisfies the "prefer tightening existing pieces" constraint
without shipping repo-specific tooling to consumers (Approach 3's main con) or
bending a derived-inventory contract around a hand-authored registry
(Approach 2's main con).

### Selected Approach

Approach 1, selected under the operator's roadmap-altitude approval
(`gate-decision:b5ce410e-403b-4049-811e-d43a00686305`), which covers Gate 1 for
this item. No modifications requested.

## Impact

- **New**: `docs/enforcement/rules.yaml`, `docs/enforcement/README.md`,
  `scripts/enforcement_registry.py`, `scripts/prove_enforcer.py`,
  `skills/tests/enforcement/`, `skills/tests/_shared/test_skill_loader_frontmatter.py`,
  `skills/tests/cite-requirements/test_skill_md.py`.
- **Modified**: `AGENTS.md` (Rule Enforcement section + generated table),
  `skills/cite-requirements/SKILL.md` (frontmatter only),
  `skills/tests/openspec_paths/test_change_path_stability.py` (honours waivers),
  `skills/pyproject.toml` (testpaths), `.github/workflows/ci.yml` (full-history
  proof job).
- **Out of scope**: correction mining or storage, the pstack anti-planning
  stance, Cursor model slugs, autonomy defaults that bypass gates, a standalone
  `/why` skill, principle files (ri-06), the plan linter (ri-07), and wiring
  waivers into enforcers other than openspec-path-stability.

## Acceptance Outcomes

- A guard test fails when any registry row with a level other than docs names an enforcer path that does not exist or lacks a recorded failing commit, and it ships with a self-test proving it detects that violation.
- prove_enforcer <rule-id> demonstrates failure on the recorded commit for every seeded rule, including the openspec-path-stability, CI-coverage and skill-loader-frontmatter guards.
- The AGENTS.md rule-to-enforcer table is generated from the registry, and a drift check fails when they diverge.
- A waiver with a past expiry date, or one missing a reason or approver, fails the waiver guard.
- The registry documents the escalation rule (a docs-level rule corrected twice is flagged for promotion) as an interface for intervention records, and adds no correction store or mining logic.
