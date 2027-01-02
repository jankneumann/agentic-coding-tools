# Project Guidelines

## Worktree Management

Start in the shared checkout for inspection. For local edits, use a managed worktree
from the current `origin/main`. Keep user settings, credentials and unrelated work
out of commits. [Worktree management](docs/guides/worktree-management.md) covers
isolated cloud runs, agent branches and sync-point exceptions.

## Workflow

Choose a [skill](docs/skills-catalogue.md) by task. The [workflow guide](docs/guides/workflow.md)
covers feature and roadmap approval gates, coordinated execution, local parallel
work and sequential runs. Check which coordinator tools are available before
registering a server. [MCP setup](docs/cross-repo-setup.md#mcp-server-access)
distinguishes project settings from changes that affect other repositories.

## Sub-Agent Authorization (standing grant)

Invoking `autopilot`, `autopilot-roadmap`, `plan-feature`, `implement-feature`,
`validate-feature`, `iterate-on-*`, `parallel-review-*`, `prototype-feature` or
`fix-scrub` in this repository **is the user's explicit request to spawn sub-agents**
within that skill. Use its dispatch model and the coordinator’s phase archetypes.
No additional per-run or per-phase confirmation is needed. Use inline or sequential
fallback only for genuine adapter or coordinator unavailability. Report the
affected phase and reason.

This grant covers `Agent(...)` and equivalent sub-agent dispatch inside those
skills. Ask first for `Workflow`, deep research or unrelated ad hoc dispatch.

## External Review Data-Sharing Authorization (standing grant)

For `merge-pull-requests` vendor review and parallel review workflows, the
owner authorizes sharing repository material, including private branch material,
with OpenAI Codex CLI / OpenAI, Google Antigravity CLI / Google, Pi with included
models, and Grok / X.AI. No per-run confirmation is needed. Other providers
require separate authorization.

Share only PR titles and descriptions, review comments, unified diffs, changed
files, tests, specifications and documentation needed for review and analysis.
Never transmit secrets, credentials, tokens, `.env` contents or unrelated
untracked files.

## Python Environment

Use `uv` and the worktree’s own `skills/.venv` or `agent-coordinator/.venv`.
See [Python environment](docs/guides/python-environment.md) for setup and checks.

## Git Conventions

Use `openspec/<change-id>`, conventional commits and the
[PR summary template](docs/guides/git-conventions.md). Rebase agent PRs and
squash dependency or automation PRs by default.

## Skills

Edit `skills/<name>/`. Put tests in `skills/tests/<name>/`. The installer replaces
`.claude/skills/` and `.agents/skills/`. Follow the [skills guide](docs/guides/skills.md)
to check discovery, regenerate the inventory and verify both mirrors.

## OpenSpec Path Stability in Tests

Resolve change directories at read time with `change_dir()` from `openspec_paths`.
Literal `openspec/changes/<change-id>/` paths break on archival.
See [OpenSpec path stability](docs/guides/openspec-path-stability.md).

## Rule Enforcement

Each project rule has one row in `docs/enforcement/rules.yaml`: its enforcement level, the enforcer, and a commit on `main` the enforcer is proven to fail on (`python scripts/prove_enforcer.py <rule-id>`). Exceptions are line-level waivers with a reason, an approver and an expiry date. The table below is generated; edit the registry, not the table.
See [enforcement registry guide](docs/enforcement/README.md) for the schema, levels, waiver syntax and the escalation interface.
Principles are judgement calls with a trigger and a checkable bar, one file each in `docs/principles/`, injected into archetype prompts; cite one in a session-log decision as `principle: <id>` only after reading it. See [principles guide](docs/principles/README.md).
Principles: <!-- GENERATED: begin principles-index -->[attack-the-premise](docs/principles/attack-the-premise.md) · [build-the-lever](docs/principles/build-the-lever.md) · [fix-root-causes](docs/principles/fix-root-causes.md) · [subtract-before-you-add](docs/principles/subtract-before-you-add.md) · [test-behaviour-not-wiring](docs/principles/test-behaviour-not-wiring.md)<!-- GENERATED: end principles-index -->

<!-- GENERATED: begin enforcement-rules -->
_Generated from [`docs/enforcement/rules.yaml`](docs/enforcement/rules.yaml); regenerate with `python scripts/enforcement_registry.py render --write`._

| Rule | Level | Enforcer | Proven failing on |
|------|-------|----------|-------------------|
| [openspec-path-stability](docs/guides/openspec-path-stability.md) | test | [`test_change_path_stability.py`](skills/tests/openspec_paths/test_change_path_stability.py) | `90b81d15c0d0` |
| [ci-test-coverage](openspec/specs/skill-workflow/spec.md) | test | [`test_ci_test_coverage.py`](skills/tests/ci_coverage/test_ci_test_coverage.py) | `b47dcaad976c` |
| [skill-loader-frontmatter](openspec/specs/skill-workflow/spec.md) | test | [`test_skill_loader_frontmatter.py`](skills/tests/_shared/test_skill_loader_frontmatter.py) | `ba4891b1b1a5` |
| [expedite-fails-closed-without-validation](openspec/specs/expedite/spec.md) | test | [`test_expedite.py`](skills/expedite/scripts/tests/test_expedite.py) | `707009c36d04` |
| [vacuous-worker-result-rejected](openspec/specs/parallel-infrastructure/spec.md) | test | [`test_package_executor.py`](skills/parallel-infrastructure/scripts/tests/test_package_executor.py) | `139b89bc8f0c` |
| [merge-pinned-to-reviewed-head](openspec/specs/merge-pull-requests/spec.md) | test | [`test_merge_pr_head_pin.py`](skills/merge-pull-requests/scripts/tests/test_merge_pr_head_pin.py) | `a97929c37fdb` |
| [plan-artifact-lint](skills/references/plan-lint.md) | test | [`test_plan_lint_gate.py`](skills/tests/plan-feature/test_plan_lint_gate.py) | `7254cf980d9e` |
| [conventional-commits](docs/guides/git-conventions.md) | docs | — | — |
| [managed-worktree](docs/guides/worktree-management.md) | docs | — | — |
<!-- GENERATED: end enforcement-rules -->

## Multiplayer Collaboration

Principles P1-P10 and the solo/team mode vocabulary for work shared across several human principals; solo mode adds no new prompts, gates, or PR checkpoints.
See [multiplayer collaboration guide](docs/guides/multiplayer-collaboration.md) for the principles, single-principal assumptions, and per-skill behavior.

## Documentation

Use the [documentation index](docs/guides/documentation.md) for foundational
reading, deployment guides, coordination contracts and generated references.
Keep shared guidance here. `CLAUDE.md` imports this file and adds Claude-only notes.

## Landing the Plane (Session Completion)

Complete the [seven handoff steps](docs/guides/session-completion.md).
Run the relevant checks, push the work branch and verify its upstream commit.
Work is incomplete until `git push` succeeds.
