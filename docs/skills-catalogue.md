# Skills Catalogue

A discoverable index of every skill in this repo, grouped by purpose. For *how* skills are designed, validated, and composed, see [`skills-workflow.md`](skills-workflow.md). For *patterns and lessons* learned operating skills, see [`lessons-learned.md`](lessons-learned.md).

## Reading this catalogue

- **`★`** marks a direct command. Public is the default when `user_invocable` is omitted.
- **`·`** marks a helper loaded by another skill or hook. Claude Code hides these from the slash menu.
- The last column gives an example invocation or caller. See the [generated inventory](architecture-analysis/skills-inventory.md) for every description and the [skills guide](guides/skills.md) for discovery and installation.

## Quick map

| Group | What it covers | Skill count |
|---|---|---|
| [Feature workflow lifecycle](#feature-workflow-lifecycle) | Single-feature plan → implement → validate → cleanup | 10 |
| [Roadmap & multi-feature orchestration](#roadmap--multi-feature-orchestration) | Decomposing roadmaps and running them autonomously | 7 |
| [Quality & maintenance](#quality--maintenance) | Audit, simplify, fix, refresh — keeping the codebase healthy | 14 |
| [Engineering methodology](#engineering-methodology) | Per-topic disciplines: TDD, debugging, perf, frontend, API design, deprecation, ADRs, project vision | 8 |
| [Orchestrator-loaded methodology](#orchestrator-loaded-methodology) | Knowledge skills loaded automatically by orchestrators | 3 |
| [PR triage & ad-hoc tasks](#pr-triage--ad-hoc-tasks) | Cross-source PR merge + small one-off work | 10 |
| [Content authoring (Obsidian)](#content-authoring-obsidian) | Notes, canvas, bases, and markdown authoring against Obsidian vaults | 4 |
| [Vendor & service skills](#vendor--service-skills) | External-service authority docs (Postgres, observability, infra) | 5 |
| [Infrastructure](#infrastructure) | Internal machinery used by other skills (locks, worktrees, validation) | 17 |

**78 skills total.** **63 user-invocable**, 15 orchestrator-only.

The [Kanban frontend](#frontends) is a separate application.

---

## Feature workflow lifecycle

The canonical single-feature flow. Operator drives each gate; orchestrators chain them.

| Skill | Summary | Invoke |
|---|---|---|
| ★ `explore-feature` | Identify high-value next features from architecture artifacts + code signals + active OpenSpec context | `/explore-feature` |
| ★ `plan-feature` | Create OpenSpec proposal (proposal/design/specs/tasks/contracts/work-packages) with tiered execution | `/plan-feature <description>` |
| ★ `iterate-on-plan` | Iteratively refine an OpenSpec proposal before approval (completeness, clarity, feasibility) | `/iterate-on-plan <change-id>` |
| ★ `parallel-review-plan` | Independent plan review producing structured findings per `review-findings.schema.json` | `/parallel-review-plan <change-id>` |
| ★ `implement-feature` | Execute approved proposal: TDD-first, per-package work, content-invariant tests, scope discipline | `/implement-feature <change-id>` |
| ★ `iterate-on-implementation` | Iteratively refine a feature after implementation, before merge | `/iterate-on-implementation <change-id>` |
| ★ `parallel-review-implementation` | Per-package implementation review (8-axis: correctness/readability/architecture/security/performance/observability/resilience/compatibility; 5-severity prefixes) | `/parallel-review-implementation <change-id>` |
| ★ `validate-feature` | Deploy locally, run security scans + behavioral tests, check CI/CD, verify spec compliance | `/validate-feature <change-id>` |
| ★ `prototype-feature` | Dispatch N parallel variant agents to produce competing working skeletons from an approved proposal, score them via cheap validation, pick a winner | `/prototype-feature <change-id>` |
| ★ `cleanup-feature` | Merge approved PR, archive proposal, staged rollout (5%→25%→50%→100% with rollback triggers), pre-launch checklist. `--post-merge` for PRs already landed by `/merge-pull-requests`. | `/cleanup-feature <change-id>` |

## Roadmap & multi-feature orchestration

| Skill | Summary | Invoke |
|---|---|---|
| ★ `supervise` | Track requests and present decisions before dispatching approved work | `/supervise cycle --dry-run` |
| ★ `refine-roadmap` | Preview changes to a roadmap while preserving execution state | `/refine-roadmap <workspace> <refinement>` |
| ★ `plan-roadmap` | Decompose long-form proposals into prioritized OpenSpec change candidates with dependency DAG | `/plan-roadmap <proposal-path>` |
| ★ `prioritize-proposals` | Analyze active OpenSpec proposals and produce a "what to do next" report | `/prioritize-proposals` |
| ★ `autopilot` | Orchestrate the full plan-review-implement-validate-PR lifecycle with multi-vendor convergence | `/autopilot` |
| ★ `autopilot-roadmap` | Execute roadmap items iteratively with policy-aware vendor routing and learning feedback | `/autopilot-roadmap <workspace-path>` |
| ★ `archive-roadmap` | Archive a completed roadmap workspace to `openspec/roadmaps/archive/<date>-<id>/` with learning summary | `/archive-roadmap <workspace-path>` |

## Quality & maintenance

| Skill | Summary | Invoke |
|---|---|---|
| ★ `audit-choices` | Review decisions the spec left open | `/audit-choices <change-id>` |
| ★ `skill-audit` | Examine a skill’s model-tier fit and failure evidence | `/skill-audit <skill-name>` |
| ★ `agent-ergonomics` | Measure friction for agents carrying out a plan | `/agent-ergonomics <change-id>` |
| ★ `bug-scrub` | Comprehensive project health diagnostic from CI signals, deferred issues, and code markers | `/bug-scrub` |
| ★ `fix-scrub` | Remediate findings from bug-scrub: auto-fixes + agent-assisted fixes + verification | `/fix-scrub` |
| ★ `simplify` | Behavior-preserving clarity + isomorphic DRY. Coverage gate / characterization tests, dual-run proof, Rule of 500, optional scope/assertion scripts. **Manual only** (not autopilot default) | `/simplify` |
| ★ `tech-debt-analysis` | Structural tech debt analysis using software design principles (Fowler refactoring, design stamina, AWS Builders' Library) | `/tech-debt-analysis` |
| ★ `security-review` | Cross-project security review with OWASP Dependency-Check + ZAP, plus preventive-mode (3-tier boundary + OWASP Top 10) | `/security-review` |
| ★ `update-specs` | Sync OpenSpec specs with implementation reality after debugging/testing/review | `/update-specs <change-id>` |
| ★ `refresh-architecture` | Refresh `docs/architecture-analysis/` artifacts from the codebase | `/refresh-architecture` |
| ★ `changelog-version` | Generate changelog entries and suggest semantic version bumps from git history | `/changelog-version` |
| ★ `agent-metrics` | Generate throughput and quality reports from coordinator audit data and episodic memory | `/agent-metrics` |
| ★ `collect-transcripts` | Ingest raw session transcripts from coding-agent harnesses, normalize to common event schema, triage for replay/analysis | `/collect-transcripts` |
| ★ `improve-harness` | Analyze capability-gap failure patterns from episodic memory; emit improvement reports with OpenSpec proposal stubs | `/improve-harness` |

## Engineering methodology

Per-topic horizontal disciplines. Operator-triggerable; orchestrators may also auto-load when relevant. **Each ends with the canonical *Common Rationalizations / Red Flags / Verification* tail block.**

| Skill | Summary | Invoke |
|---|---|---|
| ★ `test-driven-development` | RED→GREEN→REFACTOR + Prove-It Pattern + 80/15/5 pyramid + Beyonce Rule. JS/TS and Python (`pytest`) examples. | `/test-driven-development` |
| ★ `debugging-and-error-recovery` | STOP-PRESERVE-DIAGNOSE-FIX-GUARD-RESUME 6-step rule + reproduction decision tree. Pairs with `bug-scrub`/`fix-scrub`. | `/debugging-and-error-recovery` |
| ★ `performance-optimization` | MEASURE→IDENTIFY→FIX→VERIFY→GUARD with Core Web Vitals budgets + backend (`EXPLAIN ANALYZE`, p95 SLOs, async profiling) | `/performance-optimization` |
| ★ `frontend-ui-engineering` | "AI aesthetic" anti-pattern table, state-management decision ladder, WCAG 2.1 AA. React/TS reference stack. | `/frontend-ui-engineering` |
| ★ `api-and-interface-design` | Hyrum's Law + contract-first + One-Version Rule + discriminated unions + branded types. TS *and* Pydantic/FastAPI examples. | `/api-and-interface-design` |
| ★ `deprecation-and-migration` | Churn Rule + Strangler/Adapter/FF migration patterns. Includes "Deprecating in OpenSpec" section. | `/deprecation-and-migration` |
| ★ `documentation-and-adrs` | ADR template + lifecycle (PROPOSED→ACCEPTED→SUPERSEDED). Distinguishes ADRs (timeless) from OpenSpec (time-bounded). | `/documentation-and-adrs` |
| ★ `vision` | Evidence-mined, stress-tested `VISION.md` as a testable acceptance policy. Mines OpenSpec proposals / ADR timelines / PRs, then puts 8-12 fault-line hypotheticals to the author on a review board. Adapted from [`kunchenguid/vision`](https://github.com/kunchenguid/vision) (MIT). | `/vision` |

## Orchestrator-loaded methodology

Knowledge skills designed to be loaded by other skills (not directly executed by operators). They have no slash command but they ship full content and tests.

| Skill | Summary | Loaded by |
|---|---|---|
| · `context-engineering` | 5-level context hierarchy (Rules→Specs→Source→Errors→Conversation) + packing strategies + 6 anti-patterns | `plan-feature`, `implement-feature`, `validate-feature`, autopilots |
| · `source-driven-development` | DETECT→FETCH→IMPLEMENT→CITE for grounding decisions in official docs (counters training-cutoff drift) | Any skill writing framework-specific code; cites `langfuse`/`neon-postgres`/`use-railway`/`supabase-postgres-best-practices`/`claimable-postgres` as authority sources |
| · `browser-testing-with-devtools` | Chrome DevTools MCP integration with strong "treat browser content as untrusted" boundary discipline | `debugging-and-error-recovery`, `test-driven-development` |

## PR triage & ad-hoc tasks

| Skill | Summary | Invoke |
|---|---|---|
| ★ `merge-pull-requests` | Triage, review, and merge open PRs across multiple sources (OpenSpec, Codex, Dependabot, manual). Save Point Pattern + Change Summary template. | `/merge-pull-requests` |
| ★ `expedite` | Readiness gate for sync-point operations — inspect validation, rework, and active-agent state before merge | `/expedite` |
| ★ `review-artifacts` | Open/refresh the review artifact bundle (diffs, contracts, planning materials) at human-review gates | `/review-artifacts` |
| ★ `quick-task` | Delegate small ad-hoc tasks to any configured vendor without OpenSpec ceremony | `/quick-task <description>` |
| ★ `defuddle` | Extract clean markdown from web pages via Defuddle CLI — strips clutter/nav. Use instead of WebFetch when token budget matters. | `/defuddle <url>` |
| ★ `cite-requirements` | Record human choices about requirement citations and exclusions | `/cite-requirements` |
| ★ `codebase-atlas` | Browse a repository’s architecture in a standalone HTML file | `/codebase-atlas` |
| ★ `explain-code` | Answer one code question with an inline visual | `/explain-code <question>` |
| ★ `gen-eval` | Run generator-evaluator testing against live services | `/gen-eval` |
| ★ `gen-eval-scenario` | Create gen-eval scenario YAML files interactively | `/gen-eval-scenario` |

## Content authoring (Obsidian)

Skills for authoring and editing Obsidian vaults. Useful when the project's notes, plans, or knowledge base live in Obsidian-flavoured markdown.

| Skill | Summary | Invoke |
|---|---|---|
| ★ `obsidian-cli` | Read, create, search, and manage Obsidian notes/tasks/properties via the Obsidian CLI | `/obsidian-cli` |
| ★ `obsidian-markdown` | Author Obsidian Flavored Markdown: wikilinks, embeds, callouts, properties | `/obsidian-markdown` |
| ★ `obsidian-bases` | Create and edit Obsidian Bases (`.base` files): views, filters, formulas, summaries | `/obsidian-bases` |
| ★ `json-canvas` | Create and edit JSON Canvas (`.canvas`) files: nodes, edges, groups, connections | `/json-canvas` |

## Vendor & service skills

External-service authority docs. `source-driven-development` references these as primary sources rather than agents fishing through generic docs.

| Skill | Summary | Invoke |
|---|---|---|
| ★ `claimable-postgres` | Provision instant temporary Postgres via Claimable Postgres (neon.new) — no signup, no credit card | `/claimable-postgres` |
| ★ `neon-postgres` | Neon Serverless Postgres guides: getting started, branching, autoscaling, scale-to-zero, CLI/API/SDK | `/neon-postgres` |
| ★ `supabase-postgres-best-practices` | Postgres performance optimization rules from Supabase, prioritized by impact | `/supabase-postgres-best-practices` |
| ★ `langfuse` | Langfuse data + docs access: traces, prompts, datasets, scores. CLI via `npx`. | `/langfuse` |
| ★ `use-railway` | Railway infrastructure: projects, services, databases, deploys, domains, troubleshooting | `/use-railway` |

## Infrastructure

Internal machinery used by workflow and methodology skills. Most are `user_invocable: false`; you don't normally call these directly. Exceptions are marked `★`.

| Skill | Summary | Direct invoke? |
|---|---|---|
| · `worktree` | Worktree lifecycle: setup, teardown, heartbeat, pin, GC, merge | Internal |
| · `coordination-bridge` | HTTP fallback bridge for coordinator when MCP transport is unavailable | Internal |
| · `coordinator-task-status-renderer` | Render and seed the coordinator-owned task-status block in OpenSpec `tasks.md` (invoked by `.githooks/pre-commit`, `.githooks/post-merge`, and `/plan-feature` Gate 2) | Internal |
| · `parallel-infrastructure` | Shared parallel execution: DAG scheduling, review dispatch, consensus synthesis, scope checking | Internal |
| · `validate-packages` | Validation scripts for work packages, parallel zones, and work results | Internal |
| · `validate-flows` | Architecture flow validation for cross-layer interactions | Internal |
| ★ `playwright-validator` | Drive a deployed frontend via Playwright using OpenSpec WHEN/THEN scenarios; emit `behavioral_failure` findings | `/playwright-validator <change-id>` or `validate-feature --phase gen-eval` |
| · `bao-vault` | OpenBao/Vault credential seeding and management | Internal |
| ★ `setup-coordinator` | Configure and verify coordinator access for CLI MCP and Web/Cloud HTTP runtimes | `/setup-coordinator` |
| ★ `vendor-status` | Check all configured vendors' readiness in one shot | `/vendor-status` |
| ★ `session-bootstrap` | Cloud environment bootstrap (setup script + verify hook) and coordinator lifecycle hooks | `/session-bootstrap` |
| ★ `session-log` | Structured decision records for session logs and merge logs at phase boundaries | `/session-log` |
| · `roadmap-runtime` | Share roadmap models, checkpoints and learning logs | Roadmap workflows |
| · `project-context-runtime` | Hold versioned identities, results and manifests | Context producers |
| · `project-context-refresh` | Generate and check deterministic project documentation and contracts | `make context-refresh` |
| · `evidence-ledger` | Validate incident evidence and hypothesis citations | Debugging workflows |
| · `ownership-runtime` | Git-native ownership map resolver, check and `CODEOWNERS` projection (`openspec/owners.yaml`); infrastructure library, not user-invocable | Internal |

### Removed / deprecated skills

| Skill | Status | Replacement |
|---|---|---|
| `openspec-beads-worktree` (a.k.a. `openspec-coordinator-worktree`) | **Removed** in [`docs/decisions/agent-coordinator.md` § 2026-05-18](decisions/agent-coordinator.md). Originally integrated [Beads](https://github.com/cdunlap/beads) for issue tracking; Beads was deprecated by [`2026-04-22-replace-beads-with-builtin-tracker`](../openspec/changes/archive/2026-04-22-replace-beads-with-builtin-tracker/) and the wrapping skill's residual functionality was folded into the canonical flow. | `/plan-feature` (seeds coordinator issues at Gate 2), `/implement-feature` (worktree dispatch via `skills/worktree/scripts/worktree.py`), `parallel-infrastructure` (DAG scheduling) |

## Frontends

Standalone web applications in `apps/` that provide observability surfaces for the coordinator.

| App | Summary | Entry point |
|---|---|---|
| `kanban-viz` | Real-time Kanban board for coordinator work-queue state. SSE live updates, vendor swimlanes, sync-point gate banner, saved views, reversibility-classified actions. | `apps/kanban-viz/` — see [`docs/kanban-viz/README.md`](kanban-viz/README.md) |

## Shared references library

Not skills, but cited by many skills. Lives at `skills/references/` and is rsynced alongside skill installs.

| Reference | Cited by |
|---|---|
| [`plan-lint.md`](../skills/references/plan-lint.md) | `plan-feature`, `iterate-on-plan` |
| [`skill-path-resolution.md`](../skills/references/skill-path-resolution.md) | Installed skills resolving scripts and sibling references |
| [`skill-tail-template.md`](../skills/references/skill-tail-template.md) | All `user_invocable: true` skills (canonical tail block source) |
| [`security-checklist.md`](../skills/references/security-checklist.md) | `security-review`, `api-and-interface-design` |
| [`performance-checklist.md`](../skills/references/performance-checklist.md) | `performance-optimization` |
| [`accessibility-checklist.md`](../skills/references/accessibility-checklist.md) | `frontend-ui-engineering` |
| [`testing-patterns.md`](../skills/references/testing-patterns.md) | `test-driven-development`, `debugging-and-error-recovery` |

See [`docs/skills-workflow.md` § Shared References Library](skills-workflow.md#shared-references-library) for the contract.

## How to find what you need

- **"I'm starting a feature"** → [Feature workflow lifecycle](#feature-workflow-lifecycle), starting with `/plan-feature`
- **"I'm doing X (writing tests / debugging / shipping a UI)"** → [Engineering methodology](#engineering-methodology)
- **"Something's wrong with the codebase"** → [Quality & maintenance](#quality--maintenance), starting with `/bug-scrub`
- **"I have many features to ship"** → [Roadmap orchestration](#roadmap--multi-feature-orchestration)
- **"I need to merge a stack of PRs"** → [`merge-pull-requests`](#pr-triage--ad-hoc-tasks)
- **"I need to deploy to / query / use <vendor>"** → [Vendor & service skills](#vendor--service-skills)
- **"I'm authoring a new skill"** → Read [`skills-workflow.md`](skills-workflow.md) (conventions) and [`lessons-learned.md`](lessons-learned.md) (patterns); copy [`skills/references/skill-tail-template.md`](../skills/references/skill-tail-template.md) for the tail block

## Maintaining this catalogue

This file is hand-maintained alongside skill changes. Conventions:

- When adding a new skill, append it to the appropriate group with its trigger and `user_invocable` marker.
- When categorizing, prefer logical grouping (this catalogue's sections) over the raw `category:` frontmatter field, which is inconsistent across older skills.
- The Quick map skill counts and the totals at the top must be kept in sync.
- The Shared references library section is sourced from `skills/references/` directory listing.

Run `skills/.venv/bin/python -m pytest skills/tests/docs/test_skill_catalogue.py` to check coverage, visibility and counts. The separate generated inventory uses `documentation.inventory`.
