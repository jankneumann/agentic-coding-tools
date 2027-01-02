# Workflow

Use the [catalogue](../skills-catalogue.md) to find a command or its internal helpers.
Feature workflows select a tier using coordinator availability and task complexity.
A skill installation does not register MCP servers. Check existing tools and the
[HTTP fallback](../cross-repo-setup.md#mcp-server-access) before changing client settings.

| Tier | When | Planning Artifacts | Execution |
|------|------|-------------------|-----------|
| **Coordinated** | Coordinator available | Contracts + work-packages + resource claims | Multi-agent DAG via coordinator |
| **Local parallel** | No coordinator, complex feature | Contracts + work-packages (no claims) | DAG via built-in Agent parallelism |
| **Sequential** | Simple feature | tasks.md + contracts + work-packages (single package) | Single-agent sequential |

```
/explore-feature [focus-area] (optional)               → Candidate shortlist for next work
/plan-feature <description>                            → Proposal approval gate
  /iterate-on-plan <change-id> (optional)              → Refines plan before approval
  /parallel-review-plan <change-id> (optional)         → Independent plan review (vendor-diverse)
  /prototype-feature <change-id> (optional)            → N parallel variant skeletons + human pick-and-choose
  /iterate-on-plan <change-id> --prototype-context <change-id>  → Convergence: synthesize variants into design.md/tasks.md
/implement-feature <change-id>                         → PR review gate (runs spec + evidence validation)
  /iterate-on-implementation <change-id> (optional)    → Refinement complete
  /audit-choices <change-id> | <base>..<head>          → Automatic at Step 11.5 of iterate-on-implementation; standalone on demand
  /parallel-review-implementation <change-id> (optional) → Per-package review (vendor-diverse)
/cleanup-feature <change-id>                           → Done (runs deploy + security validation before merge)

# Roadmap orchestration (multi-change decomposition + iterative execution)
/supervise intake "<request>"                           → Track a request in the right roadmap
/supervise cycle [--dry-run] [--force]                   → Discover, rank, and present decisions
/supervise execute <roadmap-path>                      → Dispatch an approved roadmap
/plan-roadmap <proposal-path>                          → Decompose proposal into prioritized roadmap
/refine-roadmap <workspace-path> <refinement>           → Preview and safely evolve an active roadmap
/autopilot-roadmap <workspace-path>                    → Execute roadmap items with learning feedback
```

See [Using Supervise](supervise.md) for the operator workflow and approval boundaries.

Validation is automatic: `/implement-feature` runs environment-safe checks (spec, evidence), `/cleanup-feature` and `/merge-pull-requests` run Docker-dependent checks (deploy, smoke, security, E2E) before merge. Both delegate to `/validate-feature` with `--phase` selectors. `/validate-feature` can also be invoked directly for a full manual pass.

Old `linear-*` and `parallel-*` prefixed names are accepted as trigger aliases (e.g., "parallel plan feature" triggers `/plan-feature` with at least local-parallel tier).

## Infrastructure Skills

- **`ownership-runtime`** resolves owners and projects `CODEOWNERS`.
- **`project-context-runtime`** defines the records used by **`project-context-refresh`** to generate and check documentation and contracts.

- **`coordination-bridge`** — Coordinator detection (`check_coordinator.py`) and HTTP fallback bridge
- **`parallel-infrastructure`** — Shared parallel execution scripts: DAG scheduler, review dispatcher, consensus synthesizer, scope checker. Also carries the deterministic review-preprocessing pipeline ported from alibaba/open-code-review (Apache-2.0): five-gate file selection, path-glob rule groups, ingest-time line resolution, per-vendor coverage scoring, a diff-grounded fact-check pass, and an optional `ocr-local` reviewer vendor — see the skill's own SKILL.md and openspec change `add-deterministic-review-preprocessing`
- **`roadmap-runtime`** — Shared roadmap library: artifact models, checkpoint management, learning-log helpers, sanitization, context assembly
- **`validate-feature`** — Validation phases (spec, evidence, deploy, smoke, security, e2e); called by implement-feature, cleanup-feature, and merge-pull-requests with `--phase` selectors
- **`parallel-review-plan`** / **`parallel-review-implementation`** — Vendor-diverse review utilities (used by implement-feature and autopilot)
- **`coordinator-task-status-renderer`** — Renders the coordinator-owned status block inside `openspec/changes/<id>/tasks.md`. The block (between `<!-- GENERATED: begin coordinator:tasks-status -->` / `end` markers) is an *informational projection* of coordinator state; the hand-authored checkboxes outside the block remain the authoritative source. Wired into `.githooks/pre-commit` (re-render on staged tasks.md), `.githooks/post-merge` (refresh after merges that touch tasks.md), and `/plan-feature` Gate 2 (seeds coordinator issues on Approve).
- **`audit-choices`** — Independent, read-only audit of implementation-time decisions made where the spec was silent, producing the `choices.json`/`choices.md` ledger pair. Invoked automatically and non-blockingly at `iterate-on-implementation` Step 11.5, and can also be run standalone against any change id or commit range. A change-id audit writes to `openspec/changes/<change-id>/`; a standalone commit-range audit writes instead to a dated run directory under `openspec/choices/` (mirroring `openspec/priorities/`, with a `latest.{json,md}` pointer and archive-not-delete retention), never under `openspec/changes/`. Open `needs-user` ledger entries surface at the `validate-feature` and `cleanup-feature` human decision points, the same way deferred tasks do — never a new gate.
- **`evidence-ledger`** — Schema (`openspec/schemas/evidence-ledger.schema.json`) and validator for the per-incident evidence ledger used by evidence-grounded debugging: provenance-stamped facts that are append-only across revisions, signals that pair exactly one variable fact with one control fact, and hypotheses that cite facts by id. Disputes go through a `reverify_request` plus a newly gathered fact, never an in-place edit. `scripts/evidence_ledger.py validate <ledger> [--previous <ledger>] [--json]` reports stable violation codes; see openspec change `define-evidence-ledger-schema-with-immutable-facts`

See [Parallel Agentic Development](../parallel-agentic-development.md) for the full implementation reference.

## Execution State vs. Work Queue

An autopilot run's authoritative execution state is `openspec/changes/<id>/loop-state.json`; the coordinator work queue is a derived distribution/claim projection of it, never the reverse. See the [work-queue truth/projection contract](work-queue-truth-projection.md) for the enforcement rules future dispatch implementers must follow (idempotent submission, outbox ordering, resume re-derivation).

## Observability Frontends

- **`apps/kanban-viz`** — Real-time Kanban board for coordinator work-queue state. Connects to the coordinator API via SSE for live updates; shows vendor swimlanes, sync-point gate banner, and saved views. This is an observability surface, not a skill — it lives in `apps/` not `skills/`. Dev server: `cd apps/kanban-viz && npm run dev`. See [`docs/kanban-viz/README.md`](../kanban-viz/README.md).
