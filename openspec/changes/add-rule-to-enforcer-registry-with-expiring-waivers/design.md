# Design: Add rule-to-enforcer registry with expiring waivers

## Context

Rules live in prose (`AGENTS.md`, `docs/guides/*.md`). Some are held by a
guard test, most only by goodwill, and none records proof that its enforcer
still catches the violation it was written for. Exceptions are hard-coded
allowlists inside guards with no reason, owner or end date. Phase 2 of the
`verification-enforcement-discipline` roadmap (ri-06 principle files, ri-07 the
plan linter, intervention records) needs one small, stable index of rules to
link to. This change builds that index and nothing that consumes it.

Capability: `enforcement-registry` (new).

## Goals

- One registry row per rule, with the enforcer and a commit it is proven to fail on.
- Machine checks for every acceptance outcome: registry guard, prove, table drift, waiver guard.
- A schema small enough that ri-06/ri-07 can depend on it without churn.

## Non-Goals

- No correction store, no correction mining, no counting of interventions
  (operator constraint; the escalation rule is documented as an interface only).
- No new skill. No change to `skills/shared/` (shipped to consumers).
- Principle files (ri-06), the plan linter (ri-07), wiring waivers into every
  guard, and migrating existing `ALLOWED`/`_EXEMPT` allowlists to waivers.
- Registering the guards added by this change itself (see D6).

## Decisions

### D1 — Registry file and schema

`docs/enforcement/rules.yaml`:

```yaml
schema_version: 1
escalation:            # the documented interface, not data about corrections
  applies_to_level: docs
  threshold: 2
  statement: >-
    A docs-level rule corrected twice is flagged for promotion to a stronger level.
  interface: >-
    Intervention records cite the rule by `rule_id`; the consumer counts them and
    calls promotion_due(). The registry stores no corrections.
rules:
  - id: openspec-path-stability          # kebab-case, unique
    statement: Tests never pin openspec/changes/<change-id>/ as a literal path.
    level: test                          # architecture | types | lint | test | docs
    enforcer: skills/tests/openspec_paths/test_change_path_stability.py
    proven_failing_commit: 90b81d15...   # full 40-hex SHA on main
    source: docs/guides/openspec-path-stability.md
    prove:                               # optional
      select: test_no_test_pins_a_real_change_directory   # pytest -k
      expect: pins a real OpenSpec change directory       # substring of output
      support: [skills/tests/_shared/openspec_paths.py]   # overlaid from HEAD
```

Row keys are a closed set; unknown keys fail the registry guard. That is what
keeps the file from growing a correction store. Levels are ordered strongest
first (architecture > types > lint > test > docs): fix at the highest level that
can hold the rule. A `docs` row may set `enforcer`/`proven_failing_commit` to
null; any other level requires both, the enforcer must exist, and the SHA must be
40 hex characters. `source` must exist so the table links to the prose.

*Rejected*: a `corrections` count per row (that is a second store); a separate
`waivers.yaml` (waivers belong next to the line they excuse, where review sees
them).

### D2 — One module under root `scripts/`

`scripts/enforcement_registry.py` holds the loader, validator, renderer, waiver
parser and prover, with a CLI: `check`, `render [--check|--write]`,
`waivers`, `prove <rule-id>|--all`. `scripts/prove_enforcer.py` is a thin entry
point so the roadmap's `prove_enforcer <rule-id>` is literal. Root `scripts/` is
not shipped by `install.sh` and is already the home of repo-only tooling
(`coverage_ratchet.py`). Tests load the module by file path
(`importlib.util.spec_from_file_location`) so they never put root `scripts/` on
`sys.path` (it has packages, `scripts/ci`, that would shadow others).

Pure helper `promotion_due(rule, corrections: int) -> bool` encodes the
escalation rule (`level == docs and corrections >= threshold`). The caller
supplies the count; nothing here reads or stores corrections.

### D3 — prove_enforcer

For a non-`docs` row:

1. `git cat-file -e <sha>^{commit}`; a missing commit (shallow clone) is a
   proof failure with a message that says to fetch full history.
2. `git archive <sha>` extracted into a fresh temp directory (no worktree, no
   checkout of the shared tree).
3. Overlay the current enforcer and each `prove.support` path from the working
   tree, so the proof asks "does today's enforcer catch the violation in that
   commit?".
4. Run `sys.executable -m pytest <enforcer> -q -rf -p no:cacheprovider
   [-k select]` with cwd at the enforcer's nearest ancestor holding a
   `pyproject.toml` in the export (so that commit's pytest config applies).
5. Pass iff exit code is 1 (tests failed) and, when set, `expect` appears in the
   output. Exit 0 (passed), 2 (collection/usage error), 5 (nothing collected) are
   proof failures: an enforcer that cannot import is not proven.

`--all` proves every non-`docs` row and exits non-zero if any fails. The proof
needs history, so it runs in a dedicated CI job with `fetch-depth: 0`; the unit
self-test builds a throwaway git repo in `tmp_path` instead.

Recorded commits must be on `main`: agent PRs are rebase-merged, which rewrites
branch SHAs, so a SHA from a PR branch would dangle after merge.

### D4 — Generated AGENTS.md table

A new "Rule Enforcement" section in `AGENTS.md` links `docs/enforcement/README.md`
and holds the table between `<!-- GENERATED: begin enforcement-rules -->` and
`<!-- GENERATED: end enforcement-rules -->`. Columns: Rule, Level, Enforcer,
Proven failing on (12-char SHA, or an em dash for `docs`). Rows keep registry
order. `render --write` rewrites the block; `render --check` and a drift test
fail when the block differs from a fresh render. The statement stays in the
registry (and the README) to keep AGENTS.md short. The marker id is distinct from
`project-context-refresh` blocks, whose producers do not touch AGENTS.md.

### D5 — Line-level waivers

Syntax, inside any comment form:

```
enforcement-waiver: rule=<id> expires=<YYYY-MM-DD> approver=<who> reason=<free text to end of line>
```

A waiver covers its own line, or the next line when the comment stands alone on
its line. The waiver guard runs `git grep -nI` for the marker over tracked files
and fails on: an unknown rule id, a missing or malformed `expires`, an expiry
before today (today injectable for tests), or an empty `reason` or `approver`.
Values written as `<placeholder>` are documentation and skipped, so the README
can show the syntax. The module and tests build the marker string at runtime, so
their own source never contains a live waiver.

Consumers call `waived_lines(text, rule_id, today) -> set[int]`, which returns
only lines covered by a *valid* waiver: an expired waiver stops suppressing at
once, and the guard reports it. `waived_lines` needs only the rule id, not the
registry file, so a consumer overlaid onto an old commit by `prove` still works
(the rule's `prove.support` overlays `scripts/enforcement_registry.py`). The
openspec-path-stability guard is the first consumer: it drops offences on waived
lines.

Waivers are scanned only in tracked text files. Markdown that documents the
syntax uses `<placeholder>` values, which the parser skips, so the README, this
design and the spec do not count as waivers.

### D6 — Seed rows

| id | level | enforcer | proven failing commit | why that commit |
|----|-------|----------|----------------------|-----------------|
| openspec-path-stability | test | skills/tests/openspec_paths/test_change_path_stability.py | 90b81d15c0d0 | `kanban_viz_files.py` pinned a change path |
| ci-test-coverage | test | skills/tests/ci_coverage/test_ci_test_coverage.py | b47dcaad976c | `agent-scenarios` suite not run by CI |
| skill-loader-frontmatter | test | skills/tests/_shared/test_skill_loader_frontmatter.py | ba4891b1b1a5 | `cite-requirements/SKILL.md` had no frontmatter |
| expedite-fails-closed-without-validation | test | skills/expedite/scripts/tests/test_expedite.py | 707009c36d04 | expedite reported ready without a validation report (ri-02) |
| vacuous-worker-result-rejected | test | skills/parallel-infrastructure/scripts/tests/test_package_executor.py | 139b89bc8f0c | zero verification steps passed (ri-04) |
| merge-pinned-to-reviewed-head | test | skills/merge-pull-requests/scripts/tests/test_merge_pr_head_pin.py | a97929c37fdb | PR status did not surface the head SHA (ri-01) |
| conventional-commits | docs | — | — | prose only |
| managed-worktree | docs | — | — | prose only |

Each SHA was proven by hand before implementation (export, overlay, pytest
exit 1 with the expected text). The skill-loader guard is not on `main` yet (it
lives on the unmerged `fix/cite-requirements-frontmatter` branch); this change
lands it with the frontmatter fix. Its failing commit is `ba4891b`, this
branch's base, where `cite-requirements` still lacks frontmatter.

The guards this change adds (registry, waiver, drift) are not seeded: their
failing commits would be branch SHAs that rebase-merge rewrites. Registering them
is a follow-up once they are on `main`.

### D7 — Tests and CI

Tests go in `skills/tests/enforcement/` (unique basenames, added to
`skills/pyproject.toml` `testpaths`) and run in the existing `test-infra-skills`
job: registry guard + self-tests, waiver guard + self-tests, table drift +
self-test, prove self-test against a synthetic repo, escalation interface. A new
CI job `enforcement-proofs` checks out with `fetch-depth: 0` and runs
`prove_enforcer.py --all` with the skills venv, following the existing job
template (runs-on expression, self-hosted refusal step, timeout).

### D8 — Documentation

`docs/enforcement/README.md`: schema, level ordering, waiver syntax (with
placeholders), prove usage, the escalation interface, and non-goals. AGENTS.md
gets the one-paragraph section plus the generated table.

## Risks / Trade-offs

- **Proofs depend on history.** Mitigated by the full-history CI job and a clear
  shallow-clone message; the unit tests do not need history.
- **Overlaying today's enforcer on an old tree can break imports.** That shows as
  exit 2 and fails the proof, which is the honest result; `prove.support` lists
  helpers to overlay.
- **Table drift on every rule edit.** Intended: `render --write` regenerates it.
