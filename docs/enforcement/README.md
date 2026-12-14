# Rule-to-Enforcer Registry

A project rule is only as strong as the thing that fails when it is broken. This
registry records, for each rule, what enforces it and the evidence that the
enforcer actually fails: a real commit it rejects.

- Registry: [`rules.yaml`](rules.yaml)
- Tooling: [`scripts/enforcement_registry.py`](../../scripts/enforcement_registry.py)
  and the [`scripts/prove_enforcer.py`](../../scripts/prove_enforcer.py) shortcut
- Self-tests: [`skills/tests/enforcement/`](../../skills/tests/enforcement/)
- Generated view: the "Rule Enforcement" table in [`AGENTS.md`](../../AGENTS.md)

## Levels

Fix a rule at the strongest level that can hold it. From strongest to weakest:

| Level | Meaning |
|-------|---------|
| `architecture` | The structure makes the violation impossible (module boundary, single writer). |
| `types` | A type checker rejects the violation. |
| `lint` | A linter or static check rejects it. |
| `test` | A test fails when the rule is broken. |
| `docs` | Written down only. Nothing fails. |

## Row schema

The schema is small and closed: an unknown key fails the registry check, so the
file cannot quietly grow a second purpose.

```yaml
schema_version: 1
escalation: { ... }          # see "Escalation interface"
rules:
  - id: openspec-path-stability          # kebab-case, unique
    statement: Tests never pin a literal openspec/changes/<change-id>/ path.
    level: test                           # one of the five levels
    enforcer: skills/tests/openspec_paths/test_change_path_stability.py
    proven_failing_commit: 90b81d15...    # full 40-char SHA on main
    source: docs/guides/openspec-path-stability.md   # where the rule is written
    prove:                                # optional
      select: test_no_test_pins_a_real_change_directory   # pytest -k
      expect: pins a real OpenSpec change directory        # must appear in output
      support: [skills/tests/_shared/openspec_paths.py]    # extra files to overlay
```

Every row whose level is not `docs` must name an `enforcer` file that exists and a
`proven_failing_commit` that is a full SHA. A `docs` row sets both to `null`.
`python scripts/enforcement_registry.py check` validates all of this, and the
guard test in `skills/tests/enforcement/` runs the same check in CI.

## Proving an enforcer

```bash
python scripts/prove_enforcer.py <rule-id>
python scripts/prove_enforcer.py --all       # every non-docs row
```

The proof exports the recorded commit with `git archive`, overlays today's
enforcer (and any `prove.support` files) on top, and runs pytest from the
enforcer's nearest `pyproject.toml`. It counts as proven only when pytest exits 1
(tests failed) and, if `prove.expect` is set, that text appears in the output. A
collection error (exit 2) or a pass is not proof. The recorded commit must be in
local history; a shallow clone needs `git fetch --unshallow`. The
`enforcement-proofs` CI job runs `--all` with full history.

To add a rule: write the enforcer, find (or make) the commit it fails on, add the
row, run `prove_enforcer.py <rule-id>`, then regenerate the table.

A rule with pre-existing violations can carry a shrink-only grandfather list
instead of per-line waivers: `plan-artifact-lint` keeps
`plan-lint-baseline.txt`, whose listed changes only warn in CI and which may not
gain entries relative to the base branch (see `skills/references/plan-lint.md`).

## Generated table

The AGENTS.md table between the `GENERATED: begin/end enforcement-rules` markers
is rendered from the registry. Edit `rules.yaml`, then run:

```bash
python scripts/enforcement_registry.py render --write   # regenerate
python scripts/enforcement_registry.py render --check   # drift check (CI)
```

## Waivers

A waiver is a line-level exception written in a comment. It needs all four fields;
anything missing, an unknown rule, or an expiry date in the past fails the waiver
guard (`python scripts/enforcement_registry.py waivers`), and an invalid waiver
suppresses nothing.

```text
# enforcement-waiver: rule=<rule-id> expires=<YYYY-MM-DD> approver=<who> reason=<why>
```

- A comment on a line of its own covers the next line; a trailing comment covers
  its own line.
- `reason=` takes the rest of the line (a closing `-->` or `*/` is dropped).
- Values in `<angle brackets>` are documentation placeholders and are ignored.
- An enforcer opts in by asking `waived_lines(text, rule_id)` which lines to skip.
  Today the `openspec-path-stability` guard does.

There is no repository-wide waiver list: the waiver sits next to the line it
excuses, and the expiry forces it to be revisited.

## Escalation interface

A `docs`-level rule that has been corrected twice is flagged for promotion to a
stronger level. The registry defines this as an interface, not as data:

- Intervention records (owned elsewhere) cite the rule they correct by `rule_id`.
- The consumer counts its own records and calls
  `promotion_due(rule, corrections)`, which returns true when a `docs` rule's
  count reaches `escalation.threshold` (2).

The registry stores no corrections and contains no mining logic; its closed schema
rejects fields that would turn it into a correction store.

## Non-goals

- No correction store, transcript mining, or automatic promotion.
- No enforcement of `docs` rules beyond listing them.
- No language support beyond pytest enforcers in the first version.
