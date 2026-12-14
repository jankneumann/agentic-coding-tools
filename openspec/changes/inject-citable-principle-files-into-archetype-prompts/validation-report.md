# Validation Report: inject-citable-principle-files-into-archetype-prompts

**Date**: 2026-12-14 · **Branch**: openspec/inject-citable-principle-files-into-archetype-prompts · **PR**: #793 · **Result**: PASS (on-branch scope)

**Provenance**: VALIDATE ran on code commit `3590e79ff`. This report is committed on top of it.

## Phase Status

| Phase | Status | Note |
|-------|--------|------|
| GATEKEEPER | DEGRADED | No sub-agent dispatch adapter was exposed (`phase_fallback_inline`). The signal-only fallback verdict `proceed` stood in for the judge, which did not run. |
| PLAN_REVIEW | pass (single vendor) | Only `claude_code` was dispatchable (`single_vendor_review`). There were no blocking findings. |
| IMPL_REVIEW | pass (single vendor) | Only `claude_code` was dispatchable (`single_vendor_review`). There were no blocking findings. |
| VAL_REVIEW | not applicable | `val_review_enabled` is false because there are no db-migration or security signals. |

## Deploy
**Status**: not applicable
This change adds docs, a repository script, skill code and a coordinator load-time resolver, but no new service. The image change is a single `COPY docs/principles/`. `test_dockerfile_ships_the_principles` pins it, and the CI `docker-smoke-import` job builds the image.

## Smoke Tests
**Status**: not applicable
Nothing is deployed. The static equivalent is the 25 coordinator tests, which resolve every shipped phase through `resolve_archetype_for_phase`.

## Security
**Status**: not applicable
There is no deployable surface. For context only (this is not a pass): the principles reader uses `yaml.safe_load`. The transcript scan reads JSON lines and executes nothing. No secrets are introduced.

## E2E Tests
**Status**: not applicable
There is no deployed service or browser surface.

## Spec Compliance
**Status**: pass
- `openspec validate inject-citable-principle-files-into-archetype-prompts --strict` reports the change as valid.
- Tasks 1.1 to 5.2 are all checked.
- principle-files, Principle file format:
  - The seeded principle files pass the linter: `test_seeded_principles_exist_and_pass` and `test_seeded_bars_carry_the_roadmap_wording`.
  - A file with no bar is rejected: `test_missing_bar_is_rejected` and `test_blank_bar_is_rejected`.
  - A file with no trigger is rejected: `test_missing_trigger_is_rejected`.
  - A rule link to an unknown registry id is rejected: `test_rule_link_to_unknown_registry_id_is_rejected`.
  - A malformed rule link is rejected: `test_malformed_rule_link_is_rejected`.
  - An id that differs from the file name is rejected: `test_id_must_match_file_name`.
  - An unknown frontmatter key is rejected: `test_unknown_key_is_rejected`.
- principle-files, AGENTS.md principle index:
  - The index lists every principle: `test_repo_index_links_every_principle_and_resolves`.
  - A stale index is reported: `test_adding_a_principle_makes_the_index_drift`.
- principle-files, Session-log principle citations:
  - A non-existent principle fails: `test_unknown_principle_id_fails`.
  - An existing principle passes the existence check: `test_known_principles_pass_and_say_read_check_not_run`.
  - A principle that was not read fails: `test_cited_but_never_read_fails_with_transcript`.
  - A principle that was read passes: `test_cited_and_read_passes`.
  - Principles round-trip through the phase record: `test_markdown_round_trip_preserves_principles` and `test_handoff_payload_omits_empty_principles_and_round_trips`.
- agent-archetypes, Archetype principle injection:
  - The prompt carries the id and the bar: `test_every_shipped_phase_prompt_carries_its_principles` and `test_block_follows_procedure_sentence`.
  - An archetype without principles is unchanged: `test_archetype_without_principles_is_byte_identical`.
  - An unknown id fails the load: `test_unknown_principle_fails_the_load_naming_archetype_and_id`.
- agent-archetypes, Principles block size budget:
  - The shipped roster stays within the budget: `test_shipped_principles_blocks_fit_the_budget`.
  - An over-budget roster is rejected: `test_over_budget_block_fails_the_load`.

## Evidence
**Status**: pass
- skills suites passed 2437 tests. The suites were:
  - principles
  - phase-record-compaction
  - session-log, including `test_claude_md_restructure` (AGENTS.md is 118 lines)
  - enforcement
  - openspec_paths (the path-stability guard)
  - ci_coverage
- agent-coordinator: `test_archetype_principles.py` passed 25 tests. The archetype, agents_config, phase-resolution, routing, discovery, migration and docker suites passed 505 tests.
- A mutation check removed the single append of the principles block. 12 of the 25 archetype tests then failed.
- These checks were clean:
  - `ruff check` on every changed Python file
  - mypy on `principle_pointers.py` and `agents_config.py`
  - `enforcement_registry.py check` and `render --check`
  - `principle_files.py check`, `render --check` and `citations --all`
  - `make decisions`, whose output is committed
  - `check_docker_imports`, which reports only an existing warning
- I ran `principle_files.py citations --transcript` against this session's own transcript. All 3 citations were found as read.

## CI Status
**Status**: skipped
CI on head `3590e79ff` had not finished when this report was written. The PR conversation records the CI result.
