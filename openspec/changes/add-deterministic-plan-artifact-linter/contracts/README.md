# Contracts: add-deterministic-plan-artifact-linter

No contract sub-types apply to this change:

- **OpenAPI:** none. The linter is a local CLI with no HTTP surface.
- **Database:** none.
- **Events:** none.
- **Type generation:** none, since no schema above exists.

The interfaces this change introduces are the `plan_lint.py` command line
(arguments, the `path:line: rule: message` finding format, exit codes 0/1/2)
and the baseline file format (one change id per line, `#` comments). They are
specified in `specs/plan-artifact-lint/spec.md`, documented for skill readers in
`skills/plan-feature/references/plan-lint.md`, and pinned by the tests under
`skills/tests/plan-feature/`.
