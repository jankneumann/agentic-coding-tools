# Tasks: Add rule-to-enforcer registry with expiring waivers

Sequential tier, single package `wp-main`. Test tasks precede the code they cover.

## 1. Registry schema and guard

- [x] 1.1 Write failing tests for registry structure and registry-backed rows
  (`skills/tests/enforcement/test_enforcement_registry.py`): valid registry,
  unknown key, duplicate id, bad level, missing source, missing enforcer path,
  missing/short failing commit, docs row without enforcer, top-level unknown key;
  plus the guard over the real registry.
  Spec scenarios: enforcement-registry — Rule registry (all three);
  Registry-backed rows (all three); Registry rejects a correction store.
  Design decisions: D1, D2. Dependencies: none.
- [x] 1.2 Implement loader and validator in `scripts/enforcement_registry.py`
  (`load_registry`, `validate_registry`, CLI `check`). Dependencies: 1.1.
- [x] 1.3 Write failing tests for the escalation interface (declared block,
  `promotion_due` truth table). Spec scenarios: Escalation interface (all).
  Design decisions: D1, D2. Dependencies: 1.2.
- [x] 1.4 Implement the `escalation` block validation and `promotion_due`.
  Dependencies: 1.3.

**Checkpoint A** — registry guard and escalation tests green; ruff clean.

## 2. Seed rows and the skill-loader guard

- [x] 2.1 Land the skill-loader-frontmatter guard and per-skill test with the
  `cite-requirements` frontmatter fix (from `fix/cite-requirements-frontmatter`).
  Spec scenarios: Every seeded rule is proven. Dependencies: none.
- [x] 2.2 Write `docs/enforcement/rules.yaml` with the six registry-backed rows
  and two docs rows from design D6. Dependencies: 1.2, 2.1.

## 3. prove_enforcer

- [x] 3.1 Write failing tests for the prover against a synthetic git repo built
  in `tmp_path` (`test_prove_enforcer.py`): proven on exit 1 with expected
  text, not proven when the enforcer passes, not proven on collection error,
  not proven when the expected text is absent, not proven for an unknown commit,
  docs rows skipped by `--all`. Spec scenarios: Prove an enforcer (first three).
  Design decisions: D3. Dependencies: 1.2.
- [x] 3.2 Implement `prove_rule` / CLI `prove` and the `scripts/prove_enforcer.py`
  entry point. Dependencies: 3.1.
- [x] 3.3 Run `prove_enforcer.py --all` locally and record the result.
  Spec scenarios: Every seeded rule is proven. Dependencies: 2.2, 3.2.

**Checkpoint B** — all seeded proofs pass locally.

## 4. Generated AGENTS.md table

- [x] 4.1 Write failing tests (`test_enforcement_table.py`): render is
  deterministic, drift check passes on the real AGENTS.md, drift check fails on a
  tmp copy with an edited registry, missing markers are reported.
  Spec scenarios: Generated rule table (both). Design decisions: D4.
  Dependencies: 1.2.
- [x] 4.2 Implement `render_table`, `render [--check|--write]`; add the Rule
  Enforcement section and generated block to `AGENTS.md`. Dependencies: 4.1, 2.2.

## 5. Waivers

- [x] 5.1 Write failing tests (`test_enforcement_waivers.py`): parse own-line and
  next-line coverage, expired, missing/malformed expiry, missing reason, missing
  approver, unknown rule, placeholder skipped, invalid waiver never suppresses,
  guard over tracked files is clean. Spec scenarios: Line-level waivers (first
  three). Design decisions: D5. Dependencies: 1.2.
- [x] 5.2 Implement `parse_waivers`, `waiver_violations`, `waived_lines`, CLI
  `waivers`. Dependencies: 5.1.
- [x] 5.3 Write a failing test that the openspec-path-stability guard ignores a
  pinned path on a validly waived line and still reports an expired-waiver line.
  Spec scenarios: Valid waiver suppresses one finding. Dependencies: 5.2.
- [x] 5.4 Wire `waived_lines` into `test_change_path_stability.py`; add the
  module and its helper to the rule's `prove.support`. Dependencies: 5.3.

**Checkpoint C** — enforcement tests, openspec_paths guard, prove --all green.

## 6. CI and docs

- [x] 6.1 Add `tests/enforcement` to `skills/pyproject.toml` testpaths; add the
  `enforcement-proofs` CI job (full history) running `prove_enforcer.py --all`
  and `enforcement_registry.py check|render --check|waivers`. Design decisions: D7.
  Dependencies: 3.2, 4.2, 5.2.
- [x] 6.2 Write `docs/enforcement/README.md` (schema, levels, waivers, prove,
  escalation interface, non-goals). Design decisions: D8. Dependencies: 2.2.
- [x] 6.3 Run ci_coverage, ci_runners, docs and openspec_paths guards plus ruff;
  fix anything this change broke. Dependencies: 6.1, 6.2.

**Checkpoint D** — full local quality gates green; `openspec validate --strict`.
