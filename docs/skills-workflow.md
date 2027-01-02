# Skills Workflow

A structured feature development workflow for AI-assisted coding. Skills are reusable Claude Code slash commands that guide features from proposal through implementation to completion, with human approval gates at each stage.

> Looking for the full list of skills with one-line summaries? See [`skills-catalogue.md`](skills-catalogue.md). This document covers *how* skills are designed and composed; the catalogue covers *what* each skill does. For a visual map of the flow and artifacts, see [`skill-flow/README.md`](skill-flow/README.md).

## Overview

The workflow breaks feature development into discrete stages, each handled by a dedicated skill. Every stage ends at a natural approval gate where a human reviews and approves before the next stage begins. This design supports asynchronous workflows where an AI agent can do focused work, then hand off for review.

## Design Principles

### Divergence is first-class on both sides of the approval gate

Most agent workflows treat the proposal-approval gate as a funnel: many ideas in, one approved plan out, one implementation. The reality is that *both* the generation side (before approval) and the review side (after approval) benefit from running multiple paths in parallel and synthesizing the best parts back together — what Uber called "let many AIs explore the design space" in their AI-prototyping write-up.

This workflow has divergence on both sides of the gate:

- **Generation side** — `/prototype-feature` dispatches N parallel variant agents (default 3) that each produce a working skeleton from the approved proposal under different angles (`simplest`, `extensible`, `pragmatic`). Humans pick-and-choose per aspect (data_model / api / tests / layout); `/iterate-on-plan --prototype-context` synthesizes the picks back into `design.md` and `tasks.md` before `/implement-feature` runs.
- **Review side** — `/parallel-review-plan` and `/parallel-review-implementation` dispatch N parallel reviewer vendors that produce competing finding sets; the consensus synthesizer reconciles confirmed/unconfirmed/disagreement findings into a single review report.

The two halves share the same parallel-infrastructure machinery (work queue, result schemas, consensus synthesizer extended with `VariantDescriptor` + `synthesize_variants`). Prototyping is opt-in (operator invokes it explicitly; `/iterate-on-plan` may emit a `workflow.prototype-recommended` advisory when uncertainty in the plan is high — ≥3 high-criticality clarity+feasibility findings in one batch).

#### Example: full prototype-aware workflow

```bash
# 1. Plan
/plan-feature "add a delivery-pipeline cache so reruns skip pre-computed work"

# 2. Iterate on the plan a few times to make sure the proposal is honest
/iterate-on-plan add-delivery-cache

# (Suppose iterate emits 3 high-criticality clarity+feasibility findings —
#  it appends a workflow.prototype-recommended advisory. You decide to act.)

# 3. Prototype: dispatch 3 variants under different angles
/prototype-feature add-delivery-cache
#   → prototype/add-delivery-cache/v1  (simplest)    — claude
#   → prototype/add-delivery-cache/v2  (extensible)  — codex
#   → prototype/add-delivery-cache/v3  (pragmatic)   — grok
#   → /validate-feature --phase smoke,spec scores each
#   → AskUserQuestion captures per-aspect picks
#   → openspec/changes/add-delivery-cache/prototype-findings.md written

# 4. Converge: synthesize picks back into design.md/tasks.md
/iterate-on-plan add-delivery-cache --prototype-context add-delivery-cache
#   → emits convergence.merge-data-model-v1-and-v2 (humans picked both)
#   → emits convergence.rewrite-tests (no variant got tests right)
#   → refines design.md and tasks.md on the FEATURE branch (not prototype branches)

# 5. Implement against the converged plan
/implement-feature add-delivery-cache
# …

# 6. Cleanup deletes the prototype/* branches alongside the feature branch
/cleanup-feature add-delivery-cache
```

## Unified Skills with Tiered Execution

Each workflow skill auto-selects its execution tier at startup based on coordinator availability and feature complexity:

| Tier | Coordinator | Artifacts | Execution |
|------|------------|-----------|-----------|
| **Coordinated** | Available | Contracts + work-packages + resource claims | Multi-agent DAG via coordinator |
| **Local parallel** | Unavailable | Contracts + work-packages (no claims) | DAG via built-in Agent parallelism |
| **Sequential** | Unavailable | Tasks.md only | Single-agent sequential |

```
# Single-change workflow
/explore-feature [focus-area]                          Candidate feature shortlist
/plan-feature <description>                            Proposal approval gate
  /iterate-on-plan <change-id> (optional)              Refines plan before approval
  /parallel-review-plan <change-id> (optional)         Independent plan review (vendor-diverse)
  /prototype-feature <change-id> (optional)            N parallel variant skeletons (divergence on the generation side)
  /iterate-on-plan <change-id> --prototype-context <change-id>   Convergence: synthesize variants back into design.md/tasks.md
/implement-feature <change-id>                         PR review gate (auto-validates: spec, evidence)
  /iterate-on-implementation <change-id>               Refinement complete
  /parallel-review-implementation <change-id>          Per-package review (vendor-diverse)
/cleanup-feature <change-id>                           Done (auto-validates: deploy, smoke, security, e2e)

# Multi-change roadmap orchestration (wraps the single-change workflow)
/plan-roadmap <proposal-path>                          Decompose proposal → prioritized roadmap
/autopilot-roadmap <workspace-path>                    Execute roadmap items with learning feedback
```

Validation is built into the workflow: `/implement-feature` runs environment-safe phases (spec compliance, evidence completeness), `/cleanup-feature` and `/merge-pull-requests` run Docker-dependent phases (deploy, smoke, security, E2E) before merge. All delegate to `/validate-feature --phase <phases>`. The skill can also be invoked directly for a full manual pass.

Old `linear-*` and `parallel-*` prefixed names are accepted as trigger aliases. Using a `parallel-*` trigger forces at least the local-parallel tier.

See [Parallel Agentic Development](parallel-agentic-development.md) for the full implementation reference.

## Prerequisites

- OpenSpec CLI at the version pinned in [`.openspec-version`](../.openspec-version):
  `npm install -g "@fission-ai/openspec@$(tr -d '[:space:]' < .openspec-version)"`.
  `scripts/setup-cli.sh` installs and updates it for you.

  Match the pin rather than taking whatever `@latest` gives you. `openspec
  validate --strict` semantics shift between minor releases, so a CLI that is
  merely newer or older reports failures CI does not see — a stale local 1.1.1
  once flagged an already-merged change that CI considered valid. CI installs
  this same pin and fails if the running binary disagrees with it (issue #318).
- Repository initialized for OpenSpec (once per repo): `openspec init`
- Validate environment before running workflow skills:
  - `openspec list`
  - `openspec list --specs`

```
/plan-feature <description>                            Proposal approval gate
  /iterate-on-plan <change-id> (optional)              Refines plan before approval
  /prototype-feature <change-id> (optional)            Dispatch N parallel variant skeletons; capture human pick-and-choose
  /iterate-on-plan <change-id> --prototype-context <change-id>   Convergence-aware refinement using variant outcomes
/implement-feature <change-id>                         PR review gate
  /iterate-on-implementation <change-id>               Refinement complete
  /refresh-architecture [mode] (optional)              Regenerate/validate architecture artifacts
  /validate-feature <change-id> (optional)             Live deployment verification (includes security scanning)
/cleanup-feature <change-id>                           Done
```

Optional discovery stage before planning:

```
/explore-feature [focus-area]                          Candidate feature shortlist
/refresh-architecture (optional)                       Fresh architecture context for planning
```

Architecture refresh callout:
- Default path: run `/refresh-architecture` before `/plan-feature` if `docs/architecture-analysis/` is stale, missing, or after substantial structural changes.
- Advanced modes: run `/refresh-architecture --validate` after `/implement-feature` or `/iterate-on-implementation`, and `/refresh-architecture --diff <base-sha>` before `/validate-feature`.

## Step Dependencies

| Step | Depends On | Unblocks |
|---|---|---|
| `/explore-feature` (optional) | Specs + active changes + architecture artifacts | Better-scoped `/plan-feature` inputs |
| `/refresh-architecture` (optional) | Source code + existing architecture artifacts | Current architecture context for planning, implementation checks, and validation |
| `/plan-feature` | Discovery/context | Proposal approval |
| `/iterate-on-plan` (optional) | Existing proposal | Higher-quality approved proposal |
| `/prototype-feature` (optional) | Approved proposal + spec deltas | N variant skeletons on `prototype/<change-id>/v<n>` branches; `prototype-findings.md` with pick-and-choose results |
| `/iterate-on-plan --prototype-context` (optional) | `prototype-findings.md` + variant diffs | Refined `design.md`/`tasks.md` with `convergence.*` findings synthesizing the picked aspects |
| `/implement-feature` | Approved proposal/spec/tasks | PR review |
| `/iterate-on-implementation` (optional) | Implementation branch | Higher-confidence PR |
| `/validate-feature` (optional) | Implemented branch | Cleanup decision (includes inline security scanning) |
| `/cleanup-feature` | Approved PR (+ optional validation) | Archived change + synced specs |

## Artifact Flow By Step

| Step | Consumes | Produces/Updates |
|---|---|---|
| `/explore-feature` | `openspec list`, `openspec list --specs`, `docs/architecture-analysis/*`, `docs/feature-discovery/history.json` (if present) | Ranked candidate list, recommended `/plan-feature` target, `docs/feature-discovery/opportunities.json`, updated `docs/feature-discovery/history.json` |
| `/refresh-architecture` | Codebase sources + existing `docs/architecture-analysis/*` | Updated architecture artifacts: `architecture.summary.json`, `architecture.graph.json`, `architecture.diagnostics.json`, `parallel_zones.json`, `architecture.report.md`, `views/*.mmd` |
| `/plan-feature` | Existing specs/changes, architecture context, runtime-native OpenSpec assets or CLI fallback | `openspec/changes/<id>/proposal.md`, `openspec/changes/<id>/specs/**/spec.md`, `openspec/changes/<id>/tasks.md`, optional `openspec/changes/<id>/design.md` |
| `/iterate-on-plan` | Proposal/design/tasks/spec deltas | Updated planning artifacts + `openspec/changes/<id>/plan-findings.md` |
| `/implement-feature` | Proposal/spec/design/tasks context | Code changes, updated `tasks.md`, `openspec/changes/<id>/change-context.md` (traceability skeleton + tests), feature branch/PR |
| `/iterate-on-implementation` | Implementation branch + OpenSpec artifacts | Fix commits + `openspec/changes/<id>/impl-findings.md` (+ spec/proposal/design/change-context corrections if drift found) |
| `/security-review` (standalone) | Repository source + optional target URL/spec + scanner prerequisites | Security scanner outputs (`docs/security-review/*`) and optional `openspec/changes/<id>/security-review-report.md` |
| `/validate-feature` | Running system + spec scenarios + changed files + `openspec/changes/<id>/change-context.md` | `openspec/changes/<id>/validation-report.md` (references change-context.md for spec compliance), `openspec/changes/<id>/change-context.md` (evidence populated), `openspec/changes/<id>/architecture-impact.md`, security scanner outputs (`docs/security-review/*`) |
| `/cleanup-feature` | PR state + `tasks.md` completion | Archived change (`openspec/changes/archive/...`), updated `openspec/specs/`, optional `openspec/changes/<id>/deferred-tasks.md` prior to archive |

## OpenSpec 1.0 Integration

High-level workflow skills stay stable, but their internals follow this precedence:

1. Agent-native OpenSpec assets for the active runtime
2. Direct `openspec` CLI fallback

When installed separately by OpenSpec, runtime assets can be found in the following locations. The toolkit installer does not supply these generated OpenSpec commands.
- Claude: `.claude/commands/opsx/*.md`, `.claude/skills/openspec-*/SKILL.md`
- Codex: `.agents/skills/openspec-*/SKILL.md`

Cross-agent mapping parity:

| Intent | Claude | Codex |
|---|---|---|
| Plan (new/ff) | `new`, `ff` | `openspec-new-change`, `openspec-ff-change` |
| Continue/findings | `continue` | `openspec-continue-change` |
| Apply | `apply` | `openspec-apply-change` |
| Verify | `verify` | `openspec-verify-change` |
| Archive | `archive` | `openspec-archive-change` |
| Sync | `sync` | `openspec-sync-specs` (alias of sync intent) |

CLI fallback commands:
- `openspec new change`
- `openspec status --change <id>`
- `openspec instructions <artifact|apply> --change <id>`
- `openspec archive <id> --yes`

## Coordinator Integration Model

### Canonical Skill Distribution

`skills/` is the source of truth for workflow skill content.

Runtime skill trees are synced mirrors:

- `.claude/skills/`
- `.agents/skills/`

Use the existing rsync workflow (no alternate distribution path):

```bash
skills/install.sh --mode rsync --agents claude,agents --deps none --python-tools none
```

Verify both copies with `bash skills/install.sh --check`. Use the
[catalogue](skills-catalogue.md) to distinguish direct commands from internal
helpers. [MCP registration](cross-repo-setup.md#mcp-server-access) is independent
of this sync.

### Optional: expose skills to the Grok CLI (operator setup)

The Grok CLI does not read the `.claude/skills/` or `.agents/skills/` mirrors.
To let `grok` discover the synced skills, an operator points it at the skill
trees via `~/.grok/config.toml`:

```toml
[skills]
paths = [
  "/path/to/repo/.claude/skills",
  "/path/to/repo/.agents/skills",
]
```

This is an operator-level, per-machine configuration — it is not created or
managed by `skills/install.sh`. See xAI's documentation on
[skills, plugins, and marketplaces](https://docs.x.ai/build/features/skills-plugins-marketplaces)
for the authoritative `[skills] paths` reference.

### Transport and Capability Flags

Integrated skills use a shared preamble (`docs/coordination-detection-template.md`) and set:

- `COORDINATOR_AVAILABLE`
- `COORDINATION_TRANSPORT` (`mcp|http|none`)
- `CAN_LOCK`
- `CAN_QUEUE_WORK`
- `CAN_HANDOFF`
- `CAN_MEMORY`
- `CAN_GUARDRAILS`

Transport model:

- CLI runtimes: MCP detection by tool availability
- Web/Cloud runtimes: HTTP detection via `skills/coordination-bridge/scripts/coordination_bridge.py`
- No coordinator: fallback to standalone skill behavior

Hook execution is capability-gated: a hook runs only when its `CAN_*` flag is true.

### Explicit Runtime Parity Tests (2 Providers x 2 Transports)

Run these checks before marking coordinator skill integration ready.

#### Preflight: canonical sync and mirror consistency

```bash
skills/install.sh --mode rsync --agents claude,agents --deps none --python-tools none
```

Verify representative integrated skills match canonical content:

```bash
for skill in explore-feature plan-feature implement-feature iterate-on-plan iterate-on-implementation validate-feature cleanup-feature security-review setup-coordinator; do
  diff -u "skills/$skill/SKILL.md" ".claude/skills/$skill/SKILL.md"
  diff -u "skills/$skill/SKILL.md" ".agents/skills/$skill/SKILL.md"
done
```

#### MCP matrix (local CLI)

Run once per runtime:

1. Claude Code CLI + MCP
2. Codex CLI + MCP

Assertions per runtime:

- Detection resolves `COORDINATION_TRANSPORT=mcp`
- `CAN_*` flags reflect exposed MCP tools
- `/implement-feature` only runs lock/queue/guardrail hooks when corresponding flags are true
- `/plan-feature` or `/iterate-on-plan` only runs handoff hooks when `CAN_HANDOFF=true`
- `/validate-feature` and `/iterate-on-*` only runs memory hooks when `CAN_MEMORY=true`

#### HTTP matrix (Web/Cloud)

Run once per runtime:

1. Claude Web + HTTP API
2. Codex Cloud/Web + HTTP API

Baseline HTTP assertion command:

```bash
python3 skills/coordination-bridge/scripts/coordination_bridge.py detect --http-url "$COORDINATION_API_URL" --api-key "$COORDINATION_API_KEY"
```

Assertions per runtime:

- Detection resolves `COORDINATION_TRANSPORT=http`
- Bridge capability flags match reachable HTTP endpoints (including partial capability cases)
- Integrated skill hooks honor capability gating
- Guardrail violations are informational in phase 1 and do not hard-block execution

#### Degraded fallback matrix (both transports)

For each of the six runtime dimensions above, simulate coordinator unavailability:

- MCP unavailable (disable coordinator MCP server/tools)
- HTTP unavailable (bad URL, network block, or invalid API key)

Expected behavior:

- Detection resolves `COORDINATION_TRANSPORT=none` and/or `COORDINATOR_AVAILABLE=false` as appropriate
- Skills continue standalone flow without coordinator-induced hard failure
- HTTP bridge helpers return `status="skipped"` for unavailable operations
- Lock cleanup/release paths remain best-effort and non-fatal

## Core Skills

### `/explore-feature`

Identifies what to build next using architecture diagnostics, active OpenSpec state, and codebase risk/opportunity signals (for example refactoring candidates, usability improvements, performance/cost opportunities).

**Method**:
- Scores opportunities with a weighted model (`impact`, `strategic-fit`, `effort`, `risk`) for reproducible ranking
- Buckets results into `quick-win` and `big-bet`
- Captures explicit `blocked-by` dependencies per candidate
- Uses recommendation history to avoid repeatedly surfacing unchanged deferred work

**Produces**:
- Ranked feature shortlist and one concrete recommendation to start with `/plan-feature`
- `docs/feature-discovery/opportunities.json` (machine-readable current ranking)
- `docs/feature-discovery/history.json` (recommendation history for future prioritization)

**Gate**: None (discovery/support step).

### `/plan-feature`

Creates an [OpenSpec](https://github.com/fission-ai/openspec) proposal for a new feature. The skill gathers context from existing specs and code using parallel exploration agents, then scaffolds a complete proposal with requirements, tasks, and spec deltas using runtime-native OpenSpec assets first and CLI fallback second.

**Produces**: `openspec/changes/<change-id>/` containing `proposal.md`, `tasks.md`, `design.md`, and spec deltas in `specs/`

**Gate**: Proposal approval — the human reviews the proposal before implementation begins.

### `/iterate-on-plan`

Refines an OpenSpec proposal through structured iteration. Each iteration reviews the proposal documents, identifies quality issues across seven dimensions (completeness, clarity, feasibility, scope, consistency, testability, parallelizability), implements fixes, and commits. Repeats until only low-criticality findings remain or max iterations (default: 3) are reached.

**Produces**: Iteration commits improving proposal documents, a parallelizability assessment, and a proposal readiness checklist.

**Gate**: Same as `/plan-feature` — the refined proposal still needs human approval.

### `/implement-feature`

Implements an approved proposal using a test-driven approach with full traceability from specs through contracts to tests.

The workflow enforces TDD structurally through task ordering and the `change-context.md` artifact:

1. **Plan phase** (`/plan-feature`): Test tasks are ordered *before* implementation tasks in `tasks.md`, with explicit references to spec scenarios, contract files, and design decisions they validate.
2. **Phase 1 — TDD RED** (`change-context.md`): Generates a Requirement Traceability Matrix mapping each spec requirement to its contract reference, design decision, and planned tests. Writes failing tests that assert against contracted interfaces and design choices.
3. **Phase 2 — TDD GREEN**: Implements code to make tests pass. Works through tasks sequentially or in parallel (for independent tasks with no file overlap).
4. **Phase 3 — Validation**: `/validate-feature` populates evidence in `change-context.md`.

Runs quality checks (pytest, mypy, ruff, openspec validate) and creates a PR. Uses runtime-native apply guidance first and `openspec instructions apply` as fallback.

**Produces**: Feature branch `openspec/<change-id>`, `change-context.md` (traceability matrix with contract refs, design decisions, code mapping, and evidence), passing tests, and a PR ready for review.

**Gate**: PR review — the human reviews the implementation before merge.

### `/iterate-on-implementation`

Refines a feature implementation through structured iteration. Each iteration reviews the code against the proposal, identifies improvements (bugs, edge cases, workflow issues, performance, UX), implements fixes, and commits. Supports parallel fixes for findings targeting different files. Also updates OpenSpec documents if spec drift is detected.

**Produces**: Iteration commits on the feature branch with structured findings summaries.

**Gate**: Same as `/implement-feature` — the refined PR still needs human review.

### `/validate-feature`

Deploys the feature locally with DEBUG logging and runs seven validation phases:

1. **Deploy** — Starts services via docker-compose
2. **Smoke** — Verifies health endpoints, auth enforcement, CORS, error sanitization, and security headers
3. **Security** — Runs OWASP Dependency-Check and ZAP against the live deployment (non-critical; degrades gracefully if prerequisites missing)
4. **E2E** — Runs Playwright end-to-end tests (if available)
5. **Architecture** — Validates architecture flows against changed files
6. **Spec Compliance** — Populates evidence in `change-context.md` by verifying each requirement against the live system (Phase 3 of the traceability matrix)
7. **Log Analysis** — Scans logs for warnings, errors, stack traces, and deprecation notices

Also checks CI/CD status via GitHub CLI. Produces a structured validation report (which references `change-context.md` for spec compliance details), security scanner outputs, and architecture-impact artifact, persists them to the change directory, and posts report results to the PR.

**Produces**: `openspec/changes/<change-id>/validation-report.md`, `openspec/changes/<change-id>/change-context.md` (evidence populated), `openspec/changes/<change-id>/architecture-impact.md`, and a PR comment.

**Gate**: Validation results — the human decides whether to proceed to cleanup or address findings.

### `/security-review`

Runs a reusable cross-project security gate with project profile detection and pluggable scanners. Supports OWASP Dependency-Check and ZAP container adapters (Podman/Desktop or Docker-compatible runtime), normalizes findings, and computes a deterministic `PASS`/`FAIL`/`INCONCLUSIVE` decision from a configurable threshold.

Security scanning is also available inline as a phase within `/validate-feature`, which is the recommended path for feature development workflows (ZAP benefits from the live deployment). Use `/security-review` standalone for ad-hoc scans, CI pipelines, or when you need security scanning without full validation.

**Produces**: canonical report outputs under `docs/security-review/` and optionally `openspec/changes/<change-id>/security-review-report.md`.

**Gate**: Security gate result — the human decides whether to remediate findings.

### `/cleanup-feature`

Merges the approved PR, migrates any open tasks (to coordinator issues or a follow-up OpenSpec proposal), archives the proposal via runtime-native archive guidance or CLI fallback, and cleans up branches.

**Produces**: Merged PR, archived proposal in `openspec/changes/archive/<change-id>/`, updated specs in `openspec/specs/`.

**Gate**: None — this is the final mechanical step.

## Supporting Skills

### `/refresh-architecture`

Regenerates, validates, or inspects `docs/architecture-analysis/` artifacts that describe code structure, cross-layer flows, and safe parallel modification zones.

**Modes**:
- Full refresh: `make architecture`
- Validate only: `make architecture-validate`
- Views only: `make architecture-views`
- Report only: `make architecture-report`
- Diff to baseline: `make architecture-diff BASE_SHA=<sha>`
- Feature slice: `make architecture-feature FEATURE="<files>"`

**Produces**: Updated architecture artifacts in `docs/architecture-analysis/` for planning context, implementation safety checks, and validation/reporting.

**Gate**: None (support/verification step).

### `/merge-pull-requests`

Triages, reviews, and merges open PRs from multiple sources: OpenSpec feature PRs, Jules automation PRs, Codex PRs, Dependabot/Renovate PRs, and manual PRs. Includes staleness detection and review comment analysis.

### `/prioritize-proposals`

Analyzes all active OpenSpec proposals against recent commit history. Produces a prioritized "what to do next" report optimized for minimal file conflicts and parallel agent work. Detects proposals that may already be addressed by recent commits or need refinement due to code drift.

### `/update-specs`

Updates OpenSpec spec files to reflect what was actually built. Used after implementation work where debugging, testing, code review, or interactive refinements revealed differences between the original spec and the final implementation.

### `/openspec-beads-worktree` — DEPRECATED (removed)

This skill has been **removed**. It originally integrated OpenSpec proposals with [Beads](https://github.com/cdunlap/beads) for issue tracking and a worktree-per-task execution model. After the `2026-04-22-replace-beads-with-builtin-tracker` change, issue tracking moved to the `agent-coordinator`'s built-in tracker, and the orchestration responsibilities were folded into other skills:

- **Issue seeding from OpenSpec tasks** → handled by `/plan-feature` Gate 2 (see [the status renderer](guides/workflow.md#infrastructure-skills))
- **Worktree-per-task dispatch** → handled by `/implement-feature` via `skills/worktree/scripts/worktree.py`
- **Parallel agent coordination** → handled by `parallel-infrastructure` (DAG scheduler) and the coordinator's lease/heartbeat system

If you have legacy references to `/openspec-beads-worktree`, replace them with the appropriate skill from the list above. The deprecation decision is recorded in [`docs/decisions/agent-coordinator.md`](decisions/agent-coordinator.md).

### `/bug-scrub`

Performs a comprehensive project health check by collecting signals from CI tools (pytest, ruff, mypy, openspec validate), existing reports (architecture diagnostics, security review), deferred OpenSpec issues, and code markers (TODO/FIXME/HACK/XXX). Aggregates all findings into a unified schema and produces a prioritized report.

**Method**:
- Runs signal collectors in parallel, each producing normalized `Finding` objects
- Aggregates, sorts by severity/age, and generates actionable recommendations
- Reports committed to `docs/bug-scrub/` for cross-agent access

**Produces**: `docs/bug-scrub/bug-scrub-report.md` (human-readable) and `docs/bug-scrub/bug-scrub-report.json` (machine-readable for `/fix-scrub`).

**Gate**: None (diagnostic/support step).

### `/fix-scrub`

Consumes the bug-scrub report and applies remediation. Classifies findings into three fixability tiers: auto (tool-native fixes like `ruff --fix`), agent (Task()-dispatched code fixes with file scope isolation), and manual (reported but not fixed). Runs quality verification after fixes and tracks OpenSpec task completions.

**Method**:
- Classifies findings → plans by file scope → applies auto-fixes → dispatches agent-fixes → verifies quality → commits
- Updates `tasks.md` checkboxes when deferred findings are resolved

**Produces**: `docs/bug-scrub/fix-scrub-report.md` with tier breakdown, files changed, tasks completed, and manual action items.

**Gate**: None — but prompts user before committing if regressions are detected.

**Workflow pair**: Run `/bug-scrub` first (diagnosis), then `/fix-scrub` (remediation).

## Roadmap Orchestration

The core workflow above handles **one OpenSpec change at a time**. For larger initiatives — long markdown proposals from Claude Chat, Perplexity, or ChatGPT Pro that describe multiple capabilities — the roadmap layer decomposes and orchestrates multiple changes.

```
/plan-roadmap <proposal-path>          Decompose proposal → prioritized roadmap
/autopilot-roadmap <workspace-path>    Execute roadmap items with learning feedback
```

### How it relates to the single-change workflow

The roadmap skills **wrap** the existing workflow rather than replacing it:

```
┌────────────────────────────────────────────────────────────────┐
│  /plan-roadmap                                                 │
│  1. Parse proposal → extract capabilities, constraints, phases │
│  2. Build candidate items with size validation (merge/split)   │
│  3. Construct dependency DAG                                   │
│  4. User approves candidates                                   │
│  5. Scaffold OpenSpec changes (one per approved item)           │
│     └── Each scaffolded change has proposal.md, tasks.md,      │
│         specs/, linked back to the parent roadmap               │
└────────────────────────────────────────────────────────────────┘
         │ produces roadmap.yaml + child OpenSpec changes
         ▼
┌────────────────────────────────────────────────────────────────┐
│  /autopilot-roadmap                                            │
│  For each ready item (dependency-aware, priority order):       │
│    ├── /plan-feature (if needed)                               │
│    ├── /implement-feature                                      │
│    ├── /iterate-on-implementation                              │
│    ├── /validate-feature                                       │
│    └── /cleanup-feature                                        │
│  Between items:                                                │
│    ├── Write learning entry (decisions, blockers, deviations)  │
│    ├── Ingest prior learnings before next item                 │
│    └── Replan: adjust priorities of pending items              │
│  On vendor limit:                                              │
│    └── Policy engine: wait / switch / fail-closed              │
└────────────────────────────────────────────────────────────────┘
```

### Key concepts

**Progressive disclosure learning log**: Each completed item writes a learning entry to `learnings/<item-id>.md`. Before executing the next item, the orchestrator loads only direct-dependency entries plus the 3 most recent — bounding context to O(k) not O(n). At 50+ entries, a compaction pass archives older entries.

**Vendor scheduling policy**: When a vendor hits rate/budget limits, the policy engine (`roadmap.yaml` → `policy` section) decides:
- `wait_if_budget_exceeded` (default): Pause until reset window
- `switch_if_time_saved`: Route to alternate vendor if cost ceiling allows
- Cascading failover: Recursive evaluation across vendors up to `max_switch_attempts_per_item`
- Fail closed: Block the item when no vendor can proceed

**Checkpoint resume**: Execution state persists in `checkpoint.json`. If interrupted, `/autopilot-roadmap` resumes from the last successful phase without duplicating work.

**Item failure handling**: Failed items are marked in the roadmap with a structured reason. Dependents transition to `blocked` or `replan_required`. The orchestrator continues with independent items rather than halting.

### Architecture

Three skill directories support roadmap orchestration:

| Skill | Role | Location |
|-------|------|----------|
| `roadmap-runtime` | Shared library (models, checkpoint, learning, sanitizer, context) | `skills/roadmap-runtime/` |
| `plan-roadmap` | Proposal decomposition and change scaffolding | `skills/plan-roadmap/` |
| `autopilot-roadmap` | Execution loop, policy engine, adaptive replanning | `skills/autopilot-roadmap/` |

Artifact schemas live at `openspec/schemas/roadmap.schema.json`, `checkpoint.schema.json`, and `learning-log.schema.json`.

### When to use roadmap vs single-change

| Scenario | Use |
|----------|-----|
| One capability, clear scope | `/plan-feature` → `/implement-feature` |
| Full lifecycle automation of one change | `/autopilot` |
| Long proposal with 3+ distinct capabilities | `/plan-roadmap` → `/autopilot-roadmap` |
| Multi-phase initiative with dependencies between capabilities | `/plan-roadmap` → `/autopilot-roadmap` |

## Design Principles

### Skills map to approval gates

Each skill ends at a natural handoff point where human approval is needed. `/plan-feature` stops at proposal approval, `/implement-feature` stops at PR review. This creates clean boundaries between AI work and human oversight.

### Creative and mechanical work are separated

Planning and implementation are creative work requiring judgment. Cleanup and archival are mechanical. Separating them into different skills allows the mechanical steps to be delegated or automated with higher confidence.

### Iteration happens at both creative stages

Both proposals and implementations benefit from structured refinement. `/iterate-on-plan` catches quality issues before implementation begins, while `/iterate-on-implementation` catches bugs and edge cases before PR review. Each uses domain-specific finding types and quality checks.

### Parallel execution is first-class

Task decomposition in proposals explicitly identifies dependencies and maximizes independent work units. The `Task()` tool with `run_in_background=true` enables concurrent agents without worktrees. File scope isolation via prompts prevents merge conflicts — each agent's prompt lists exactly which files it may modify.

### All planning flows through OpenSpec

Every non-trivial feature starts with an [OpenSpec](https://github.com/fission-ai/openspec) proposal. This creates a traceable record of decisions and requirements. Spec deltas ensure specifications stay updated as features are built.

### Merge strategy is origin-aware

PRs use a **hybrid merge strategy** that varies by origin. Agent-authored PRs (`openspec`, `codex`) use **rebase-merge** to preserve granular commit history — this makes `git blame` point to specific sub-changes and `git bisect` work at commit granularity rather than PR granularity. Dependency updates (`dependabot`, `renovate`) and automation PRs use **squash-merge** to keep main clean. The operator can override per-PR.

This hybrid approach is motivated by the observation that squash-merge's primary benefit (reducing cognitive clutter for humans scanning `git log`) is irrelevant for AI assistants, while its costs (lost history, broken `git branch --merged` detection causing stale branch accumulation) are amplified in agentic workflows. To support rebase-merge, `/implement-feature` requires clean conventional commits — one logical commit per task, not WIP fragments.

### Cross-agent parity is explicit

Generated OpenSpec assets for Claude and Codex must map equivalently to plan/apply/validate/archive intent. If one runtime drifts, docs and skill mappings should be corrected before rollout.

## Parallel Workflow Details

For the complete parallel workflow implementation reference — including work-package lifecycle, DAG scheduling, execution protocol, escalation handling, circuit breaking, and cross-feature coordination — see [`parallel-agentic-development.md`](parallel-agentic-development.md).

## Skill Tail-Block Convention

Every skill where `user_invocable: true` MUST end its `SKILL.md` with three sub-sections in this exact order:

1. `## Common Rationalizations` — a Markdown table with two columns ("Rationalization" / "Why it's wrong") naming at least three excuses an agent (or human) might use to skip the skill's discipline, with the counterargument for each.
2. `## Red Flags` — a bullet list of at least three observable signals that the skill is being violated (something a reviewer or sister-agent can scan for).
3. `## Verification` — a numbered checklist of at least three items a reviewer or agent runs to confirm the skill was actually applied.

**Why this exists.** The tail block turns a skill from prose into a testable contract. By predicting failure modes up front, the skill makes "I'll skip X because Y" auditable, gives reviewers concrete signals to look for, and gives the next agent a checklist that proves the skill was applied (not just nominally invoked).

**Canonical template.** Authors copy-paste from [`skills/references/skill-tail-template.md`](../skills/references/skill-tail-template.md). The template includes placeholder structures and one filled-in example per section.

**Enforcement.** Content invariants are tested by `assert_tail_block_present` in [`skills/tests/_shared/skill_invariants.py`](../skills/tests/_shared/skill_invariants.py). Each user-invocable skill ships a `skills/tests/<skill-name>/test_skill_md.py` that imports the assertion and runs it against its own `SKILL.md`. Skills missing the tail block fail their per-skill test.

**Exemptions.** `user_invocable: false` skills (infrastructure / orchestrator-loaded) are exempt — they're never directly executed by an operator and their invariants are tested by the calling skill.

## Shared References Library

The `skills/references/` directory hosts reusable Markdown checklists cited by multiple skills. Skills cite paths like `references/security-checklist.md`, which `install.sh` rsyncs to `.claude/skills/references/` and `.agents/skills/references/` so the relative path resolves at runtime.

Current contents:

- [`skill-tail-template.md`](../skills/references/skill-tail-template.md) — canonical tail-block template
- [`security-checklist.md`](../skills/references/security-checklist.md) — OWASP Top 10 prevention + secrets discipline
- [`performance-checklist.md`](../skills/references/performance-checklist.md) — frontend Core Web Vitals + backend latency budgets
- [`accessibility-checklist.md`](../skills/references/accessibility-checklist.md) — WCAG 2.1 AA
- [`testing-patterns.md`](../skills/references/testing-patterns.md) — test pyramid, AAA, DAMP, Beyonce Rule, Prove-It Pattern

The references library has no `SKILL.md` and is not auto-discovered as a skill. It is a sibling of skill directories under `skills/`, treated as a flat content library.

## `related:` Frontmatter Key

Skills may declare an optional `related:` key in frontmatter to cross-reference kindred skills. The key is **advisory** — declaring `related: [foo]` does not require `foo` to be installed before this skill, unlike `requires:`. Use `related:` for graph rendering and discovery; use `requires:` for hard dependencies.

```yaml
---
name: test-driven-development
description: ...
related:
  - debugging-and-error-recovery
  - browser-testing-with-devtools
---
```

`install.sh` validates that every `related:` target points to an existing skill at install time. Unknown targets emit a warning to stderr but do NOT fail the install. The content-invariant test framework's `assert_related_resolve` enforces validity at test time.

## Formal Specification

The skills workflow is formally specified with requirements covering iterative refinement, structured analysis, commit conventions, documentation updates, parallel execution patterns, worktree isolation, feature validation (with inline security scanning), bug-scrub signal collection, and fix-scrub remediation tiers.

See [`openspec/specs/skill-workflow/spec.md`](../openspec/specs/skill-workflow/spec.md) for the complete specification.

## Glossary

**Mission**: a long-horizon unit of work (hours to days) bounded by a human approval gate at start and end. In this repo, a Mission corresponds to one OpenSpec change-id flowing through `/plan-feature` → `/implement-feature` → `/validate-feature` → `/cleanup-feature`.
