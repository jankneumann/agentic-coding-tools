# Tasks: Inject citable principle files into archetype prompts

These tasks run in the sequential tier as a single package, `wp-main`. Each test task comes before the code it covers.

## 1. Principle files and linter

- [x] 1.1 Write failing tests for the principle-file linter in
  `skills/tests/principles/test_principle_files.py`. The tests cover:
  - the real files pass
  - a missing or empty bar, a missing or empty trigger, and a bar over the cap
  - a malformed rule link and a rule link to an unknown registry id
  - an id that does not match the file name, and an unknown frontmatter key
  - a file with no frontmatter

  Spec scenarios: principle-files, Principle file format (all).
  Design decisions: D1, D2, D8. Dependencies: none.
- [x] 1.2 Implement `scripts/principle_files.py check`. It reuses ri-05's
  `enforcement_registry` `ID_RE`/`load_registry`/`rules_of`. Dependencies: 1.1.
- [x] 1.3 Write `docs/principles/README.md` and the five seed files. Only
  `test-behaviour-not-wiring` links a rule (`vacuous-worker-result-rejected`).
  Dependencies: 1.2.

**Checkpoint A**: the linter tests are green, `check` exits 0 on the repository, and ruff is clean.

## 2. AGENTS.md index

- [x] 2.1 Write failing tests in `skills/tests/principles/test_principle_index.py`
  for these cases:
  - rendered content
  - drift reported by `render --check`
  - `render --write` is idempotent
  - every index link resolves

  Spec scenarios: AGENTS.md principle index (both).
  Design decisions: D3. Dependencies: 1.2.
- [x] 2.2 Implement `render` and add the two-line index to the Rule Enforcement
  section of AGENTS.md. AGENTS.md must stay at 120 lines or fewer. Dependencies: 2.1.

## 3. Session-log citations

- [x] 3.1 Write a failing round-trip test that renders and then parses a
  Decision carrying `principles`. Also cover the omitted payload key and schema
  acceptance. The test goes in `skills/tests/principles/test_phase_record_principles.py`.
  Spec scenarios: Principles round-trip through the phase record.
  Design decisions: D6. Dependencies: none.
- [x] 3.2 Implement the `Decision.principles` field, rendering, parsing and the
  payload handling in `skills/session-log/scripts/phase_record.py`. Add the
  optional `principles` property to the phase-record schema. Document citations
  in `skills/session-log/SKILL.md`. Dependencies: 3.1.
- [x] 3.3 Write failing tests in `skills/tests/principles/test_principle_citations.py`
  for these cases:
  - an unknown id fails
  - a known id passes, with "read check not evaluated"
  - a known id that was not read fails when a transcript is given
  - a read in Claude, Codex or normalized transcript formats passes
  - `--phase` filtering
  - `--all` over the repository passes

  Spec scenarios: Session-log principle citations (first four).
  Design decisions: D7. Dependencies: 1.2.
- [x] 3.4 Implement `citations`. Dependencies: 3.3.

**Checkpoint B**: all `skills/tests/principles` tests are green.

## 4. Archetype injection

- [x] 4.1 Write failing tests in `agent-coordinator/tests/test_archetype_principles.py`
  for these cases:
  - every mapped phase resolves to a prompt that contains each listed id and bar,
    with the block after the procedure sentence
  - an archetype without principles resolves unchanged
  - an unknown id fails the load
  - the shipped roster stays within the budget
  - an over-budget roster is rejected
  - a roster with no principles never needs the directory
  - the Dockerfile copies `docs/principles/`

  Spec scenarios: agent-archetypes, Archetype principle injection (all), and
  Principles block size budget (both). Design decisions: D4, D5. Dependencies: 1.3.
- [x] 4.2 Implement `agent-coordinator/src/principle_pointers.py`, which covers
  the directory lookup, the frontmatter reader, block rendering and the budget.
  Then extend `agents_config.py` with the schema (`principles` field and
  `schema_version` 5), `ArchetypeConfig.principles`, load-time resolution and the
  single injection point. Update both copies of `archetypes.schema.json`.
  Dependencies: 4.1.
- [x] 4.3 Add the `principles:` lists from design D5 to `archetypes.yaml` and bump
  it to schema version 5. Add the Dockerfile COPY line. Dependencies: 4.2.

**Checkpoint C**: these coordinator test suites are green: archetype, agents_config, archetypes_yaml and phase-resolution.

## 5. CI and integration

- [x] 5.1 Add `tests/principles` to `skills/pyproject.toml` testpaths. Add
  `check`, `render --check` and `citations --all` steps to the
  `enforcement-proofs` CI job. Dependencies: 1.2, 2.2, 3.4.
- [x] 5.2 Run these checks:
  - the full set of affected suites and ruff
  - `enforcement_registry.py check` / `render --check`
  - `make decisions` drift
  - the path-stability guard
  - `openspec validate --strict`

  Dependencies: all.
