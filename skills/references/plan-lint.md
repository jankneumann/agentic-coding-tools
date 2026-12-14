# Plan Artifact Lint

`plan-feature/scripts/plan_lint.py` is a deterministic, stdlib-only linter for
OpenSpec plan artifacts. It checks the structure that `openspec validate
--strict` does not check: the sections and per-task fields the feature-workflow
templates ask for, and whether the references inside a plan resolve. It reads
files only. It never edits a plan and never calls a model.

## Invocation

```bash
# One or more changes (id resolves under openspec/changes/, then archive/)
python3 "<skill-base-dir>/scripts/plan_lint.py" <change-id> [<change-id> ...]
python3 "<skill-base-dir>/scripts/plan_lint.py" --change-dir path/to/change

# Every active change, with the grandfather baseline (the enforcement-proofs CI job)
python3 "<skill-base-dir>/scripts/plan_lint.py" --all --github --base-ref origin/main
```

From `iterate-on-plan`, use `"<skill-base-dir>/../plan-feature/scripts/plan_lint.py"`.

| Flag | Meaning |
|------|---------|
| `--require-section NAME` | Also require `## NAME` in proposal.md (repeatable) |
| `--json` | Machine-readable findings on stdout |
| `--github` | GitHub Actions `::error` / `::warning` annotations |
| `--baseline PATH` | Baseline for `--all` (default `docs/enforcement/plan-lint-baseline.txt`) |
| `--base-ref REF` | With `--all`: reject baseline entries absent at `REF` |

Exit codes: `0` no errors (warnings allowed), `1` at least one error,
`2` usage error (no target, unknown change, `--base-ref` without `--all`,
unknown ref).

## Findings

Each finding prints as `path:line: severity: rule: message`.

| Rule | Fires when |
|------|-----------|
| `missing-artifact` | proposal.md, tasks.md or every `specs/*/spec.md` is absent |
| `task-structure` | tasks.md has no numbered `- [ ] N.M` tasks |
| `proposal-section` | `## Why`, `## What Changes` or `## Impact` (or a `--require-section`) is missing or empty |
| `task-field` | A task lacks `**Files**:` or `**Dependencies**:`; a test/verification task lacks `**Spec scenarios**:` |
| `scenario-ref` | A `<capability>.<N>` reference is malformed, names no spec, or exceeds that spec's scenario count |
| `dependency-ref` | `**Dependencies**:` names a task number that does not exist |
| `design-ref` | `**Design decisions**:` names a `D<n>` that design.md does not define |
| `requirement-coverage` | An ADDED or MODIFIED requirement has no task citing any of its scenarios |
| `baseline-growth` | (`--all --base-ref`) a baseline entry is not on the base branch |
| `baseline-stale` | (`--all`, warning) a baseline entry is archived, missing or now passes |

Scenarios are numbered per spec file in document order, so `parser.3` is the
third `#### Scenario:` in `specs/parser/spec.md`. `None` is an accepted value
for any field. A field value may wrap onto the following lines; it ends at a
blank line, the next field, the next task or heading, or (when the value began
on the label line) a new list item. Checkboxes inside HTML comments, fenced code
(closed only by a fence of the same character and at least the opener's length)
and `<!-- GENERATED -->` blocks are ignored.

## Grandfather baseline

`docs/enforcement/plan-lint-baseline.txt` lists the active changes that failed
when the linter landed. Under `--all`, their findings are downgraded to
warnings; every other active change must pass. The list may only shrink: CI
passes `--base-ref`, and an entry missing from the base branch is a
`baseline-growth` error. Delete an entry when its change passes or is archived.
Single-change runs (`plan_lint.py <change-id>`) ignore the baseline.

## How skills surface findings

- **plan-feature** Step 9 runs the linter after `openspec validate --strict`.
  Fix every error before Gate 2; the findings belong in the Gate 2 summary if
  any remain.
- **iterate-on-plan** Step 3 records each lint error as a critical finding in
  the first iteration; Step 8 re-runs it as a quality check.

Neither skill's approval gates change: the linter adds findings, not a gate.
