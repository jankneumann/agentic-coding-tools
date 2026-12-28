# skill-workflow Specification

## Purpose
TBD - created by archiving change add-iterate-on-implementation-skill. Update Purpose after archive.
## Requirements
### Requirement: Iterative Refinement Skill
The system SHALL provide an `iterate-on-implementation` skill that performs structured iterative refinement of a feature implementation after `/implement-feature` completes and before `/cleanup-feature` runs.

The skill SHALL accept the following arguments:
- Change-id (required; or detected from current branch name `openspec/<change-id>`)
- Max iterations (optional; default: 5)
- Criticality threshold (optional; default: "medium"; values: "critical", "high", "medium", "low")

#### Scenario: Basic iterative refinement
- **WHEN** the user invokes `/iterate-on-implementation <change-id>`
- **THEN** the skill SHALL review the proposal, design, tasks, and current implementation code
- **AND** produce a structured improvement analysis for each iteration
- **AND** implement all findings at or above the criticality threshold
- **AND** commit the iteration's changes as a separate commit
- **AND** update documentation (CLAUDE.md, AGENTS.md, or docs/) with new lessons learned
- **AND** repeat until max iterations reached or only findings below threshold remain

#### Scenario: Early termination when only low-criticality findings remain
- **WHEN** an iteration's analysis produces only findings below the criticality threshold
- **THEN** the skill SHALL stop iterating and present a summary of all completed iterations
- **AND** report the remaining low-criticality findings for optional manual review

#### Scenario: Max iterations reached
- **WHEN** the configured max iterations have been completed
- **THEN** the skill SHALL stop iterating and present a summary
- **AND** report any remaining findings that were not addressed

#### Scenario: Out-of-scope findings
- **WHEN** an iteration identifies an issue that requires design changes beyond the current proposal scope
- **THEN** the skill SHALL flag the finding as "out of scope"
- **AND** recommend creating a new OpenSpec proposal for it
- **AND** NOT attempt to implement the out-of-scope change

#### Scenario: Parallel quality check execution
- **WHEN** the skill runs quality checks (pytest, mypy, ruff, openspec validate)
- **THEN** the skill SHALL execute all quality checks concurrently using Task(Bash) with run_in_background=true
- **AND** collect all results before reporting
- **AND** report all failures together rather than fail-fast on first error

#### Scenario: Quality check partial failure
- **WHEN** one or more quality checks fail while others succeed
- **THEN** the skill SHALL report all check results (both passing and failing)
- **AND** indicate which specific checks failed
- **AND** continue with iteration if fixes are possible

### Requirement: Structured Improvement Analysis
Each iteration SHALL produce a structured analysis where every finding contains:
- **Type**: One of bug, edge-case, workflow, performance, UX
- **Criticality**: One of critical, high, medium, low
- **Description**: What the issue is and why it matters
- **Proposed fix**: How to address the finding

#### Scenario: Analysis covers all improvement categories
- **WHEN** the skill reviews the current implementation
- **THEN** it SHALL evaluate for bugs, unhandled edge cases, workflow improvements, performance issues, and UX issues (where applicable)
- **AND** classify each finding by type and criticality

#### Scenario: Analysis is reproducible and auditable
- **WHEN** an iteration completes
- **THEN** the findings and actions taken SHALL be recorded in the commit message for that iteration

### Requirement: Iteration Commit Convention
Each iteration SHALL produce exactly one commit on the current feature branch with a message following this format:
```
refine(<scope>): iteration <N> - <summary>

Iterate-on-implementation: <change-id>, iteration <N>/<max>

Findings addressed:
- [<criticality>] <type>: <description>

Co-Authored-By: Claude <noreply@anthropic.com>
```

#### Scenario: Commit per iteration
- **WHEN** an iteration implements improvements
- **THEN** all changes for that iteration SHALL be staged and committed as a single commit
- **AND** the commit message SHALL list the findings addressed with their criticality and type

### Requirement: Documentation Update Per Iteration
Each iteration SHALL review whether genuinely new patterns, lessons, or gotchas were discovered and, if so, update the relevant documentation files.

Documentation updates SHALL follow the existing convention:
- Update CLAUDE.md or AGENTS.md directly if they are under 300 lines each
- If either file exceeds 300 lines, refactor into focused documents in docs/ and reference them

#### Scenario: New lesson discovered during iteration
- **WHEN** an iteration reveals a pattern or gotcha not already documented
- **THEN** the skill SHALL add the lesson to CLAUDE.md, AGENTS.md, or the appropriate docs/ file
- **AND** include the documentation change in the iteration's commit

#### Scenario: No new lessons in an iteration
- **WHEN** an iteration's findings are variations of already-documented patterns
- **THEN** the skill SHALL NOT add redundant documentation

### Requirement: OpenSpec Document Update Per Iteration
Each iteration SHALL review whether the current OpenSpec documents (proposal.md, design.md, spec deltas) accurately reflect the refined implementation. When findings reveal spec drift, incorrect assumptions, or missing requirements, the relevant OpenSpec documents SHALL be updated.

#### Scenario: OpenSpec document update on spec drift
- **WHEN** an iteration reveals that the proposal, design, or spec deltas contain assumptions or requirements that don't match the refined implementation
- **THEN** the skill SHALL update the relevant OpenSpec documents to reflect the actual state
- **AND** include those changes in the iteration's commit

#### Scenario: OpenSpec documents still accurate
- **WHEN** an iteration's changes are consistent with the existing OpenSpec documents
- **THEN** the skill SHALL NOT make unnecessary changes to OpenSpec documents

### Requirement: Skill Workflow Position

The `iterate-on-implementation` skill SHALL fit into the feature development workflow as an optional step between `/implement-feature` and `/cleanup-feature`. The `validate-feature` skill SHALL fit as an optional step between `/iterate-on-implementation` and `/cleanup-feature`:

```
/plan-feature → /implement-feature → /iterate-on-implementation (optional) → /validate-feature (optional) → /cleanup-feature
```

#### Scenario: Workflow integration
- **WHEN** the user completes `/implement-feature` and has a PR ready for review
- **THEN** they MAY invoke `/iterate-on-implementation` to refine the implementation before requesting review
- **AND** they MAY invoke `/validate-feature` to verify the deployed feature works correctly
- **AND** the skills SHALL operate on the existing feature branch without creating new branches

#### Scenario: Validate after iterate
- **WHEN** the user completes `/iterate-on-implementation`
- **THEN** they MAY invoke `/validate-feature` to verify the refined implementation against live deployment
- **AND** if validation fails, they MAY return to `/iterate-on-implementation` to address findings

#### Scenario: Validate without iterate
- **WHEN** the user completes `/implement-feature` without running `/iterate-on-implementation`
- **THEN** they MAY invoke `/validate-feature` directly
- **AND** the validation skill SHALL work regardless of whether iterate was run

### Requirement: Parallel Task Implementation Pattern
The `implement-feature` and `iterate-on-implementation` skills SHALL support parallel Task() subagents for implementing independent tasks or fixes concurrently.

#### Scenario: Spawn parallel implementation agents
- **WHEN** the skill identifies independent tasks (no shared files) that can be parallelized
- **THEN** it MAY spawn Task(general-purpose) agents with run_in_background=true
- **AND** scope each agent's prompt to specific files/modules
- **AND** NOT create git worktrees for agent isolation

#### Scenario: Agent file scope enforcement
- **WHEN** multiple agents are spawned for parallel implementation
- **THEN** each agent's prompt SHALL explicitly list which files/modules are in scope
- **AND** tasks with overlapping file scope SHALL be executed sequentially, not in parallel

#### Scenario: Result collection and integration
- **WHEN** all parallel agents complete their tasks
- **THEN** the orchestrator SHALL collect results using TaskOutput
- **AND** verify each agent's work before committing
- **AND** create a single commit integrating all agent work (or separate commits if appropriate)

#### Scenario: Agent failure recovery
- **WHEN** a background agent fails during execution
- **THEN** the orchestrator SHALL report the failure with context
- **AND** MAY attempt recovery using the Task resume parameter
- **AND** SHALL NOT commit partial work from failed agents without user confirmation

### Requirement: Parallel Context Exploration Pattern
Skills that gather context (plan-feature, iterate-on-plan) SHALL support parallel Task(Explore) agents for faster context collection when multiple independent sources need analysis.

#### Scenario: Parallel exploration execution
- **WHEN** a skill needs to gather context from multiple sources (specs, code, in-progress changes)
- **THEN** it MAY spawn multiple Task(Explore) agents concurrently
- **AND** synthesize the results after all agents complete

#### Scenario: Exploration is read-only
- **WHEN** Task(Explore) agents are used for context gathering
- **THEN** they SHALL NOT modify any files
- **AND** they SHALL return analysis results to the orchestrator for synthesis

### Requirement: Worktree Isolation Pattern

The `implement-feature`, `iterate-on-implementation`, `cleanup-feature`, and `fix-scrub` skills SHALL support per-feature git worktree isolation to enable concurrent CLI sessions working on different features.

Worktrees SHALL be created at `.git-worktrees/<change-id>/` inside the project root (gitignored), instead of `../<repo-name>.worktrees/<change-id>/`.

Skills that create, remove, or detect worktrees SHALL use `scripts/worktree.py` instead of inline bash commands. The script SHALL use only Python standard library modules and SHALL be invokable via `python3 scripts/worktree.py <subcommand>`, matching the pre-approved `Bash(python3:*)` permission pattern.

#### Scenario: Worktree creation on implement-feature
- **WHEN** the user invokes `/implement-feature <change-id>`
- **THEN** the skill SHALL invoke `python3 scripts/worktree.py setup <change-id>`
- **AND** the worktree SHALL be created at `<project-root>/.git-worktrees/<change-id>/`
- **AND** create the feature branch `openspec/<change-id>` if it doesn't exist
- **AND** change the working directory to the worktree
- **AND** continue implementation in the worktree

#### Scenario: Skip worktree creation when already in worktree
- **WHEN** the user invokes `/implement-feature <change-id>`
- **AND** the current working directory is already the worktree for that change-id
- **THEN** the skill SHALL skip worktree creation
- **AND** continue with implementation

#### Scenario: Worktree detection in iterate-on-implementation
- **WHEN** the user invokes `/iterate-on-implementation <change-id>`
- **AND** the current working directory is a git worktree
- **THEN** the skill SHALL invoke `python3 scripts/worktree.py detect`
- **AND** resolve OpenSpec files from the main repository
- **AND** operate normally on implementation files in the worktree

#### Scenario: Worktree cleanup on cleanup-feature
- **WHEN** the user invokes `/cleanup-feature <change-id>`
- **AND** a worktree exists for that change-id
- **THEN** the skill SHALL invoke `python3 scripts/worktree.py teardown <change-id>`
- **AND** the teardown SHALL check both `.git-worktrees/` and legacy `../<repo>.worktrees/` locations
- **AND** NOT remove the worktree if cleanup is aborted

### Requirement: OpenSpec File Access in Worktrees

Skills running in worktrees SHALL access OpenSpec files from the main repository, not from the worktree.

#### Scenario: OpenSpec path resolution in worktree
- **WHEN** a skill needs to read OpenSpec files (proposal.md, tasks.md, design.md, specs/)
- **AND** the skill is running in a worktree
- **THEN** it SHALL resolve the path relative to the main repository using git-common-dir
- **AND** NOT expect OpenSpec files to exist in the worktree

### Requirement: Feature Validation Skill

The system SHALL provide a `validate-feature` skill that deploys the feature locally, runs behavioral tests against the live system, **runs security scans against the live deployment**, checks CI/CD status, and verifies OpenSpec spec compliance. The skill operates between `/iterate-on-implementation` and `/cleanup-feature` in the workflow.

The skill SHALL accept the following arguments:
- Change-id (required; or detected from current branch name `openspec/<change-id>`)
- `--skip-e2e` (optional; skip Playwright E2E phase)
- `--skip-playwright` (optional; alias for `--skip-e2e`)
- `--skip-ci` (optional; skip CI/CD status check)
- `--skip-security` (optional; skip the Security Scan phase)
- `--phase <name>[,<name>]` (optional; run only specified phases, e.g., `--phase smoke,security`)

Valid phase names SHALL include: `deploy`, `smoke`, `security`, `e2e`, `architecture`, `spec`, `logs`, `ci`

#### Scenario: Full validation run includes security scanning
- **WHEN** the user invokes `/validate-feature <change-id>`
- **THEN** the skill SHALL execute validation in seven sequential phases: Deploy, Smoke, Security, E2E, Architecture, Spec Compliance, Log Analysis
- **AND** the Security phase SHALL run after Smoke confirms the API is healthy
- **AND** the Security phase SHALL run before E2E
- **AND** produce a structured validation report with pass/fail/skip/degraded per phase
- **AND** include security scan results in the validation report

#### Scenario: Security phase invokes security-review orchestrator
- **WHEN** the Security phase begins and services are confirmed healthy by Smoke
- **THEN** the skill SHALL invoke `security-review/scripts/main.py` with:
  - `--repo` pointing to the repository root
  - `--zap-target` pointing to the live API URL (e.g., `http://localhost:${AGENT_COORDINATOR_REST_PORT}`)
  - `--change` set to the current change-id
  - `--out-dir` set to `docs/security-review`
  - `--allow-degraded-pass` enabled
- **AND** capture the exit code and report output
- **AND** report the gate decision (PASS/FAIL/INCONCLUSIVE) in the phase result

#### Scenario: Security phase is non-critical
- **WHEN** the Security phase fails (exit code 10 = FAIL or exit code 11 = INCONCLUSIVE)
- **THEN** the skill SHALL continue with remaining phases (E2E, Architecture, Spec Compliance, Log Analysis)
- **AND** include the security findings in the final validation report
- **AND** NOT stop validation

#### Scenario: Security phase skipped via flag
- **WHEN** the user invokes `/validate-feature <change-id> --skip-security`
- **THEN** the skill SHALL skip the Security phase entirely
- **AND** report the phase as "skipped" in the validation report
- **AND** NOT treat the skip as a failure

#### Scenario: Security phase degrades gracefully when prerequisites missing
- **WHEN** scanner prerequisites are unavailable (no Java for dependency-check, no container runtime for ZAP)
- **THEN** the Security phase SHALL report degraded coverage (INCONCLUSIVE with `--allow-degraded-pass`)
- **AND** list which scanners were unavailable and why
- **AND** NOT block validation

#### Scenario: Security phase with selective phases
- **WHEN** the user invokes `/validate-feature <change-id> --phase security`
- **THEN** the skill SHALL run only the Security phase (assuming services are already running)
- **AND** NOT run Deploy, Smoke, E2E, or other phases

### Requirement: Validation Report Persistence and PR Integration

The validation skill SHALL persist results and integrate with the PR workflow.

#### Scenario: Report persisted to change directory
- **WHEN** validation completes
- **THEN** the skill SHALL write the validation report to `openspec/changes/<change-id>/validation-report.md`
- **AND** overwrite any previous report (only the latest run matters)
- **AND** include a timestamp and the git commit SHA at the top of the report

#### Scenario: Report posted as PR comment
- **WHEN** validation completes and a PR exists for the `openspec/<change-id>` branch
- **THEN** the skill SHALL post the validation report as a comment on the PR via `gh pr comment`
- **AND** prefix the comment with a header identifying it as an automated validation report

#### Scenario: No PR exists
- **WHEN** validation completes and no PR exists for the feature branch
- **THEN** the skill SHALL skip the PR comment step with an informational message
- **AND** still persist the report to the file

### Requirement: Validation Report Format

The validation skill SHALL produce a structured validation report at the end of each run that summarizes all phase results.

#### Scenario: All phases pass
- **WHEN** all validation phases pass
- **THEN** the report SHALL show a summary like:
  ```
  Validation Report: <change-id>
  ✓ Deploy: Services started (3 containers, DEBUG logging enabled)
  ✓ Smoke: All health checks passed (API, MCP, database)
  ✓ E2E: 5/5 Playwright tests passed
  ✓ Spec Compliance: 8/8 scenarios verified
  ✓ Log Analysis: No warnings or errors found
  ✓ CI/CD: All checks passing

  Result: PASS — Ready for /cleanup-feature
  ```

#### Scenario: Mixed results
- **WHEN** some phases fail while others pass
- **THEN** the report SHALL show each phase result with failure details:
  ```
  Validation Report: <change-id>
  ✓ Deploy: Services started
  ✓ Smoke: All health checks passed
  ✗ E2E: 3/5 tests passed, 2 failures
    - test_login_flow: TimeoutError on /api/auth
    - test_dashboard_load: Element not found: #stats-panel
  ✗ Spec Compliance: 6/8 scenarios verified, 2 mismatches
    - Agent Discovery > No matching agents: Expected empty array, got 500 error
    - Heartbeat > Stale detection: Agent not marked disconnected after threshold
  ⚠ Log Analysis: 3 warnings found
    - [WARNING] Deprecated function call: old_api_handler (line 142)
  ✓ CI/CD: All checks passing

  Result: FAIL — Address findings, then re-run /validate-feature or proceed to /iterate-on-implementation
  ```

### Requirement: Validation Prerequisite Checks

The validation skill SHALL verify prerequisites before starting the validation phases.

#### Scenario: Docker not available
- **WHEN** the user invokes `/validate-feature` and Docker/docker-compose is not installed or not running
- **THEN** the skill SHALL fail immediately with a message explaining how to install/start Docker

#### Scenario: No docker-compose.yml found
- **WHEN** the user invokes `/validate-feature` and no docker-compose.yml exists in the project
- **THEN** the skill SHALL skip the Deploy phase and attempt Smoke tests against already-running services
- **AND** inform the user that deployment validation was skipped

#### Scenario: Feature branch verification
- **WHEN** the user invokes `/validate-feature`
- **THEN** the skill SHALL verify the current branch is `openspec/<change-id>`
- **AND** verify implementation commits exist on the branch
- **AND** fail with guidance if no implementation is found

### Requirement: Proposal Prioritization Skill
The system SHALL provide a `prioritize-proposals` skill that evaluates all active OpenSpec change proposals and produces a prioritized “what to do next” order for the agentic development pipeline.

The skill SHALL accept the following arguments:
- `--change-id <id>[,<id>]` (optional; limit analysis to specific change IDs)
- `--since <git-ref>` (optional; default: `HEAD~50`; analyze commits since ref for relevance)
- `--format <md|json>` (optional; default: `md`)

#### Scenario: Prioritized report generation
- **WHEN** the user invokes `/prioritize-proposals`
- **THEN** the skill SHALL analyze all active proposals under `openspec/changes/`
- **AND** produce an ordered list of proposals with a rationale for the ranking
- **AND** identify candidate next steps for the top-ranked proposal

#### Scenario: Scoped change-id analysis
- **WHEN** the user invokes `/prioritize-proposals --change-id add-foo,update-bar`
- **THEN** the skill SHALL limit analysis to the specified change IDs
- **AND** still provide relevance, refinement, and conflict assessments for each

### Requirement: Proposal Relevance and Refinement Analysis
The `prioritize-proposals` skill SHALL evaluate each proposal against recent commits and code changes to determine relevance, required refinements, and potential conflicts.

#### Scenario: Proposal already addressed by recent commits
- **WHEN** recent commits touch the same files and requirements as a proposal
- **THEN** the skill SHALL mark the proposal as likely addressed or needing verification
- **AND** recommend whether to archive, update, or re-scope the proposal

#### Scenario: Proposal needs refinement due to code drift
- **WHEN** a proposal’s target files or assumptions have changed since it was authored
- **THEN** the skill SHALL flag it as requiring refinement
- **AND** suggest which proposal documents to update (proposal.md, tasks.md, or spec deltas)

### Requirement: Conflict-Aware Prioritization Output
The `prioritize-proposals` skill SHALL rank proposals by factoring in estimated file conflicts and dependency ordering to minimize collisions for parallel agent work.

#### Scenario: Conflict-aware ordering
- **WHEN** two proposals modify overlapping files or specs
- **THEN** the skill SHALL order them to minimize merge conflicts
- **AND** explain the detected overlap in the report

#### Scenario: Conflict-free parallel suggestions
- **WHEN** proposals are independent and touch distinct files
- **THEN** the skill SHALL identify them as parallelizable workstreams
- **AND** include that suggestion in the output report

### Requirement: Prioritization Report Persistence

The `prioritize-proposals` skill SHALL persist each report run as an accumulating event-artifact under `openspec/priorities/<YYYY-MM-DD>-HHMMSS-<short-git-sha>/`, with `report.md` always written and `report.json` written only when `--format json` is passed. Each run SHALL additionally rewrite `openspec/priorities/latest.md` (and `openspec/priorities/latest.json` when JSON was produced) so that consumers seeking the most recent report do not need to enumerate dated directories.

The skill SHALL NOT write to `openspec/changes/prioritized-proposals.{md,json}` after this change lands. That path is reserved exclusively for in-flight change proposals.

#### Scenario: Per-run dated artifact written

- **WHEN** the user invokes `/prioritize-proposals`
- **THEN** the skill SHALL construct a run directory at `openspec/priorities/<YYYY-MM-DD>-HHMMSS-<short-git-sha>/` using the current UTC date/time and the short SHA of HEAD
- **AND** SHALL write `report.md` into that directory
- **AND** SHALL write `report.json` into that directory if `--format json` was passed
- **AND** SHALL include a timestamp and analyzed git range in the report header

#### Scenario: Latest pointer rewritten on each run

- **WHEN** the skill finishes writing the dated artifact directory
- **THEN** it SHALL overwrite `openspec/priorities/latest.md` with the same content as the freshly-written `report.md`
- **AND** SHALL overwrite `openspec/priorities/latest.json` with the freshly-written `report.json` if JSON was produced
- **AND** SHALL NOT create symlinks; both `latest.md` and `latest.json` SHALL be regular files

#### Scenario: Legacy write path is rejected

- **WHEN** the skill is invoked after this change lands
- **THEN** the skill SHALL NOT write to `openspec/changes/prioritized-proposals.md` or `openspec/changes/prioritized-proposals.json`
- **AND** any attempt to do so SHALL fail loudly during skill execution

### Requirement: Bug Scrub Diagnostic Skill

The system SHALL provide a `bug-scrub` skill that performs a comprehensive project health check by collecting signals from multiple sources, aggregating findings into a unified schema, and producing a prioritized report of actionable issues. The skill is a read-only diagnostic (no approval gate) positioned as a supporting skill alongside `/explore-feature` and `/refresh-architecture`.

The skill SHALL accept the following arguments:
- `--source <list>` (optional; comma-separated signal sources to include; default: all available)
- `--severity <level>` (optional; minimum severity to report; default: "low"; values: "critical", "high", "medium", "low", "info")
- `--project-dir <path>` (optional; directory containing pyproject.toml for CI tool execution; default: auto-detect from repository root)
- `--out-dir <path>` (optional; default: `docs/bug-scrub`)
- `--format <md|json>` (optional; default: both)

Valid signal source names: `pytest`, `ruff`, `mypy`, `openspec`, `architecture`, `security`, `deferred`, `markers`

#### Scenario: Full bug scrub run with all sources

- **WHEN** the user invokes `/bug-scrub`
- **THEN** the skill SHALL collect signals from all available sources in parallel
- **AND** normalize findings into a unified schema with severity, source, affected files, and category
- **AND** produce a prioritized markdown report at `docs/bug-scrub/bug-scrub-report.md`
- **AND** produce a machine-readable JSON report at `docs/bug-scrub/bug-scrub-report.json`

#### Scenario: Selective source execution

- **WHEN** the user invokes `/bug-scrub --source ruff,mypy,markers`
- **THEN** the skill SHALL collect signals only from the specified sources
- **AND** skip unavailable sources with a warning rather than failing

#### Scenario: Severity filtering

- **WHEN** the user invokes `/bug-scrub --severity high`
- **THEN** the report SHALL include only findings at or above the specified severity
- **AND** report the count of filtered-out findings at lower severities

### Requirement: Signal Collection from CI Tools

The bug-scrub skill SHALL collect findings from the project's CI tool chain by executing each tool and parsing its output.

#### Scenario: pytest signal collection

- **WHEN** the `pytest` source is enabled
- **THEN** the skill SHALL run pytest (excluding e2e and integration markers) and capture failures
- **AND** classify each test failure as severity "high" with source "pytest"
- **AND** record the test name, file path, and failure message

#### Scenario: ruff signal collection

- **WHEN** the `ruff` source is enabled
- **THEN** the skill SHALL run `ruff check` and parse the output
- **AND** classify findings by ruff rule severity (error → "high", warning → "medium")
- **AND** record the rule code, file path, and line number

#### Scenario: mypy signal collection

- **WHEN** the `mypy` source is enabled
- **THEN** the skill SHALL run `mypy` and parse the output
- **AND** classify type errors as severity "medium" with source "mypy"
- **AND** record the error code, file path, line number, and message

#### Scenario: openspec validation signal collection

- **WHEN** the `openspec` source is enabled
- **THEN** the skill SHALL run `openspec validate --strict --all` and parse the output
- **AND** classify validation errors as severity "medium" with source "openspec"

#### Scenario: Tool not available

- **WHEN** a CI tool (pytest, ruff, mypy) is not installed or not available in PATH
- **THEN** the skill SHALL skip that source with a warning message
- **AND** NOT treat the skip as a failure

### Requirement: Signal Collection from Existing Reports

The bug-scrub skill SHALL harvest findings from existing report artifacts produced by other skills.

#### Scenario: Architecture diagnostics harvesting

- **WHEN** the `architecture` source is enabled and `docs/architecture-analysis/architecture.diagnostics.json` exists
- **THEN** the skill SHALL parse the diagnostics file
- **AND** classify errors as severity "high", warnings as "medium", and info as "low"
- **AND** record the diagnostic type, affected node/path, and description

#### Scenario: Security review report harvesting

- **WHEN** the `security` source is enabled and `docs/security-review/security-review-report.json` exists
- **THEN** the skill SHALL parse the security report
- **AND** preserve the original severity classification from the security scanner
- **AND** record the scanner name, finding ID, title, and affected component

#### Scenario: Stale report detection

- **WHEN** a report artifact is older than 7 days
- **THEN** the skill SHALL include a staleness warning in the bug-scrub report
- **AND** recommend re-running the source skill to refresh the data

### Requirement: Deferred Issue Harvesting from OpenSpec Changes

The bug-scrub skill SHALL scan OpenSpec change artifacts for deferred and out-of-scope findings, including unchecked tasks in `tasks.md` files from both active and archived changes.

#### Scenario: Harvest from active change impl-findings

- **WHEN** the `deferred` source is enabled
- **THEN** the skill SHALL scan `openspec/changes/*/impl-findings.md` for findings marked "out of scope" or "deferred"
- **AND** classify each as severity "medium" with source "deferred:impl-findings"
- **AND** record the original change-id, finding description, and deferral reason

#### Scenario: Harvest from active change deferred-tasks

- **WHEN** the `deferred` source is enabled and `openspec/changes/*/deferred-tasks.md` files exist
- **THEN** the skill SHALL parse deferred task tables
- **AND** classify each as severity "medium" with source "deferred:tasks"
- **AND** record the original change-id, task description, and migration target

#### Scenario: Harvest unchecked tasks from active change tasks.md

- **WHEN** the `deferred` source is enabled
- **THEN** the skill SHALL scan `openspec/changes/*/tasks.md` for unchecked items (`- [ ]`)
- **AND** classify each as severity "medium" with source "deferred:open-tasks"
- **AND** record the change-id, task number, task description, file scope, and dependencies

#### Scenario: Malformed deferred artifact

- **WHEN** the `deferred` source is enabled and an `impl-findings.md`, `deferred-tasks.md`, or `tasks.md` file contains unparseable content (missing table headers, malformed markdown)
- **THEN** the skill SHALL skip that artifact with a warning message identifying the file path and parse error
- **AND** continue processing remaining artifacts

#### Scenario: Harvest from archived changes

- **WHEN** the `deferred` source is enabled
- **THEN** the skill SHALL scan archived changes at `openspec/changes/archive/*/` for:
  - `impl-findings.md` with "out of scope" or "deferred" findings
  - `deferred-tasks.md` with migrated tasks
  - `tasks.md` with unchecked items (`- [ ]`)
- **AND** classify archived deferred findings as severity "low" (lower priority than active)
- **AND** record the archive date prefix and original change-id for traceability

### Requirement: Code Marker Scanning

The bug-scrub skill SHALL scan source code for TODO, FIXME, HACK, and XXX markers.

#### Scenario: Marker scanning

- **WHEN** the `markers` source is enabled
- **THEN** the skill SHALL scan Python files (`**/*.py`) for TODO, FIXME, HACK, and XXX markers
- **AND** classify FIXME and HACK as severity "medium", TODO and XXX as severity "low"
- **AND** record the file path, line number, marker type, and surrounding context

#### Scenario: Marker age estimation

- **WHEN** a marker is found in source code
- **THEN** the skill SHALL use `git log` to estimate the marker's age (date of last modification to that line)
- **AND** include the age in the finding metadata

### Requirement: Parallel Signal Collection

The bug-scrub skill SHALL execute independent signal collectors concurrently using Task() with run_in_background=true.

#### Scenario: Parallel collection execution

- **WHEN** the skill begins signal collection
- **THEN** it SHALL launch independent collectors (pytest, ruff, mypy, markers, report parsers) as parallel Task(Bash) agents
- **AND** collect all results before proceeding to aggregation
- **AND** NOT fail-fast on first collector error

### Requirement: Unified Finding Schema

All findings from all sources SHALL be normalized into a unified schema before aggregation and reporting.

Each finding SHALL contain:
- `id`: Unique identifier (source-specific)
- `source`: Signal source name (e.g., "pytest", "ruff", "deferred:impl-findings")
- `severity`: One of "critical", "high", "medium", "low", "info"
- `category`: One of "test-failure", "lint", "type-error", "spec-violation", "architecture", "security", "deferred-issue", "code-marker"
- `file_path`: Affected file (if applicable)
- `line`: Line number (if applicable)
- `title`: Short description
- `detail`: Full description with context
- `age_days`: Estimated age in days (if available)
- `origin`: Optional provenance metadata (change_id, artifact_path, task_number, line_in_artifact) for findings harvested from OpenSpec artifacts — enables fix-scrub to locate and update the source

#### Scenario: Cross-source deduplication

- **WHEN** multiple sources report the same underlying issue (e.g., a type error that also causes a test failure)
- **THEN** the skill SHALL group related findings that share the same file path and target lines within 10 lines of each other
- **AND** present them as a cluster in the report rather than as independent items

### Requirement: Bug Scrub Report Format

The bug-scrub skill SHALL produce a structured report that prioritizes findings by severity and actionability.

#### Scenario: Report structure

- **WHEN** the skill completes aggregation
- **THEN** the report SHALL contain:
  - **Header**: Timestamp, signal sources used, severity filter, total finding count
  - **Summary**: Finding counts by severity and by source
  - **Critical/High findings**: Listed first with full detail
  - **Medium findings**: Listed with condensed detail
  - **Low/Info findings**: Count only (expandable in JSON)
  - **Staleness warnings**: For any report artifacts older than 7 days
  - **Recommendations**: Up to 5 suggested actions, selected by these rules in priority order: (1) if staleness warnings exist → "Refresh stale reports with /security-review or /refresh-architecture"; (2) if >5 test failures → "Fix failing tests before other fixes"; (3) if >10 lint findings → "Run /fix-scrub --tier auto for quick lint fixes"; (4) if deferred findings from >2 changes → "Consolidate deferred items into a follow-up proposal"; (5) if >20 findings total → "Consider running /fix-scrub --dry-run to preview remediation plan"

#### Scenario: Empty report

- **WHEN** no findings are discovered at or above the severity threshold
- **THEN** the report SHALL indicate a clean bill of health
- **AND** still include the staleness warnings section if applicable

### Requirement: Fix Scrub Remediation Skill

The system SHALL provide a `fix-scrub` skill that consumes the bug-scrub report and applies fixes with clean separation from the diagnostic phase. The skill classifies findings into three fixability tiers, applies fixes in parallel where safe, and verifies quality after changes.

The skill SHALL accept the following arguments:
- `--report <path>` (optional; default: `docs/bug-scrub/bug-scrub-report.json`)
- `--tier <list>` (optional; comma-separated tiers to apply; default: `auto,agent`; values: `auto`, `agent`, `manual`)
- `--severity <level>` (optional; minimum severity to fix; default: "medium")
- `--dry-run` (optional; plan fixes without applying them)
- `--max-agent-fixes <N>` (optional; limit agent-fix batch size; default: 10)

#### Scenario: Full fix-scrub run

- **WHEN** the user invokes `/fix-scrub`
- **THEN** the skill SHALL read the bug-scrub report from the default or specified path
- **AND** classify each finding into a fixability tier (auto, agent, manual)
- **AND** apply auto-fixes and agent-fixes for findings at or above the severity threshold
- **AND** run quality checks after all fixes
- **AND** commit the changes with a structured commit message
- **AND** report a summary of fixes applied, findings skipped, and manual-only items remaining

#### Scenario: Dry-run mode

- **WHEN** the user invokes `/fix-scrub --dry-run`
- **THEN** the skill SHALL classify all findings and produce a fix plan
- **AND** NOT apply any changes to the codebase
- **AND** report what would be fixed, by which tier, grouped by file scope

#### Scenario: No bug-scrub report found

- **WHEN** the user invokes `/fix-scrub` and no report exists at the expected path
- **THEN** the skill SHALL fail with a message recommending `/bug-scrub` be run first

#### Scenario: Bug-scrub report with missing or unknown fields

- **WHEN** the bug-scrub report JSON is missing expected fields or contains unknown fields
- **THEN** the skill SHALL treat missing fields as empty/default values
- **AND** ignore unknown fields
- **AND** log a warning suggesting the report may have been generated by a different version

### Requirement: Finding Fixability Classification

The fix-scrub skill SHALL classify each finding into one of three fixability tiers before applying fixes.

**Tier definitions:**
- **auto**: Tool-native auto-fix available (e.g., `ruff check --fix`, `ruff format`)
- **agent**: Requires code reasoning but has clear file scope (e.g., adding missing type annotations, resolving TODO markers, applying deferred patches)
- **manual**: Requires design decisions, cross-cutting changes, or human judgment (e.g., architecture issues, security findings, design-level deferred items)

#### Scenario: Auto-fixable classification

- **WHEN** a finding has source "ruff" and the rule supports `--fix`
- **THEN** the skill SHALL classify it as tier "auto"

#### Scenario: Agent-fixable classification

- **WHEN** a finding has source "mypy" (type error), or source "markers" where the marker text contains at least 10 characters after the keyword (sufficient context for an agent prompt), or source "deferred:impl-findings" where the finding includes a non-empty "Proposed Fix" or "Resolution" field
- **THEN** the skill SHALL classify it as tier "agent"

#### Scenario: Marker with insufficient context falls to manual

- **WHEN** a finding has source "markers" and the marker text contains fewer than 10 characters after the keyword (e.g., `# TODO` or `# FIXME: x`)
- **THEN** the skill SHALL classify it as tier "manual"

#### Scenario: Manual-only classification

- **WHEN** a finding has source "architecture" or source "security" or category "deferred-issue" without a clear proposed fix
- **THEN** the skill SHALL classify it as tier "manual"
- **AND** include it in the report as a manual action item

### Requirement: Auto-Fix Execution

The fix-scrub skill SHALL apply tool-native auto-fixes for all auto-tier findings.

#### Scenario: Ruff auto-fix

- **WHEN** auto-tier ruff findings exist
- **THEN** the skill SHALL run `ruff check --fix` on the affected files
- **AND** record which findings were resolved by the auto-fix

#### Scenario: Auto-fix verification

- **WHEN** auto-fixes have been applied
- **THEN** the skill SHALL re-run the originating tool to verify the fixes resolved the findings
- **AND** report any findings that persist after auto-fix

### Requirement: Agent-Fix Execution

The fix-scrub skill SHALL use Task() agents with file scope isolation to apply agent-tier fixes in parallel.

#### Scenario: Parallel agent-fix execution

- **WHEN** agent-tier findings exist targeting different files
- **THEN** the skill SHALL group findings by file path
- **AND** spawn parallel Task(general-purpose) agents, one per file group
- **AND** scope each agent's prompt to its specific files with the finding details and proposed fix
- **AND** collect results before proceeding to quality checks

#### Scenario: Same-file agent-fixes are sequential

- **WHEN** multiple agent-tier findings target the same file
- **THEN** they SHALL be batched into a single agent prompt for that file
- **AND** NOT be split across parallel agents

#### Scenario: Agent-fix batch size limit

- **WHEN** the number of agent-tier findings exceeds `--max-agent-fixes`
- **THEN** the skill SHALL process only the highest-severity findings up to the limit
- **AND** report the remaining findings as deferred to the next run

### Requirement: Post-Fix Quality Verification

The fix-scrub skill SHALL run quality checks after applying fixes to confirm no regressions.

#### Scenario: Quality checks after fixes

- **WHEN** fixes have been applied (auto or agent)
- **THEN** the skill SHALL run pytest, mypy, ruff, and openspec validate in parallel
- **AND** report all results together (no fail-fast)
- **AND** if new failures are introduced, report them clearly as regressions

#### Scenario: Regression detected

- **WHEN** quality checks reveal new failures not present in the original bug-scrub report
- **THEN** the skill SHALL flag them as regressions
- **AND** prompt the user to review before committing

### Requirement: Fix Scrub Commit Convention

The fix-scrub skill SHALL commit all applied fixes as a single commit with a structured message on the fix-scrub branch (not main).

#### Scenario: Commit on fix-scrub branch
- **WHEN** fixes have been applied and quality checks pass (or the user approves despite warnings)
- **THEN** the skill SHALL stage all changed files and commit on the `fix-scrub/<date>` branch
- **AND** use the existing commit message format
- **AND** NOT commit to main directly

### Requirement: OpenSpec Task Completion Tracking

The fix-scrub skill SHALL mark addressed findings as completed in their source OpenSpec `tasks.md` files when the fix resolves an open task.

#### Scenario: Mark active change task as completed

- **WHEN** a fix resolves a finding with source "deferred:open-tasks" from an active change
- **THEN** the skill SHALL update `openspec/changes/<change-id>/tasks.md`
- **AND** change the task's checkbox from `- [ ]` to `- [x]`
- **AND** append `(completed by fix-scrub YYYY-MM-DD)` to the task line
- **AND** include the tasks.md update in the fix-scrub commit

#### Scenario: Mark archived change task as completed

- **WHEN** a fix resolves a finding with source "deferred:open-tasks" from an archived change
- **THEN** the skill SHALL update `openspec/changes/archive/<change-id>/tasks.md`
- **AND** change the task's checkbox from `- [ ]` to `- [x]`
- **AND** append `(completed by fix-scrub YYYY-MM-DD)` to the task line
- **AND** include the tasks.md update in the fix-scrub commit

#### Scenario: Mark deferred-tasks entry as resolved

- **WHEN** a fix resolves a finding with source "deferred:tasks"
- **THEN** the skill SHALL update the corresponding `deferred-tasks.md` file
- **AND** add a "Resolved" column value or append `(resolved by fix-scrub YYYY-MM-DD)` to the migration target
- **AND** include the update in the fix-scrub commit

#### Scenario: Partial task completion

- **WHEN** a fix addresses a task whose description contains a numbered sub-list or semicolon-separated items, and not all sub-items are resolved
- **THEN** the skill SHALL NOT mark the task as completed
- **AND** add a note in the fix-scrub report identifying the partial progress and which sub-items remain

### Requirement: Fix Scrub Report Output

The fix-scrub skill SHALL produce a summary report of actions taken.

#### Scenario: Fix summary report

- **WHEN** the fix-scrub run completes
- **THEN** the skill SHALL print a structured summary:
  - Findings processed by tier (auto/agent/manual)
  - Fixes applied successfully
  - Fixes that failed or regressed
  - OpenSpec tasks marked as completed (with change-id and task number)
  - Manual-only items requiring human attention
  - Quality check results
- **AND** write the summary to `docs/bug-scrub/fix-scrub-report.md`

### Requirement: Fix Scrub Branch Isolation

The fix-scrub skill SHALL create an isolated branch before applying any code changes, ensuring all fixes go through PR review before reaching main.

#### Scenario: Branch creation on fix-scrub invocation
- **WHEN** the user invokes `/fix-scrub`
- **THEN** the skill SHALL create a branch named `fix-scrub/<YYYY-MM-DD>` from the current main HEAD
- **AND** switch to the new branch before applying any fixes
- **AND** NOT apply changes directly to main

#### Scenario: Branch name collision with existing branch
- **WHEN** the user invokes `/fix-scrub` and a branch `fix-scrub/<YYYY-MM-DD>` already exists
- **THEN** the skill SHALL append a numeric suffix (e.g., `fix-scrub/2026-02-22-2`)
- **AND** create the branch with the suffixed name

#### Scenario: PR creation after fixes applied
- **WHEN** fix-scrub has applied fixes and quality checks pass (or user approves despite warnings)
- **THEN** the skill SHALL push the branch to origin
- **AND** create a PR with the fix-scrub-report summary as the body
- **AND** present the PR URL to the user

#### Scenario: No fixes applied
- **WHEN** fix-scrub classifies all findings as manual-only or dry-run mode is active
- **THEN** the skill SHALL NOT create a branch or PR
- **AND** report the classification results without git operations

### Requirement: Fix Scrub Optional Worktree Isolation

The fix-scrub skill SHALL support optional git worktree isolation using the same pattern as implement-feature, enabled via `--worktree` flag or auto-detected when an active implementation worktree exists.

#### Scenario: Explicit worktree creation with --worktree flag
- **WHEN** the user invokes `/fix-scrub --worktree`
- **THEN** the skill SHALL invoke `python3 scripts/worktree.py setup <date> --branch <name> --prefix fix-scrub`
- **AND** the worktree SHALL be created at `<project-root>/.git-worktrees/fix-scrub/<date>/`
- **AND** change the working directory to the worktree

#### Scenario: Auto-detect active implementation worktree
- **WHEN** the user invokes `/fix-scrub` without `--worktree`
- **AND** the current working directory is inside a git worktree (detected via `python3 scripts/worktree.py detect`)
- **THEN** the skill SHALL create a separate worktree for the fix-scrub branch
- **AND** NOT apply fixes in the active implementation worktree

#### Scenario: Worktree not needed
- **WHEN** the user invokes `/fix-scrub` without `--worktree`
- **AND** the current working directory is the main repository (not a worktree)
- **THEN** the skill SHALL create only a branch (no worktree)
- **AND** apply fixes on the branch in the main working tree

#### Scenario: Skip worktree creation when already in fix-scrub worktree
- **WHEN** the user invokes `/fix-scrub`
- **AND** the current working directory is already a fix-scrub worktree
- **THEN** the skill SHALL skip worktree creation
- **AND** continue applying fixes in the existing worktree

### Requirement: Skill Script Path Resolution Convention

All runtime commands and cross-skill references SHALL resolve from the actual loaded skill directory. Sibling dependencies SHALL use `<skill-base-dir>/../<skill-name>/...` or an equivalent helper derived from `__file__`; canonical repo-root `skills/...` paths MUST NOT be used as runtime resolution. A bare `scripts/...` path MUST be explicitly documented as consumer-project-relative or rewritten as skill-relative.

#### Scenario: Claude and agents mirrors resolve the same sibling
- **WHEN** the same skill is installed under `.claude/skills/<name>` and `.agents/skills/<name>`
- **THEN** both copies SHALL resolve a sibling skill or shared library within their own installed skills directory
- **AND** neither copy SHALL traverse to `.claude/agent-coordinator`, `.agents/agent-coordinator`, or `<consumer>/skills`

#### Scenario: Runtime command uses a canonical source path
- **WHEN** a shipped `SKILL.md`, hook, or script constructs a runtime command beginning with repo-root `skills/`
- **THEN** static portability validation SHALL fail unless the reference is explicitly marked as source-contribution-only
- **AND** the diagnostic SHALL recommend the installed-skill-relative form

### Requirement: Canonical Skill Distribution

Coordinator-integrated skill content SHALL be authored in the canonical `skills/` tree.

Runtime skill trees SHALL be treated as synced mirrors refreshed by the existing `skills/install.sh` workflow in `rsync` mode. The mirrors `install.sh` writes SHALL be exactly `.claude/skills/` and `.agents/skills/`.

Harnesses outside Claude Code SHALL consume one of those two existing mirrors rather than receiving a per-vendor runtime directory:

- `antigravity` and `pi` read `.agents/skills/`.
- `grok` reads Claude Code assets with no configuration, per https://docs.x.ai/build/features/skills-plugins-marketplaces — "Grok is fully compatible with Claude Code with zero configuration needed."

Pointing `grok` additionally at the project's `.agents/skills/` requires `[skills] paths` in `~/.grok/config.toml`, a machine-local operator file outside the repository. That configuration SHALL be documented as optional operator setup and SHALL NOT be a repository artifact.

No per-vendor runtime directory (`.gemini/`, `.grok/`, `.agy/`, `.pi/`) SHALL be committed to the repository.

#### Scenario: Canonical edit and sync
- **WHEN** coordinator integration changes are made to a skill
- **THEN** changes SHALL be applied to `skills/<skill-name>/SKILL.md`
- **AND** runtime mirror trees SHALL be updated by running `skills/install.sh --mode rsync`
- **AND** the refreshed mirrors SHALL be `.claude/skills/` and `.agents/skills/`

#### Scenario: Runtime mirror drift is detected
- **WHEN** runtime mirror skills differ from canonical `skills/` after sync
- **THEN** the differences SHALL be treated as parity defects
- **AND** the change SHALL NOT be considered ready until drift is resolved

#### Scenario: Existing sync workflow is preserved
- **WHEN** implementing this change
- **THEN** it SHALL reuse existing `skills/install.sh` behavior
- **AND** SHALL NOT introduce a second competing distribution mechanism

#### Scenario: No per-vendor runtime directory is committed
- **WHEN** the repository root is inspected after this change
- **THEN** no `.gemini/` directory SHALL exist
- **AND** no `.grok/`, `.agy/`, or `.pi/` directory SHALL have been added in its place

### Requirement: Coordination Detection

Each integrated skill SHALL detect coordinator access using a transport-aware model that works for both CLI and Web/Cloud agents.

Detection SHALL set:
- `COORDINATOR_AVAILABLE` (`true` or `false`)
- `COORDINATION_TRANSPORT` (`mcp`, `http`, or `none`)
- capability flags: `CAN_LOCK`, `CAN_QUEUE_WORK`, `CAN_HANDOFF`, `CAN_MEMORY`, `CAN_GUARDRAILS`

Detection rules:
- Local CLI agents (Claude Code, Codex, antigravity, grok, pi) inspect available MCP tools by function name
- Web/Cloud agents detect coordinator via HTTP API reachability/capability checks
- Coordination hooks execute only when their capability flag is true

#### Scenario: CLI runtime with MCP tools
- **WHEN** an integrated skill starts in a CLI runtime
- **AND** coordination MCP tools are present
- **THEN** the skill SHALL set `COORDINATION_TRANSPORT=mcp`
- **AND** set `COORDINATOR_AVAILABLE=true`
- **AND** set capability flags based on discovered tool availability

#### Scenario: Web/Cloud runtime with HTTP coordinator
- **WHEN** an integrated skill starts in a Web/Cloud runtime
- **AND** coordinator HTTP endpoint is reachable with valid credentials
- **THEN** the skill SHALL set `COORDINATION_TRANSPORT=http`
- **AND** set `COORDINATOR_AVAILABLE=true`
- **AND** set capability flags based on available HTTP endpoints/features

#### Scenario: Partial capability availability
- **WHEN** transport is available but some capabilities are not
- **THEN** the skill SHALL keep `COORDINATOR_AVAILABLE=true`
- **AND** set missing capability flags to false
- **AND** skip only unsupported hooks

#### Scenario: No coordinator access
- **WHEN** neither MCP nor HTTP coordinator access is available
- **THEN** the skill SHALL set `COORDINATOR_AVAILABLE=false`
- **AND** set `COORDINATION_TRANSPORT=none`
- **AND** continue standalone behavior without errors

#### Scenario: Coordinator becomes unreachable mid-execution
- **WHEN** a coordination call fails after detection succeeded
- **THEN** the skill SHALL log informationally
- **AND** continue standalone fallback behavior for that step
- **AND** NOT abort solely due to coordinator unavailability

### Requirement: File Locking in Implement Feature

The `/implement-feature` skill SHALL use coordinator file locks only when lock capability is available.

#### Scenario: Lock acquisition succeeds
- **WHEN** `/implement-feature` is about to modify a file
- **AND** `CAN_LOCK=true`
- **THEN** the skill SHALL request a lock before modification
- **AND** proceed only after lock acquisition succeeds

#### Scenario: Lock acquisition blocked by another agent
- **WHEN** `/implement-feature` requests a lock held by another agent
- **THEN** the skill SHALL report owner/expiry details when available
- **AND** skip blocked files while continuing unblocked work

#### Scenario: Lock release on completion or failure
- **WHEN** `/implement-feature` completes or fails after acquiring locks
- **THEN** it SHALL attempt lock release
- **AND** log release failures as warnings

#### Scenario: Locking capability unavailable
- **WHEN** `CAN_LOCK=false`
- **THEN** the skill SHALL continue existing non-locking behavior

### Requirement: Work Queue Integration in Implement Feature

The `/implement-feature` skill SHALL integrate with coordinator work queue capabilities when available.

#### Scenario: Submit independent tasks to queue
- **WHEN** independent implementation tasks are identified
- **AND** `CAN_QUEUE_WORK=true`
- **THEN** the skill SHALL submit them to the coordinator queue
- **AND** report submitted task identifiers

#### Scenario: Local claim when tasks are unclaimed
- **WHEN** submitted tasks remain unclaimed within timeout
- **AND** `CAN_QUEUE_WORK=true`
- **THEN** the skill SHALL claim and execute them locally via queue APIs
- **AND** mark completion

#### Scenario: Queue capability unavailable
- **WHEN** `CAN_QUEUE_WORK=false`
- **THEN** the skill SHALL use existing local `Task()` behavior

### Requirement: Session Handoff Hooks

Creative lifecycle skills (`/plan-feature`, `/implement-feature`, `/iterate-on-plan`, `/iterate-on-implementation`, `/cleanup-feature`, `/supervise`) SHALL use handoff hooks when `CAN_HANDOFF=true`. Host-side handoff writers (`coordination_bridge.try_handoff_write`, `PhaseRecord.to_handoff_payload()`) SHALL pass an optional `supervisor_record` key through unchanged when the caller supplies one, and SHALL omit it otherwise. Ordinary SessionStart, SessionEnd, and PreCompact hooks SHALL remain unchanged; supervisor rehydration SHALL use a supervisor-only read so their ordinary handoffs cannot mask the record. The local-fallback envelope schema (`handoff-local-fallback.schema.json`) SHALL accept the optional key.

#### Scenario: Read handoff context at skill start
- **WHEN** a lifecycle skill starts
- **AND** `CAN_HANDOFF=true`
- **THEN** the skill SHALL read recent handoffs and incorporate relevant context

#### Scenario: Write handoff summary at completion
- **WHEN** a lifecycle skill completes
- **AND** `CAN_HANDOFF=true`
- **THEN** the skill SHALL write a handoff summary with completed work, in-progress items, decisions, and next steps

#### Scenario: Handoff capability unavailable
- **WHEN** `CAN_HANDOFF=false`
- **THEN** the skill SHALL proceed without handoff operations

#### Scenario: Bridge passes the supervisor record through
- **WHEN** `try_handoff_write(content={"supervisor_record": {...}, ...})` is called
- **THEN** the `POST /handoffs/write` body SHALL contain the `supervisor_record` object unchanged
- **AND** when `content` has no `supervisor_record` key the body SHALL NOT contain one

#### Scenario: PhaseRecord carries the record without changing existing payloads
- **WHEN** a `PhaseRecord` with `supervisor_record=None` calls `to_handoff_payload()`
- **THEN** the payload SHALL equal the pre-change payload key-for-key
- **WHEN** `supervisor_record` is set
- **THEN** `to_handoff_payload()` → `from_handoff_payload()` SHALL preserve it by deep equality

#### Scenario: Local fallback file validates with the record present
- **WHEN** `write_both()` falls back to `openspec/changes/<id>/handoffs/<phase-slug>-<N>.json` for a record carrying `supervisor_record`
- **THEN** the written file SHALL validate against `handoff-local-fallback.schema.json`

### Requirement: Memory Hooks

Memory hooks SHALL be applied where historical context is high value.

- Recall at start (`CAN_MEMORY=true`): `/explore-feature`, `/plan-feature`, `/iterate-on-plan`, `/iterate-on-implementation`, `/validate-feature`
- Remember on completion (`CAN_MEMORY=true`): `/iterate-on-plan`, `/iterate-on-implementation`, `/validate-feature`

#### Scenario: Recall relevant memories
- **WHEN** a recall-enabled skill starts
- **AND** `CAN_MEMORY=true`
- **THEN** the skill SHALL query relevant memories and use applicable results

#### Scenario: Record iteration or validation outcomes
- **WHEN** a remember-enabled skill completes
- **AND** `CAN_MEMORY=true`
- **THEN** the skill SHALL store structured outcomes and lessons learned

#### Scenario: Memory capability unavailable
- **WHEN** `CAN_MEMORY=false`
- **THEN** memory hooks SHALL be skipped without failing the skill

### Requirement: Guardrail Pre-checks

The `/implement-feature` and `/security-review` skills SHALL run guardrail checks when `CAN_GUARDRAILS=true`.

In phase 1, guardrail violations SHALL be informational and SHALL NOT hard-block execution.

#### Scenario: Guardrail check indicates safe operation
- **WHEN** a guarded operation is evaluated
- **AND** `CAN_GUARDRAILS=true`
- **AND** the response indicates safe execution
- **THEN** the skill SHALL proceed

#### Scenario: Guardrail violations detected
- **WHEN** guardrail response reports violations
- **AND** `CAN_GUARDRAILS=true`
- **THEN** the skill SHALL report violation details
- **AND** continue in informational mode

#### Scenario: Guardrail capability unavailable
- **WHEN** `CAN_GUARDRAILS=false`
- **THEN** the skill SHALL continue without guardrail checks

### Requirement: Setup Coordinator Skill

The system SHALL provide canonical `skills/setup-coordinator/SKILL.md`, then sync it to runtime mirrors using the canonical distribution flow.

The skill SHALL support both:
- CLI MCP setup/verification
- Web/Cloud HTTP setup/verification

#### Scenario: CLI setup path
- **WHEN** user runs `/setup-coordinator` for CLI usage
- **THEN** the skill SHALL verify or configure MCP coordinator settings
- **AND** verify connectivity through a coordinator session/health call

#### Scenario: Web/Cloud setup path
- **WHEN** user runs `/setup-coordinator` for Web/Cloud usage
- **THEN** the skill SHALL guide HTTP API configuration (URL, credentials, allowlist considerations)
- **AND** verify API connectivity

#### Scenario: Existing configuration detected
- **WHEN** setup detects existing configuration
- **THEN** it SHALL validate and report status
- **AND** provide reconfiguration guidance on failure

#### Scenario: Setup fails
- **WHEN** setup cannot complete due to connectivity/credential issues
- **THEN** the skill SHALL report specific failure and troubleshooting guidance
- **AND** remind that standalone mode remains available

### Requirement: Coordination Bridge Script

The system SHALL provide `scripts/coordination_bridge.py` as stable HTTP coordination contract for helper scripts and Web/Cloud validation flows.

The bridge SHALL:
- Normalize endpoint/parameter differences behind stable helpers
- Detect HTTP availability and exposed capabilities
- Return no-op responses with `status="skipped"` when unavailable

#### Scenario: Bridge detects HTTP coordinator and capabilities
- **WHEN** a script calls bridge detection helper
- **AND** coordinator API is reachable
- **THEN** bridge returns availability, transport (`http`), and capability metadata

#### Scenario: Bridge provides graceful no-op fallback
- **WHEN** bridge operation is called and coordinator is unavailable
- **THEN** bridge returns `status="skipped"` with context
- **AND** does not raise unhandled exceptions for expected unavailability

#### Scenario: Bridge absorbs API contract changes
- **WHEN** coordinator HTTP endpoint shapes evolve
- **THEN** changes are localized to `scripts/coordination_bridge.py`
- **AND** downstream scripts using bridge helpers remain stable

#### Scenario: Bridge used by validation tooling
- **WHEN** validation tooling needs coordination assertions
- **THEN** tooling can use bridge helpers instead of hardcoded HTTP details

### Requirement: Gitignore Worktree Directory

The project `.gitignore` SHALL include `.git-worktrees/` to prevent worktree contents from being tracked by the main repository.

#### Scenario: Worktree contents not tracked
- **WHEN** a worktree exists at `.git-worktrees/<change-id>/`
- **AND** the user runs `git status` in the main repo
- **THEN** files inside `.git-worktrees/` SHALL NOT appear as untracked

### Requirement: Parallel Skill Family

The system SHALL provide a `parallel-*` skill family alongside the existing skills (renamed to `linear-*`) for multi-agent parallel feature development.

- The `parallel-*` skills SHALL include: `parallel-explore-feature`, `parallel-plan-feature`, `parallel-implement-feature`, `parallel-review-plan`, `parallel-review-implementation`, `parallel-validate-feature`, `parallel-cleanup-feature`.
- Existing skills SHALL be renamed to `linear-*` prefix with backward-compatible aliases.
- Both skill families SHALL coexist and share the same OpenSpec artifact structure.

#### Scenario: Invoke parallel plan skill
- **WHEN** a user invokes `/parallel-plan-feature <description>`
- **THEN** the skill SHALL produce a `contracts/` directory with OpenAPI specs and a `work-packages.yaml` conforming to `work-packages.schema.json`
- **AND** the skill SHALL validate work-packages against the schema before presenting for approval

#### Scenario: Invoke existing skill by original name
- **WHEN** a user invokes a skill by its original name (e.g., `/explore-feature`)
- **THEN** the system SHALL resolve it to the `linear-*` equivalent via alias
- **AND** behavior SHALL be identical to the pre-rename skill

#### Scenario: Parallel skill degrades when coordinator unavailable
- **WHEN** a `parallel-*` skill detects that required coordinator capabilities (`CAN_DISCOVER`, `CAN_QUEUE_WORK`, `CAN_LOCK`) are unavailable
- **THEN** the skill SHALL degrade to linear-equivalent behavior
- **AND** the skill SHALL emit a warning explaining the degradation

### Requirement: Contract-First Development Phase

The `/parallel-plan-feature` skill SHALL produce machine-readable interface definitions before any implementation agent starts.

- Contracts SHALL include OpenAPI specs as the canonical artifact for API endpoints.
- Contracts SHALL support language-specific type generation: Pydantic models for Python, TypeScript interfaces for frontend.
- Contracts SHALL include SQL schema definitions for new database tables.
- Contracts SHALL include event schemas (JSON Schema) for async communication.
- Contracts SHALL support executable mock generation via Prism from the OpenAPI spec.

#### Scenario: Plan produces contract artifacts
- **WHEN** `/parallel-plan-feature` completes successfully
- **THEN** the `contracts/` directory SHALL contain at least one valid OpenAPI spec file
- **AND** `work-packages.yaml` SHALL reference all contract files in `contracts.openapi.files`
- **AND** `contracts.revision` SHALL be set to 1

#### Scenario: Contract compliance verification layers
- **WHEN** a work package completes implementation
- **THEN** the package's verification steps SHALL include static type checking of generated types
- **AND** Schemathesis property-based testing against the OpenAPI spec (Tier A minimum)
- **AND** Pact consumer-driven contract tests when CDC is enabled

### Requirement: Contract Revision Semantics

The system SHALL enforce contract revision tracking to prevent agents from working against stale contracts.

- Any contract file modification after implementation dispatch SHALL require a `contracts.revision` bump in `work-packages.yaml`.
- The orchestrator SHALL reject results whose `contracts_revision` does not match the current `work-packages.yaml` value.

#### Scenario: Contract changes during implementation
- **WHEN** an escalation triggers a contract modification after work packages have been dispatched
- **THEN** the orchestrator SHALL bump `contracts.revision` in `work-packages.yaml`
- **AND** the orchestrator SHALL resubmit all packages whose `contracts_revision` is now stale
- **AND** the orchestrator SHALL acquire the `feature:<id>:pause` lock during the bump procedure

#### Scenario: Result with stale contract revision
- **WHEN** a completed package reports `contracts_revision` lower than the current `work-packages.yaml` value
- **THEN** the orchestrator SHALL treat the result as stale and ignore it
- **AND** the orchestrator SHALL not merge the package's worktree

### Requirement: Work Package DAG Scheduling

The `/parallel-implement-feature` skill SHALL decompose implementation into agent-scoped work packages with deterministic DAG scheduling.

- Each work package SHALL declare explicit file scope (`scope.write_allow`, `scope.read_allow`, `scope.deny`).
- Each work package SHALL declare explicit resource claims (`locks.files`, `locks.keys`).
- For any two packages that can run in parallel, `scope.write_allow` sets SHALL NOT overlap (except `wp-integration`).
- For parallel packages, `locks.keys` sets SHALL NOT overlap.
- The DAG SHALL be computed via topological sort with cycle detection.
- No dependent package SHALL run if its dependency is FAILED or CANCELLED.

#### Scenario: DAG preflight validation
- **WHEN** the orchestrator parses `work-packages.yaml` before dispatch
- **THEN** the orchestrator SHALL validate against `work-packages.schema.json`
- **AND** detect and reject cycles in the dependency graph
- **AND** verify file scope non-overlap for parallel packages
- **AND** verify logical lock non-overlap for parallel packages

#### Scenario: Dependency package fails
- **WHEN** a work package completes with `status=failed`
- **THEN** all packages that transitively depend on it SHALL be marked CANCELLED
- **AND** the orchestrator SHALL not dispatch cancelled packages

#### Scenario: All packages complete successfully
- **WHEN** all non-integration packages complete with `status=completed`
- **THEN** the orchestrator SHALL dispatch the `wp-integration` package
- **AND** `wp-integration` SHALL claim the union of all file locks from all packages

### Requirement: Scope Enforcement

The system SHALL enforce per-package file scope compliance via deterministic diff checks.

- Modified files SHALL be computed from `git diff --name-only`.
- Each modified file SHALL match at least one glob in `scope.write_allow`.
- No modified file SHALL match any glob in `scope.deny`.
- Scope violations SHALL cause the package to fail with `error_code="SCOPE_VIOLATION"`.

#### Scenario: Agent modifies file within scope
- **WHEN** a work package agent modifies a file that matches `scope.write_allow` and does not match `scope.deny`
- **THEN** the scope check SHALL pass for that file

#### Scenario: Agent modifies file outside scope
- **WHEN** a work package agent modifies a file that does not match any `scope.write_allow` glob
- **THEN** the scope check SHALL fail
- **AND** the package SHALL report `error_code="SCOPE_VIOLATION"` with the violating file paths

### Requirement: Escalation Protocol

Work package executors SHALL signal structured escalations when they cannot complete correctly under current constraints.

- Escalations SHALL be dual-written: in the package's `result.escalations[]` and as an independent `task_type="escalation"` work-queue task with `priority=1`.
- The orchestrator SHALL follow a deterministic decision procedure per escalation type.
- `BLOCKING` severity escalations SHALL trigger the pause-lock mechanism (`feature:<id>:pause`).

#### Scenario: Contract revision required escalation
- **WHEN** a package agent discovers the contract is wrong during implementation
- **THEN** the agent SHALL submit an escalation with `type="CONTRACT_REVISION_REQUIRED"` and `severity="BLOCKING"`
- **AND** the agent SHALL stop making forward progress and fail the package
- **AND** the orchestrator SHALL execute the contract revision bump procedure

#### Scenario: Non-blocking escalation
- **WHEN** a package agent encounters a flaky test unrelated to its code changes
- **THEN** the agent SHALL include an escalation with `type="FLAKY_TEST_QUARANTINE_REQUEST"` and `severity="NON_BLOCKING"` in `result.escalations[]`
- **AND** the agent MAY complete the package successfully

### Requirement: Review Agent Decoupling

`/parallel-review-plan` and `/parallel-review-implementation` SHALL operate as independent, read-only evaluation agents.

- Review agents SHALL receive artifacts as read-only input.
- Review agents SHALL produce findings conforming to `review-findings.schema.json`.
- Review agents SHALL NOT modify any artifacts directly.
- Review agents SHALL support dispatch to different AI vendors than the implementing agent.

#### Scenario: Review produces actionable findings
- **WHEN** `/parallel-review-implementation` reviews a completed work package's diff
- **THEN** the review SHALL produce a findings table with `id`, `type`, `criticality`, `description`, and `disposition`
- **AND** each finding SHALL have disposition of `fix`, `regenerate`, `accept`, or `escalate`

#### Scenario: Review finding with fix disposition
- **WHEN** a review finding has `disposition="fix"`
- **THEN** the orchestrator SHALL dispatch a `wp-fix-<package_id>` package inheriting the same locks and scope

### Requirement: Continuous Validation

Validation SHALL be distributed across implementation phases rather than concentrated in a monolithic post-implementation step.

- Linting, type checking, and unit tests SHALL run during implementation in each package's `verification.steps`.
- Contract compliance (Schemathesis, Pact) SHALL run during implementation at Tier A minimum.
- Scope compliance SHALL run after code generation as a deterministic diff check.
- Full end-to-end and integration tests SHALL run only in `wp-integration` and `/parallel-validate-feature`.

#### Scenario: Package-level verification during implementation
- **WHEN** a work package agent completes code generation
- **THEN** the agent SHALL execute all `verification.steps` in order
- **AND** on any step failure the agent SHALL fail fast without continuing to subsequent steps
- **AND** the result SHALL include which step failed and why

### Requirement: Feature Registry and Cross-Feature Coordination

The coordinator SHALL maintain a feature registry for cross-feature resource claim management.

- Each registered feature SHALL declare resource claims using the lock key namespace.
- The coordinator SHALL produce parallel feasibility assessments: `FULL`, `PARTIAL`, or `SEQUENTIAL`.
- Cross-feature resource collisions SHALL be handled via the `RESOURCE_CONFLICT` escalation type.

#### Scenario: Two features with no resource conflicts
- **WHEN** two features register resource claims that do not overlap
- **THEN** the feasibility assessment SHALL be `FULL`

#### Scenario: Two features with blocking conflicts
- **WHEN** two features claim the same critical resource
- **THEN** the feasibility assessment SHALL be `SEQUENTIAL`
- **AND** the second feature SHALL wait until the first completes

### Requirement: CI Coverage for Skill Test Suites

The CI pipeline SHALL include a dedicated job that runs the test suites for diagnostic skills (bug-scrub and fix-scrub) on every push and pull request.

- **GIVEN** the CI pipeline runs on push to main or on a pull request
- **WHEN** the `test-skills` job executes
- **THEN** it SHALL run all tests in `skills/bug-scrub/tests/` and `skills/fix-scrub/tests/`
- **AND** it SHALL use the agent-coordinator virtual environment for pytest execution
- **AND** it SHALL run from the repository root to preserve cross-skill import path resolution
- **AND** a test failure SHALL block the CI pipeline (non-`continue-on-error`)

#### Scenario: Skills tests pass in CI

- **GIVEN** a push to main with no regressions in skill scripts
- **WHEN** the `test-skills` CI job runs
- **THEN** all bug-scrub and fix-scrub tests SHALL pass
- **AND** the job SHALL report success

#### Scenario: Skills test failure blocks CI

- **GIVEN** a pull request that introduces a regression in a skill script
- **WHEN** the `test-skills` CI job runs
- **THEN** the failing test SHALL be reported
- **AND** the CI pipeline SHALL not pass

### Requirement: Launcher Invariant (All Write Skills)

Every skill that modifies git state (commit, branch checkout, merge) SHALL operate in a worktree, never on the shared checkout. The shared checkout is a read-only launcher.

- The launcher invariant SHALL apply to: `parallel-plan-feature`, `linear-plan-feature`, `parallel-implement-feature`, `linear-implement-feature`, `parallel-cleanup-feature`, `linear-cleanup-feature`
- The launcher invariant SHALL NOT apply to read-only skills: `*-explore-feature`, `*-review-*`, `*-validate-feature`
- Skills SHALL call `scripts/worktree.py setup <change-id>` (feature-level) or `scripts/worktree.py setup <change-id> --agent-id <id>` (package-level) as their first write-capable step
- No skill SHALL run `git add`, `git commit`, `git checkout`, or `git merge` in the shared checkout directory

#### Scenario: Two planning sessions from same checkout
- **WHEN** terminal 1 runs `/parallel-plan-feature` for change `feature-a` and terminal 2 runs `/parallel-plan-feature` for change `feature-b` from the same checkout
- **THEN** terminal 1 creates worktree `.git-worktrees/feature-a/` on branch `openspec/feature-a`
- **AND** terminal 2 creates worktree `.git-worktrees/feature-b/` on branch `openspec/feature-b`
- **AND** both commit their planning artifacts to their respective branches
- **AND** the shared checkout is never modified

#### Scenario: Planning worktree reused by implementation
- **WHEN** `/parallel-plan-feature` completes and pins its worktree
- **AND** user approves and runs `/parallel-implement-feature` for the same change
- **THEN** implementation reuses the existing feature branch (with planning artifacts)
- **AND** creates sub-worktrees for each package from that branch

---

### Requirement: Planning Skills Use Feature-Level Worktrees

`parallel-plan-feature` and `linear-plan-feature` SHALL create a feature-level worktree for artifact creation, committing planning artifacts to the feature branch.

- Planning skills SHALL call `worktree.py setup <change-id>` (no agent-id) at skill start
- All artifact creation (`openspec new change`, writing proposal/design/specs/tasks/work-packages) SHALL happen inside the worktree
- Planning skills SHALL commit artifacts to branch `openspec/<change-id>` and push
- Planning skills SHALL pin the worktree after completion (for reuse by implementation)

#### Scenario: Parallel plan feature uses worktree
- **WHEN** user runs `/parallel-plan-feature "add user auth"` with change-id `add-user-auth`
- **THEN** skill creates worktree `.git-worktrees/add-user-auth/` on branch `openspec/add-user-auth`
- **AND** all OpenSpec artifacts are created inside that worktree
- **AND** artifacts are committed and pushed on `openspec/add-user-auth`
- **AND** worktree is pinned for reuse

---

### Requirement: Cleanup Skills Use Worktrees

`parallel-cleanup-feature` and `linear-cleanup-feature` SHALL perform merge, archive, and branch operations inside a worktree.

- Cleanup skills SHALL call `worktree.py setup <change-id> --agent-id cleanup` at skill start
- All merge (`gh pr merge`), archive (`openspec archive`), and branch operations SHALL happen inside the cleanup worktree
- After cleanup completes, the skill SHALL teardown all remaining worktrees for the change-id and run `worktree.py gc`

#### Scenario: Parallel cleanup uses worktree
- **WHEN** user runs `/parallel-cleanup-feature add-user-auth`
- **THEN** skill creates worktree `.git-worktrees/add-user-auth/cleanup/`
- **AND** performs merge and archive operations inside that worktree
- **AND** tears down all worktrees for `add-user-auth` after completion

---

### Requirement: Implementation Orchestrator Worktree Setup

The `parallel-implement-feature` orchestrator SHALL create a dedicated worktree for every work package — including root packages — before implementation begins.

- The orchestrator SHALL call `scripts/worktree.py setup <change-id> --agent-id <package-id>` for every package (root and parallel) before implementation
- The orchestrator SHALL NEVER modify the shared checkout directly — it is a read-only launcher
- The orchestrator SHALL implement root packages (no dependencies) sequentially in their own worktrees, merging each into the feature branch before parallel dispatch
- The orchestrator SHALL pin all parallel worktrees during execution to prevent GC reclamation
- The orchestrator SHALL record worktree paths and branches in the agent dispatch context
- The orchestrator SHALL teardown all worktrees after integration completes or on failure

#### Scenario: Orchestrator creates worktrees for parallel packages
- **WHEN** orchestrator dispatches 3 parallel packages (wp-backend, wp-frontend, wp-tests) for change `add-auth`
- **THEN** `.git-worktrees/add-auth/wp-backend/`, `.git-worktrees/add-auth/wp-frontend/`, `.git-worktrees/add-auth/wp-tests/` exist
- **AND** branches `openspec/add-auth/wp-backend`, `openspec/add-auth/wp-frontend`, `openspec/add-auth/wp-tests` exist
- **AND** all three worktrees are registered in `.git-worktrees/.registry.json`
- **AND** all three are pinned

#### Scenario: Root packages implemented in worktrees, not shared checkout
- **WHEN** DAG has root package `wp-contracts` (no deps) and parallel packages depending on it
- **THEN** orchestrator creates worktree `.git-worktrees/add-auth/wp-contracts/`
- **AND** implements `wp-contracts` in that worktree
- **AND** merges `wp-contracts` branch into feature branch
- **AND** tears down the root worktree
- **AND** parallel package worktrees are created from the updated feature branch
- **AND** the shared checkout is never modified

#### Scenario: Multiple orchestrators on same checkout do not conflict
- **WHEN** terminal 1 runs `/parallel-implement-feature feature-a` and terminal 2 runs `/parallel-implement-feature feature-b` from the same checkout
- **THEN** terminal 1 creates worktrees under `.git-worktrees/feature-a/`
- **AND** terminal 2 creates worktrees under `.git-worktrees/feature-b/`
- **AND** the shared checkout remains unchanged
- **AND** no git staging, branch switching, or file contention occurs between the two

#### Scenario: Worktrees cleaned up after completion
- **WHEN** integration merge completes successfully
- **THEN** orchestrator calls `worktree.py teardown` for each package worktree
- **AND** worktrees are removed from the registry

---

### Requirement: Agent Dispatch with Worktree Context

The orchestrator SHALL include worktree path and branch information in every parallel agent dispatch, and use vendor isolation when available as a safety net.

- For vendors supporting agent isolation (e.g., Claude Code `isolation: "worktree"`), the dispatch SHALL use the vendor isolation mechanism as a safety net
- For vendors without isolation support, the agent prompt SHALL instruct the agent to `cd` into the worktree path as its first action
- The dispatch prompt SHALL include `WORKTREE_PATH`, `BRANCH`, `CHANGE_ID`, and `PACKAGE_ID` for every parallel agent
- The agent SHALL verify it is operating in the correct worktree before modifying files

#### Scenario: Claude Code agent dispatched with vendor isolation
- **WHEN** orchestrator dispatches a parallel package to a Claude Code agent
- **THEN** Agent tool call includes `isolation: "worktree"` parameter
- **AND** agent prompt includes the worktree path and branch from our registry
- **AND** agent commits to the registered branch name

#### Scenario: Non-isolating vendor agent dispatched with cd instruction
- **WHEN** orchestrator dispatches a parallel package to an agent without isolation support
- **THEN** agent prompt begins with `cd <worktree-path>` instruction
- **AND** agent operates exclusively within that directory
- **AND** agent commits to the registered branch name

#### Scenario: Agent worktree verification
- **WHEN** agent begins work on a package
- **THEN** agent verifies `git rev-parse --show-toplevel` matches the expected worktree path
- **AND** agent verifies `git branch --show-current` matches the expected branch name
- **AND** if verification fails, agent reports error rather than proceeding in wrong directory

---

### Requirement: Integration Merge Protocol

After all parallel packages complete, an integration agent SHALL merge per-package branches into the feature branch with conflict detection.

- The integration merge SHALL use `git merge --no-ff` for each package branch to preserve per-package commit history
- Merge conflicts SHALL be treated as scope overlap violations and reported as errors
- The integration agent SHALL run the full verification suite after merging all branches
- The integration agent SHALL operate in its own worktree (`--agent-id integrator`)

#### Scenario: Clean integration merge
- **WHEN** all 3 parallel packages complete with non-overlapping changes
- **THEN** integrator merges `openspec/add-auth/wp-backend`, `openspec/add-auth/wp-frontend`, `openspec/add-auth/wp-tests` into `openspec/add-auth`
- **AND** each merge uses `--no-ff` creating a merge commit
- **AND** full test suite passes on the merged result

#### Scenario: Merge conflict detected
- **WHEN** two packages modified the same file (scope violation)
- **THEN** integrator reports the conflict as a SCOPE_VIOLATION escalation
- **AND** identifies the conflicting files and packages
- **AND** does NOT attempt automatic conflict resolution

---

### Requirement: Vendor-Agnostic Isolation Strategy

The worktree isolation approach SHALL work across agent vendors without requiring vendor-specific code paths in the core orchestration logic.

- The orchestrator's worktree management (Layer 1) SHALL be identical regardless of agent vendor
- Vendor-specific isolation (Layer 2) SHALL be configured via the agent profile in `agents.yaml`, not hardcoded
- The `agents.yaml` schema SHALL support an optional `isolation` field per agent type
- When vendor isolation is unavailable, the system SHALL degrade to cd-based worktree access with a logged warning

#### Scenario: Agent profile declares isolation capability
- **WHEN** `agents.yaml` declares `claude-code-local` with `isolation: worktree`
- **THEN** orchestrator uses `Agent(isolation="worktree")` when dispatching to that agent
- **AND** also sets up our Layer 1 worktree for registry/lifecycle tracking

#### Scenario: Agent profile without isolation capability
- **WHEN** `agents.yaml` declares `codex-local` without an `isolation` field
- **THEN** orchestrator dispatches without vendor isolation
- **AND** agent prompt includes explicit `cd <worktree-path>` instruction
- **AND** a warning is logged that vendor isolation is unavailable

### Requirement: Change Context Traceability Artifact

The system SHALL produce a `change-context.md` artifact during the feature workflow that maps every spec requirement to its implementing code, tests, and validation evidence.

The artifact SHALL contain the following sections:
- **Requirement Traceability Matrix**: One row per SHALL/MUST requirement with columns: Req ID, Spec Source, Description, Files Changed, Test(s), Evidence
- **Design Decision Trace**: One row per decision from design.md (omitted when no design.md exists)
- **Review Findings Summary**: Synthesized review findings (parallel workflow only, omitted for linear)
- **Coverage Summary**: Exact counts of requirements traced, tests mapped, evidence collected, gaps, and deferred items

#### Scenario: Artifact generated during linear implementation
- **WHEN** the agent executes `/implement-feature <change-id>`
- **THEN** the system SHALL create `change-context.md` in the change directory
- **AND** the Requirement Traceability Matrix SHALL contain one row per SHALL/MUST clause from `specs/<capability>/spec.md`
- **AND** the Req ID format SHALL be `<capability>.<N>` where N is the ordinal position in the spec file

#### Scenario: Artifact generated during parallel implementation
- **WHEN** the orchestrator executes `/parallel-implement-feature <change-id>`
- **THEN** the system SHALL create `change-context.md` after integration merge
- **AND** the Files Changed column SHALL cross-reference `files_modified` from work-queue results per package
- **AND** the Review Findings Summary SHALL synthesize findings from all `review-findings.json` files

#### Scenario: Backward compatibility for pre-existing changes
- **WHEN** `/validate-feature` runs on a change that lacks `change-context.md`
- **THEN** the system SHALL generate the skeleton on-the-fly from specs and git diff
- **AND** proceed with evidence population as normal

#### Scenario: Coverage summary accuracy
- **WHEN** `change-context.md` is populated
- **THEN** the Coverage Summary SHALL use exact counts (not estimates)
- **AND** gaps SHALL list requirements with no test mapping
- **AND** deferred items SHALL list requirements that could not be verified

### Requirement: 3-Phase Incremental Generation

The `change-context.md` artifact SHALL be built incrementally across three
workflow phases, with the Contract Ref column generated from traceability
citations rather than mapped by hand.

#### Scenario: Phase 1 — Test plan (pre-implementation)
- **WHEN** the agent reads spec delta files before implementing tasks
- **THEN** the system SHALL populate Req ID, Spec Source, Description, Contract Ref, Design Decision, and Test(s) columns
- **AND** Contract Ref SHALL be generated from the traceability citations in the capability's contracts: for each requirement row, the contract documents whose operations cite that requirement's derived identifier, or `---` if no operation cites it
- **AND** the generator SHALL derive the ordinal Req ID and the traceability identifier from the same parse of the spec delta, joining rows to citations by parse position — it SHALL NOT re-match requirements to citations by name similarity
- **AND** Contract Ref SHALL NOT be populated by hand when the capability has any traced contract document
- **AND** Design Decision SHALL reference the decision from `design.md` (e.g., `D3`) that the requirement validates, or `---` if none applies
- **AND** Files Changed SHALL be set to `---`
- **AND** Evidence SHALL be set to `---`
- **AND** the agent SHALL write failing tests (RED) for each row in the matrix

#### Scenario: Phase 2 — Implementation
- **WHEN** the agent completes implementation tasks
- **THEN** the system SHALL update the Files Changed column with actual source files modified
- **AND** tests from Phase 1 SHALL now pass (GREEN)
- **AND** the Design Decision Trace Implementation column SHALL be populated if design.md exists

#### Scenario: Phase 3 — Validation evidence
- **WHEN** `/validate-feature` runs the spec compliance phase
- **THEN** the system SHALL fill the Evidence column for each requirement row
- **AND** evidence values SHALL be one of: `pass <short-SHA>`, `fail <short-SHA>`, `deferred <reason>`

### Requirement: TDD Enforcement via Change Context

The implementation workflow SHALL enforce test-driven development structurally through the change-context artifact.

#### Scenario: Tests written before implementation code
- **WHEN** the agent begins the implementation phase
- **THEN** step 3a "Generate Change Context & Test Plan" SHALL execute before step 3 "Implement Tasks"
- **AND** the Test(s) column SHALL be populated with planned test function names derived from spec scenarios
- **AND** those tests SHALL be written as failing tests before any implementation code

#### Scenario: Tests encode spec scenarios
- **WHEN** the agent writes tests in Phase 1
- **THEN** each test function SHALL encode the corresponding spec scenario's WHEN/THEN/AND clauses as assertions
- **AND** tests for requirements with a Contract Ref SHALL assert against the contracted interface (e.g., validate response schemas match OpenAPI spec, event payloads match JSON schema, DB operations respect schema constraints)
- **AND** tests for requirements with a Design Decision SHALL verify the chosen approach (e.g., if D3 chose pg_notify over polling, test that NOTIFY is used, not SELECT loops)
- **AND** tests for scenarios requiring live services SHALL use `@pytest.mark.integration` or `@pytest.mark.e2e` markers

#### Scenario: Existing TDD advisory replaced
- **WHEN** the skill instructions for `/implement-feature` are updated
- **THEN** the existing 3-line TDD advisory note SHALL be removed
- **AND** TDD enforcement SHALL be achieved through the structural step ordering (step 3a before step 3)

### Requirement: Validation Report Spec Compliance Refactoring

The `validation-report.md` template SHALL reference `change-context.md` for spec compliance instead of duplicating the data.

#### Scenario: Spec compliance section replaced
- **WHEN** `/validate-feature` generates the validation report
- **THEN** the "Spec Compliance Details" section SHALL be replaced with a reference to `change-context.md`
- **AND** only a summary count (N/M requirements verified) SHALL appear in the validation report

#### Scenario: Operational phases retained
- **WHEN** the validation report is generated
- **THEN** all operational phases (Deploy, Smoke, Security, E2E, Architecture, Logs, CI/CD) SHALL be retained unchanged

### Requirement: Change Context Update During Iteration

The `/iterate-on-implementation` skill SHALL update `change-context.md` when iteration findings change the requirement-to-code mapping.

#### Scenario: New requirement discovered during iteration
- **WHEN** an iteration finding reveals a missing spec requirement
- **THEN** a new row SHALL be added to the Requirement Traceability Matrix
- **AND** the corresponding test SHALL be written before the fix is implemented

#### Scenario: Files or tests changed during iteration
- **WHEN** an iteration adds new files, tests, or changes requirement mappings
- **THEN** the Files Changed and Test(s) columns SHALL be updated accordingly
- **AND** the Coverage Summary SHALL be updated with new counts

### Requirement: Implement Feature Skill Step Structure

The `/implement-feature` skill SHALL include a new step 3a "Generate Change Context & Test Plan" inserted before the existing "Implement Tasks" step.

#### Scenario: Step ordering enforces TDD
- **WHEN** the agent executes `/implement-feature <change-id>`
- **THEN** step 3a SHALL execute before step 3
- **AND** step 3a SHALL produce `change-context.md` with the traceability skeleton and failing tests
- **AND** step 3 SHALL reference tests from step 3a as the behavioral specification

### Requirement: PR Body Includes Change Context Link

The PR creation step SHALL include a link to `change-context.md` alongside the existing proposal link.

#### Scenario: Change context linked in PR
- **WHEN** the agent creates a PR via `gh pr create`
- **THEN** the PR body SHALL include: `**Change Context**: openspec/changes/<change-id>/change-context.md`

### Requirement: Parallel Cleanup Feature Coordinator Integration

The `parallel-cleanup-feature` skill SHALL reference actual coordinator MCP tools and HTTP endpoints instead of pseudo-code for merge queue and feature registry operations.

#### Scenario: Merge queue enqueue in skill
- WHEN the skill enqueues a feature for merge
- THEN it SHALL call MCP tool `enqueue_merge` or HTTP `POST /merge-queue/enqueue`
- AND NOT reference `merge_queue.enqueue()` pseudo-code

#### Scenario: Pre-merge checks in skill
- WHEN the skill runs pre-merge checks
- THEN it SHALL call MCP tool `run_pre_merge_checks` or HTTP `POST /merge-queue/check/{feature_id}`

#### Scenario: Mark merged in skill
- WHEN the skill marks a feature as merged
- THEN it SHALL call MCP tool `mark_merged` or HTTP `POST /merge-queue/merged/{feature_id}`

#### Scenario: Coordinator unavailable fallback
- WHEN the coordinator is unavailable
- THEN the skill SHALL degrade to `linear-cleanup-feature` behavior without error

### Requirement: Infrastructure Skill Packaging

Scripts referenced by multiple skills MUST be packaged as infrastructure skills under `skills/` with a `SKILL.md` and a `scripts/` subdirectory.

#### Scenario: Shared script is packaged as infrastructure skill
- **GIVEN** a Python script in `scripts/` that is referenced by 2+ skills
- **WHEN** the skill packaging is evaluated
- **THEN** the script MUST exist in an infrastructure skill directory under `skills/<infra-skill>/scripts/`
- **AND** the infrastructure skill MUST have a `SKILL.md` file

### Requirement: Infrastructure Skills Are Not User-Invocable

Infrastructure skills MUST set `user_invocable: false` in their SKILL.md frontmatter and `category: Infrastructure`.

#### Scenario: Infrastructure skill frontmatter
- **GIVEN** an infrastructure skill directory under `skills/`
- **WHEN** the SKILL.md frontmatter is parsed
- **THEN** the `user_invocable` field MUST be `false`
- **AND** the `category` field MUST be `Infrastructure`

### Requirement: Infrastructure Skill API Documentation

Infrastructure skills MUST document all script entry points, arguments, outputs, and exit codes in their SKILL.md.

#### Scenario: Script API is documented
- **GIVEN** an infrastructure skill with scripts in `scripts/`
- **WHEN** the SKILL.md is reviewed
- **THEN** each script MUST have documented entry point, CLI arguments, stdout/stderr format, and exit codes

### Requirement: Sibling-Relative Path Resolution

Skills MUST reference infrastructure scripts using sibling-relative paths: `<skill-base-dir>/../<infra-skill>/scripts/<script>`.

#### Scenario: Skill references infrastructure script
- **GIVEN** a skill that depends on `worktree.py`
- **WHEN** the SKILL.md path reference is evaluated
- **THEN** the path MUST use the pattern `<skill-base-dir>/../worktree/scripts/worktree.py`
- **AND** MUST NOT use `scripts/worktree.py` (repo-root-relative)

### Requirement: No Repo-Root Script References

Skills MUST NOT reference scripts at repo-root paths (e.g., `scripts/X.py`) in SKILL.md instructions.

#### Scenario: SKILL.md has no repo-root script paths
- **GIVEN** any SKILL.md file under `skills/`
- **WHEN** scanned for path references
- **THEN** no references matching `scripts/<name>.py` without `<skill-base-dir>` prefix SHALL be found

### Requirement: Sibling-Relative Python Imports

Python scripts that import from other skill packages MUST use sibling-relative `sys.path` resolution, not repo-root-relative.

#### Scenario: Python cross-skill import
- **GIVEN** a Python script in `skills/<skill-a>/scripts/` that imports from `skills/<skill-b>/scripts/`
- **WHEN** the `sys.path` manipulation is evaluated
- **THEN** the path MUST resolve relative to the script location via `Path(__file__).parent.parent.parent / "<skill-b>" / "scripts"`

### Requirement: Infrastructure Skills Are Synced

`install.sh` MUST sync infrastructure skills alongside SDLC skills to every runtime mirror it writes.

#### Scenario: install.sh syncs infrastructure skills
- **GIVEN** infrastructure skill directories exist under `skills/`
- **WHEN** `install.sh` is executed
- **THEN** infrastructure skills MUST appear in `.claude/skills/` and `.agents/skills/`
- **AND** no `.gemini/skills/` tree SHALL be produced or expected

### Requirement: Source Script Sync

`install.sh` MUST copy source scripts from `scripts/` into infrastructure skill directories before syncing to agents.

#### Scenario: Source scripts are synced to infra skill
- **GIVEN** `scripts/worktree.py` exists as the source of truth
- **WHEN** `install.sh` is executed
- **THEN** `skills/worktree/scripts/worktree.py` MUST be updated to match the source

### Requirement: Cross-Repo Portability

Every skill selected by `skills/install.sh` SHALL function from the installed consumer layout without access to the `agentic-coding-tools` source checkout. The runtime dependency closure MAY include installed skill directories, installed `shared/`, installed `references/`, installed OpenSpec assets, declared third-party dependencies, and consumer-owned project files explicitly documented by the skill. It MUST NOT require a canonical repo-root `skills/` or `scripts/` tree, `agent-coordinator/`, or source-repository `docs/` files.

#### Scenario: Complete install runs without source checkout
- **WHEN** `skills/install.sh` rsyncs the complete payload into a fresh consumer repository
- **AND** the consumer has no canonical `skills/`, repo-root `scripts/`, `agent-coordinator/`, or source-repository `docs/`
- **THEN** every installed runtime entry point SHALL import or execute successfully through its documented smoke invocation
- **AND** optional external services SHALL fail or degrade through their documented public boundary rather than a missing source-tree import

#### Scenario: Missing runtime dependency blocks installation validation
- **WHEN** an installed entry point references a source-repository file that is absent from the declared payload
- **THEN** the portability gate SHALL fail
- **AND** identify both the referring source file and the missing installed target

### Requirement: Review Dispatcher Protocol

The system SHALL provide a `ReviewDispatcher` that can invoke review skills on
different AI vendor CLIs (Claude Code, Codex, antigravity, grok, pi). Parsed
stdout SHALL be coerced, schema-validated, and optionally repair-retried
before it is written as a findings file.

#### Scenario: Dispatch review to Codex

- **GIVEN** a completed implementation package
- **WHEN** the orchestrator dispatches a review to Codex
- **THEN** the Codex CLI is invoked with the schema-derived review skill prompt
  and artifact paths
- **AND** a structured findings JSON file is produced at the expected output
  path if Codex returns a valid (after coercion/repair) document

#### Scenario: Dispatch review to grok

- **GIVEN** a completed implementation package
- **WHEN** the orchestrator dispatches a review to grok
- **THEN** the grok CLI is invoked with the review skill prompt and artifact
  paths
- **AND** the invocation SHALL use `--output-format json` so the result is a
  structured envelope rather than scraped stdout
- **AND** a structured findings JSON file is produced at the expected output
  path

### Requirement: Reviewer Discovery via Coordinator

The `ReviewDispatcher` SHALL discover available reviewers via coordinator `discover_agents()` when the coordinator is available.

#### Scenario: Discover available reviewers

- GIVEN the coordinator is running and agents are registered
- WHEN the dispatcher calls `discover_agents(capability="review")`
- THEN it receives a list of agents with review capability and their vendor types

### Requirement: Reviewer Discovery Fallback

The `ReviewDispatcher` SHALL fall back to binary detection (`which codex`, `which agy`, `which grok`, `which pi`) when the coordinator is unavailable.

#### Scenario: Discover reviewers without coordinator

- GIVEN the coordinator is unavailable
- WHEN the dispatcher attempts to discover reviewers
- THEN it checks for CLI binaries on PATH via `which`
- AND returns available vendors based on binary presence
- AND it SHALL NOT probe for a `gemini` binary

### Requirement: Vendor Diversity

The `ReviewDispatcher` SHALL dispatch reviews to at least one vendor different from the implementing agent when multiple vendors are available.

#### Scenario: Ensure vendor diversity

- GIVEN Claude is the implementing agent and Codex and grok are available
- WHEN the dispatcher selects reviewers
- THEN at least one of Codex or grok is selected as a reviewer

### Requirement: Parallel Review Dispatch

The `ReviewDispatcher` SHALL execute vendor reviews in parallel (concurrent
subprocess invocation). Wall-clock time for a round SHALL be dominated by
the slowest vendor, not the sum of vendors. Async submit+poll vendors SHALL
be submitted concurrently, then polled. Review cwd SHALL be read-only; if a
vendor CLI fails because of concurrent git access, the dispatcher SHALL
retry that vendor on a detached snapshot worktree.

#### Scenario: Parallel dispatch to multiple vendors

- **GIVEN** Codex and grok are both available
- **WHEN** the dispatcher dispatches reviews
- **THEN** both vendor subprocesses are started concurrently
- **AND** results are collected as each completes
- **AND** a test with two 2-second stub processes SHALL finish in under 3
  seconds

#### Scenario: Sequential dispatch is a bug

- **GIVEN** two stub vendors that each sleep 2 seconds
- **WHEN** `dispatch_and_wait` runs
- **THEN** elapsed time SHALL be less than 4 seconds

### Requirement: Config-Driven Generic Adapter

A single `CliVendorAdapter` class SHALL handle all vendors, parameterized by CLI configuration from `agents.yaml`. There SHALL NOT be per-vendor adapter subclasses.

#### Scenario: Adapter constructed from config

- GIVEN agents.yaml contains a `cli` section for `codex-local` with `command: codex` and dispatch modes
- WHEN the ReviewOrchestrator loads agent config
- THEN it creates a `CliVendorAdapter` instance for `codex-local` using the config
- AND `dispatch_review()` returns a `DispatchResult` with vendor, process handle, output path, and timing

### Requirement: Vendor Timeout Enforcement

The `ReviewDispatcher` SHALL enforce a configurable **per-vendor** timeout from
the dispatch-timeout budget table (default table values replace the previous
global 300-second default) and terminate timed-out processes. The result SHALL
be marked timed out with an error message and `error_class=transient`. A timed
out vendor SHALL NOT be treated as a successful review.

#### Scenario: Vendor times out

- **GIVEN** a vendor review is dispatched with that vendor's budget (or an
  override)
- **WHEN** the vendor process exceeds the timeout
- **THEN** the process is terminated
- **AND** the result is marked as timed out with an error message
- **AND** `success` is false

### Requirement: Consensus Synthesizer

The system SHALL provide a `ConsensusSynthesizer` that merges findings from multiple vendor review outputs.

#### Scenario: Synthesize findings from two vendors

- GIVEN findings JSON from Codex and grok for the same package
- WHEN the synthesizer processes both
- THEN it produces a consensus report with matched and unmatched findings

### Requirement: Cross-Vendor Finding Matching

Findings SHALL be matched across vendors using file location, finding type, and description similarity.

#### Scenario: Match identical findings

- GIVEN Codex finding: security issue at `src/api.py:42`
- AND grok finding: security issue at `src/api.py:42`
- WHEN the matching algorithm runs
- THEN the findings are matched with high confidence (score >= 0.8)

### Requirement: Confirmed Finding Classification

A finding confirmed by 2+ vendors SHALL be classified as `confirmed` in the consensus report.

#### Scenario: Two vendors agree on finding

- GIVEN matching findings from Codex and grok
- WHEN consensus is computed
- THEN the finding status is `confirmed`

### Requirement: Unconfirmed Finding Classification

A finding reported by only one vendor SHALL be classified as `unconfirmed` in the consensus report.

#### Scenario: Single vendor finding

- GIVEN a finding from Codex with no match from grok
- WHEN consensus is computed
- THEN the finding status is `unconfirmed`

### Requirement: Disagreement Classification

When vendors disagree on disposition (e.g., `fix` vs `accept`), the finding
SHALL be classified as `disagreement` in the consensus report and **parked**
on the ledger. Parking SHALL NOT abort the convergence loop.

#### Scenario: Vendors disagree on disposition

- **GIVEN** Codex says disposition=`fix` and grok says disposition=`accept`
  for matched findings
- **WHEN** consensus is computed
- **THEN** the finding status is `disagreement`
- **AND** the recommended disposition is `escalate`
- **AND** the ledger item status is `parked`

### Requirement: Consensus Report Schema Conformance

The consensus report SHALL conform to `openspec/schemas/consensus-report.schema.json`.

#### Scenario: Valid consensus report

- GIVEN synthesized consensus findings
- WHEN the report is generated
- THEN it validates against the consensus-report JSON schema

### Requirement: Integration Gate Uses Consensus

The integration gate SHALL use consensus findings: `confirmed` findings with disposition `fix` SHALL block integration.

#### Scenario: Confirmed fix finding blocks gate

- GIVEN a consensus report with a confirmed finding (disposition=`fix`)
- WHEN the integration gate checks
- THEN the gate returns BLOCKED_FIX

### Requirement: Unconfirmed Findings Warn Only

`Unconfirmed` findings SHALL generate warnings but SHALL NOT block integration.

#### Scenario: Unconfirmed finding passes gate

- GIVEN a consensus report with only unconfirmed findings
- WHEN the integration gate checks
- THEN the gate returns PASS with warnings

### Requirement: Disagreement Findings Escalate

`Disagreement` findings SHALL be parked for human review. At SUBMIT_PR, if
parked items remain, the merge-authorization path MAY surface them as
`BLOCKED_ESCALATE`. Mid-loop `converge()` SHALL NOT stop solely because a
disagreement exists.

#### Scenario: Disagreement finding is parked not a loop abort

- **GIVEN** a consensus report with a disagreement finding and no blocking
  items
- **WHEN** the convergence exit condition is checked
- **THEN** the loop SHALL return converged with parked leftovers
- **AND** `parked-disagreements.json` SHALL contain the finding

#### Scenario: Disagreement finding escalates

- **GIVEN** a consensus report with a disagreement finding
- **WHEN** the integration gate checks at SUBMIT_PR
- **THEN** the gate MAY return BLOCKED_ESCALATE for parked leftovers
- **AND** mid-loop `converge()` SHALL NOT abort solely because a disagreement exists

### Requirement: Quorum Reporting

The integration gate SHALL report quorum status (how many vendors reviewed vs. how many were requested).

#### Scenario: Quorum met

- GIVEN 2 vendors requested and 2 returned findings
- WHEN the consensus report is generated
- THEN `quorum_met` is true and `quorum_received` equals `quorum_requested`

### Requirement: Single Vendor Fallback

If no secondary vendors are available, the system SHALL proceed with single-vendor review and emit a warning.

#### Scenario: Only primary vendor available

- GIVEN Claude is the only available agent
- WHEN the dispatcher attempts multi-vendor review
- THEN it proceeds with Claude self-review
- AND emits a warning that vendor diversity was not achieved

### Requirement: Vendor Failure Resilience

If a vendor fails (timeout, invalid output after repair, crash, blinded-empty,
classified AUTH/UNAVAILABLE/CAPACITY), the system SHALL skip that vendor's
findings and proceed with available **valid** results. A failed vendor SHALL
not be recorded as a successful empty review.

#### Scenario: One vendor fails

- **GIVEN** Codex and grok are dispatched
- **AND** Codex times out
- **WHEN** results are collected
- **THEN** grok's findings are used
- **AND** the consensus report notes Codex's failure
- **AND** Codex does not contribute `findings: []` as a successful vote

### Requirement: Total Failure Warning

If all vendor dispatches fail, the system SHALL emit a warning and require manual human review before integration.

#### Scenario: All vendors fail

- GIVEN Codex and grok are both dispatched
- AND both fail
- WHEN results are collected
- THEN the system emits a warning requiring manual review
- AND the integration gate returns BLOCKED_ESCALATE

### Requirement: Dispatch Modes from Config

Dispatch modes and their CLI args SHALL be read from `agents.yaml` under `cli.dispatch_modes`. The adapter SHALL NOT hardcode CLI flags for any vendor.

#### Scenario: Review mode reads args from config

- GIVEN agents.yaml contains `codex-local.cli.dispatch_modes.review.args: [exec, -s, read-only]`
- WHEN the adapter builds the command for review mode
- THEN the command is `["codex", "exec", "-s", "read-only", "<prompt>"]`

#### Scenario: Alternative mode reads args from config

- GIVEN agents.yaml contains `pi-local.cli.dispatch_modes.alternative.args: [--provider, openrouter]`
- WHEN the adapter builds the command for alternative mode
- THEN the command is `["pi", "--provider", "openrouter", "<prompt>"]`

#### Scenario: Prompt delivered via stdin when configured

- GIVEN agents.yaml sets `prompt_via_stdin: true` for `grok-local`
- WHEN the adapter builds the command
- THEN the prompt SHALL NOT be appended as a trailing positional argument
- AND the prompt SHALL be written to the subprocess stdin instead

### Requirement: CLI Configuration Schema

Each agent entry in `agents.yaml` SHALL support an optional `cli` section with: `command` (binary name), `dispatch_modes` (map of mode name to args list), `model_flag` (flag syntax for model override), `model` (primary model or null), and `model_fallbacks` (ordered fallback list).

#### Scenario: Agent with no cli section

- GIVEN an agent entry in agents.yaml without a `cli` section
- WHEN the ReviewOrchestrator loads agent config
- THEN no adapter is created for that agent
- AND the agent is excluded from CLI dispatch (may still be available via other transports)

### Requirement: Non-Interactive Execution Guarantee

The `cli.dispatch_modes` config for each agent SHALL include non-interactive flags. The adapter enforces a hard timeout on every subprocess to catch misconfigured modes.

#### Scenario: Timeout kills hung process

- GIVEN a vendor process is dispatched with a 300-second timeout
- WHEN the process does not complete within 300 seconds
- THEN the dispatcher kills the process
- AND marks the result as timed out

### Requirement: Adapter Capability Check

The `CliVendorAdapter` SHALL implement a `can_dispatch(mode)` method that verifies: (1) the CLI binary exists on PATH, (2) the requested dispatch mode exists in `cli.dispatch_modes`.

#### Scenario: Missing CLI binary detected

- GIVEN the `codex` binary is not on PATH
- WHEN the adapter's `can_dispatch("review")` is called
- THEN it returns False
- AND the dispatcher skips this agent and proceeds with others

#### Scenario: Missing dispatch mode

- GIVEN an agent's cli config has no `alternative` dispatch mode
- WHEN `can_dispatch("alternative")` is called
- THEN it returns False

### Requirement: Model Fallback on Capacity Errors

When a vendor returns a 429 / MODEL_CAPACITY_EXHAUSTED error, the adapter SHALL retry with fallback models from the agent's `model_fallbacks` list in `agents.yaml` before marking the vendor as failed.

#### Scenario: Primary model exhausted, fallback succeeds

- GIVEN an agent's configured `model_fallbacks` list is non-empty
- AND the primary model returns 429 RESOURCE_EXHAUSTED
- WHEN the adapter detects the capacity error in stderr
- THEN it retries with the first entry of `model_fallbacks` via the agent's configured `model_flag`
- AND if the fallback succeeds, the findings are used normally

#### Scenario: All models exhausted

- GIVEN both primary and all fallback models return 429
- WHEN the adapter exhausts the fallback chain
- THEN the vendor is marked as failed with error details listing all models attempted
- AND the dispatcher proceeds with other available vendors

#### Scenario: No fallbacks configured

- GIVEN an agent entry with an empty `model_fallbacks` list
- WHEN the primary model returns 429
- THEN the vendor is marked as failed immediately (no retry)

### Requirement: Configurable Model Fallback Chains

Model fallback chains SHALL be configured per-agent in `agents.yaml` via `model` (primary, null for CLI default) and `model_fallbacks` (ordered list of fallback model names) fields. The adapter SHALL NOT hardcode model names.

#### Scenario: Read fallback config from agents.yaml

- GIVEN agents.yaml declares `model` and `model_fallbacks` for `grok-local`
- WHEN the grok adapter initializes
- THEN it loads the fallback chain from the agent configuration
- AND uses these models in order when the primary model fails

### Requirement: Auth Error Surfacing

When a vendor fails due to authentication issues (expired token, missing login), the adapter SHALL surface a clear, actionable error message to the user with the vendor-specific re-login command.

The re-login command map SHALL carry an entry for every vendor in the roster. Where a vendor's re-login command has not been empirically confirmed, the adapter SHALL fall back to `<command> login` rather than omitting guidance.

#### Scenario: grok auth expired

- GIVEN grok returns a 401 UNAUTHENTICATED error
- WHEN the adapter parses the stderr
- THEN it prints a user-facing warning: "grok auth expired. Run: grok login"
- AND the vendor is marked as failed (no retry, no fallback)

#### Scenario: Codex login required

- GIVEN Codex returns a login-required error
- WHEN the adapter parses the stderr
- THEN it prints a user-facing warning: "Codex login required. Run: codex login"
- AND the vendor is marked as failed (no retry, no fallback)

#### Scenario: Vendor without a confirmed re-login command

- GIVEN a roster vendor whose re-login command is not present in the map
- WHEN an auth error is classified for that vendor
- THEN the adapter SHALL emit `<command> login` as the suggested remediation
- AND SHALL NOT emit a command referencing the retired gemini CLI

#### Scenario: Gemini auth expired

- GIVEN the retired `gemini` provider is selected for dispatch
- WHEN the adapter resolves the vendor before any auth attempt
- THEN it SHALL reject `gemini` as an unsupported provider naming the current roster
- AND no gemini auth error or `gemini login` remediation SHALL be surfaced (the gemini CLI harness is retired)

### Requirement: Review Manifest Generation

The review dispatcher SHALL produce a `reviews/review-manifest.json` file capturing dispatch metadata: which vendors were requested, which responded, timing, model used, quorum status, and error summaries for failed vendors.

#### Scenario: Manifest after mixed success

- GIVEN Codex review succeeded and grok review failed with 429
- WHEN the dispatcher completes
- THEN `reviews/review-manifest.json` contains entries for both vendors
- AND the Codex entry shows success=true with findings_count and elapsed_seconds
- AND the grok entry shows success=false with error_class="capacity_exhausted" and the models attempted

#### Scenario: Provider billing error behind a zero exit code

- GIVEN a vendor CLI that exits 0 while the provider refused the request (pi on OpenRouter HTTP 402 "Insufficient credits")
- WHEN the dispatcher fails to parse findings from stdout
- THEN it SHALL classify the raw output before reporting a format failure, yielding error_class="vendor_unavailable" for billing/credit errors
- AND it SHALL NOT attempt model fallback for that vendor (the error is account-scoped, not model-scoped)
- AND the result error SHALL carry an excerpt of the raw output, so no vendor output is silently discarded

#### Scenario: Declared CLI credential missing

- GIVEN an agent whose `cli` config declares `api_key_env` (pi declares `OPENROUTER_API_KEY`)
- WHEN reviewer discovery or `--check-vendors` runs with that variable unset
- THEN the vendor SHALL NOT be counted as available, even though the binary is on PATH

### Requirement: Autopilot Skill

The system SHALL provide an `/autopilot` skill that orchestrates the full plan-review-implement-validate-PR lifecycle as a state machine. The skill SHALL accept either a `change-id` (existing proposal) or a feature description (creates proposal first via `/parallel-plan-feature` or `/linear-plan-feature`).

#### Scenario: Invoke with existing change-id

- **WHEN** the user invokes `/autopilot test-feature`
- **THEN** the system SHALL load the proposal artifacts and begin the state machine at INIT phase

#### Scenario: Invoke with feature description

- **WHEN** the user invokes `/autopilot "add user authentication"`
- **THEN** the system SHALL delegate to `/parallel-plan-feature` (or `/linear-plan-feature` if coordinator unavailable) to create proposal artifacts
- **AND** transition to PLAN_REVIEW once artifacts exist

### Requirement: State Machine Phases

The state machine SHALL support phases: INIT, PLAN, PLAN_REVIEW, PLAN_FIX,
IMPLEMENT, IMPL_REVIEW, IMPL_FIX, VALIDATE, VAL_REVIEW (optional), VAL_FIX,
SUBMIT_PR, DONE, ESCALATE. PLAN_FIX and IMPL_FIX SHALL be recorded as
fix-steps of the surrounding review phase (observability in `phase_history`)
and SHALL NOT re-enter PLAN_REVIEW or IMPL_REVIEW as a cold multi-vendor
review of the whole artifact. The state machine SHALL persist its state to
`loop-state.json` after every state transition, enabling resumability.

#### Scenario: Plan review with fixes stays in one engine

- **GIVEN** a feature where plan review finds blocking issues
- **WHEN** the loop processes plan review
- **THEN** `converge()` SHALL apply fixes via `fix_callback` and re-review
  as compact+delta inside the same PLAN_REVIEW phase
- **AND** the outer machine SHALL NOT bounce PLAN_REVIEW → PLAN_FIX →
  PLAN_REVIEW as a second engine

#### Scenario: Normal phase progression (simple feature)

- **GIVEN** a simple feature with no review findings and no complexity checkpoints
- **WHEN** the loop runs to completion
- **THEN** phases SHALL progress: INIT -> PLAN -> PLAN_REVIEW -> IMPLEMENT -> IMPL_REVIEW -> VALIDATE -> SUBMIT_PR -> DONE

#### Scenario: Phase progression with fixes needed

- **GIVEN** a feature where plan review finds medium-severity issues
- **WHEN** the loop processes plan review
- **THEN** `converge()` SHALL apply fixes via `fix_callback` inside PLAN_REVIEW
- **AND** the outer machine SHALL NOT bounce PLAN_REVIEW -> PLAN_FIX -> PLAN_REVIEW as a second engine

#### Scenario: Complex feature with VAL_REVIEW

- **GIVEN** a feature that triggered complexity gate checkpoints (e.g., database migrations)
- **WHEN** validation passes
- **THEN** phases SHALL include VAL_REVIEW before SUBMIT_PR

#### Scenario: Resume after interruption

- **GIVEN** the loop was interrupted during IMPL_REVIEW phase at iteration 2
- **WHEN** the loop is re-invoked with the same change-id
- **THEN** the system SHALL load state from `loop-state.json` and resume from
  IMPL_REVIEW iteration 2

### Requirement: Review Convergence Loop

The convergence loop SHALL dispatch reviews to all available vendors via
`ReviewOrchestrator.dispatch_and_wait()`, merge results into the gate-time
ledger, compact before round N>1, synthesize findings via
`ConsensusSynthesizer.synthesize()`, and exit when no blocking ledger items
remain AND quorum is met. Blocking means `deterministic` open items, or
`confirmed` open items with criticality `high` or `critical`. Unconfirmed
medium items SHALL NOT block. The loop SHALL enforce a maximum iteration
cap (default 3 rounds per phase). PLAN_FIX and IMPL_FIX SHALL run as the
loop's `fix_callback`, not as an outer state machine that re-dispatches a
cold review.

#### Scenario: Multi-vendor review dispatch

- **GIVEN** 3 vendors are available (claude, codex, grok)
- **WHEN** a convergence review round begins
- **THEN** the system SHALL dispatch review requests to all 3 vendors

#### Scenario: Convergence achieved with quorum

- **GIVEN** compact leaves 0 blocking ledger items
- **AND** at least 2 vendors returned valid results
- **WHEN** the exit condition is checked
- **THEN** convergence SHALL be declared and the loop SHALL advance to the
  next phase

#### Scenario: Unconfirmed medium does not block

- **GIVEN** a single-vendor medium-severity judgment finding
- **WHEN** the exit condition is checked
- **THEN** the finding SHALL NOT block convergence
- **AND** `fix_callback` SHALL NOT receive it

#### Scenario: Convergence blocked by insufficient quorum

- **GIVEN** only 1 vendor returned valid results with 0 findings
- **WHEN** the exit condition is checked
- **THEN** convergence SHALL NOT be declared
- **AND** the system SHALL pause with reason "quorum_lost"

#### Scenario: Max iterations reached

- **GIVEN** the plan review has run 3 rounds without zero blocking items
- **WHEN** the 3rd round completes with remaining blocking items
- **THEN** the system SHALL transition to ESCALATE state

### Requirement: Finding Trend Tracking and Stall Detection

The convergence loop SHALL track **post-compact blocking** counts per round
and escalate if the count is not strictly decreasing versus the previous
round. Unconfirmed medium findings SHALL NOT block in any round.
Disagreement SHALL park rather than stall or abort.

#### Scenario: Decreasing blocking continues

- **GIVEN** round 1 has 4 blocking items and round 2 has 2
- **WHEN** trend analysis runs after round 2
- **THEN** the system SHALL NOT escalate

#### Scenario: Non-decreasing blocking stalls

- **GIVEN** round 1 has 3 blocking items and round 2 has 3
- **WHEN** trend analysis runs after round 2
- **THEN** the system SHALL escalate with reason `stalled`

#### Scenario: Decreasing trend continues (no stall)

- **GIVEN** round 1 has 10 blocking findings, round 2 has 5, and round 3 has 3
- **WHEN** trend analysis runs after round 3
- **THEN** the system SHALL NOT escalate because post-compact blocking is strictly decreasing

#### Scenario: Flat trend triggers stall

- **GIVEN** round 1 has 5 blocking findings, round 2 has 5, and round 3 has 5
- **WHEN** trend analysis runs after round 3
- **THEN** the system SHALL escalate because post-compact blocking is not strictly decreasing

#### Scenario: Unconfirmed finding in final round

- **GIVEN** a single-vendor medium-severity judgment finding in round 3 (final round)
- **WHEN** the exit condition is checked
- **THEN** the finding SHALL NOT block convergence

#### Scenario: Vendor disagreement

- **GIVEN** claude recommends "fix" and codex recommends "accept" for the same finding
- **WHEN** consensus synthesis classifies this as "disagreement"
- **THEN** the finding SHALL be parked rather than aborting the loop

### Requirement: Fix Dispatch

Fix dispatch SHALL differ by phase:

- **PLAN_FIX**: The conductor SHALL apply fixes **inline** (directly editing
  plan artifacts) since it already has full context. No CLI subprocess
  dispatch. Allowed paths SHALL be the blocking items' `file_path`s.
- **IMPL_FIX**: Fixes SHALL be dispatched to the **recorded lead vendor**
  for the package (stored in `LoopState.package_authors`), scoped to the
  intersection of the package's `write_allow` paths and the finding
  `file_path`s. Post-fix verification SHALL reject edits outside that
  intersection.
- **VAL_FIX**: Fixes SHALL be applied inline for configuration/test changes,
  or targeted to the relevant package's author for code changes.

The fix prompt SHALL forbid adding architecture and expanding scope.

#### Scenario: Plan fix applied inline

- **GIVEN** plan review found 2 confirmed-high findings in design.md
- **WHEN** fix dispatch runs
- **THEN** the conductor SHALL edit design.md directly and re-validate with
  `openspec validate`

#### Scenario: Implementation fix targeted to lead vendor

- **GIVEN** implementation review found a blocking finding in wp-api
  authored by codex
- **WHEN** fix dispatch runs
- **THEN** the system SHALL dispatch the fix to codex in alternative mode,
  scoped to the intersection of wp-api's write_allow and the finding
  `file_path`

#### Scenario: Fix scope enforcement

- **GIVEN** a fix dispatch to wp-api with write_allow of `["src/api/**"]`
- **WHEN** the fix modifies `src/frontend/app.tsx`
- **THEN** the system SHALL reject the fix as a scope violation

### Requirement: Implementation Strategy Selection

The system SHALL select an implementation strategy per work package: `alternatives` (3 independent implementations + synthesis) or `lead_review` (1 implements + others review). Selection SHALL consume structured metadata from `work-packages.yaml` (`metadata.loc_estimate`, `metadata.alternatives_count`, `metadata.package_kind`) when available, falling back to description inference.

#### Scenario: Small ambiguous package with metadata

- **GIVEN** a package with metadata `loc_estimate: 100, alternatives_count: 3, package_kind: algorithm`
- **WHEN** strategy selection runs with 3 vendors available
- **THEN** the strategy SHALL be "alternatives"

#### Scenario: Large straightforward package

- **GIVEN** a package with metadata `loc_estimate: 400, alternatives_count: 0, package_kind: crud`
- **WHEN** strategy selection runs
- **THEN** the strategy SHALL be "lead_review"

#### Scenario: Fallback when metadata absent

- **GIVEN** a package without metadata fields
- **WHEN** strategy selection runs
- **THEN** the strategy SHALL default to "lead_review"

### Requirement: Complexity Gate

The system SHALL assess feature complexity at INIT phase. Thresholds SHALL be configurable via `work-packages.yaml` defaults (`defaults.auto_loop.max_loc`, etc.) with built-in defaults (LOC > 500, packages > 4, external deps > 2). Features exceeding thresholds SHALL require `--force` or inject manual review checkpoints (including enabling VAL_REVIEW). Features touching database migrations or security-sensitive paths SHALL inject checkpoints regardless.

#### Scenario: Simple feature passes

- **GIVEN** a feature with 200 LOC, 2 packages, 0 external deps
- **WHEN** complexity gate runs
- **THEN** the gate SHALL pass without warnings and VAL_REVIEW SHALL be skipped

#### Scenario: Complex feature with checkpoints

- **GIVEN** a feature with 800 LOC and 6 packages without --force
- **WHEN** complexity gate runs
- **THEN** the gate SHALL reject with a warning listing exceeded thresholds

#### Scenario: Database migration enables VAL_REVIEW

- **GIVEN** a feature with 200 LOC but includes a database migration
- **WHEN** complexity gate runs
- **THEN** the gate SHALL pass but inject VAL_REVIEW as a checkpoint

#### Scenario: Custom thresholds from work-packages.yaml

- **GIVEN** work-packages.yaml contains `defaults.auto_loop.max_loc: 1000`
- **WHEN** complexity gate evaluates a 700 LOC feature
- **THEN** the gate SHALL pass (below custom threshold)

### Requirement: Memory and Handoff Integration

The system SHALL write coordinator episodic memory (via `remember(event_type, summary, details, tags)`) at each convergence round, storing the returned `memory_id` in `LoopState.memory_ids`. The system SHALL write handoff documents at each major state transition. At completion, the system SHALL write strategic memory summarizing vendor effectiveness and convergence patterns.

#### Scenario: Episodic memory at convergence round

- **GIVEN** a convergence round completes with 3 findings and 75% vendor agreement
- **WHEN** the round ends
- **THEN** a memory entry SHALL be written with event_type="convergence_round" and tags including the change-id and phase

#### Scenario: Handoff at phase boundary

- **GIVEN** plan review converges
- **WHEN** transitioning to IMPLEMENT
- **THEN** a handoff document SHALL be written with summary, decisions, and implementation context

#### Scenario: Strategic memory at completion

- **GIVEN** the loop completes successfully
- **WHEN** entering DONE state
- **THEN** a memory entry SHALL be written with event_type="loop_completion" including vendor effectiveness stats

### Requirement: ESCALATE Resolution Protocol

When entering ESCALATE, the system SHALL persist `previous_phase` and `escalation_reason` in `LoopState`, write a diagnostic handoff, and exit. On re-invocation, the system SHALL detect ESCALATE state, re-evaluate the escalation condition, and transition to `previous_phase` if resolved.

#### Scenario: Escalation and resume

- **GIVEN** the loop escalated during IMPL_REVIEW due to vendor disagreement
- **AND** the human manually resolved the disagreement
- **WHEN** the human re-invokes `/autopilot <change-id>`
- **THEN** the system SHALL load state, detect ESCALATE, re-run IMPL_REVIEW gate check
- **AND** transition to IMPL_REVIEW if the disagreement is resolved

#### Scenario: Escalation not yet resolved

- **GIVEN** the loop escalated and the human re-invokes without fixing the issue
- **WHEN** the system re-evaluates the escalation condition
- **THEN** the system SHALL remain in ESCALATE with updated diagnostic

### Requirement: Graceful Degradation

If coordinator unavailable, the system SHALL fall back to linear workflow. If a vendor drops mid-loop, the system SHALL continue with reduced quorum (minimum 2 for convergence). If quorum drops below 2, the system SHALL pause with reason "quorum_lost" and alert.

#### Scenario: No coordinator

- **GIVEN** coordinator health check returns unavailable
- **WHEN** `/autopilot` is invoked
- **THEN** the system SHALL emit a warning and delegate to sequential skill invocation

#### Scenario: Vendor drops mid-loop

- **GIVEN** 3 vendors at PLAN_REVIEW but only 2 at IMPL_REVIEW
- **WHEN** the convergence loop dispatches reviews
- **THEN** the system SHALL continue with 2-vendor quorum and log a warning

### Requirement: Convergence State Schema

The convergence state SHALL conform to `convergence-state.schema.json` including: current_phase, iteration, max_iterations, findings_trend, blocking_findings, vendor_availability, packages_status, package_authors, implementation_strategy, memory_ids, handoff_ids, timestamps, previous_phase, escalation_reason, and error.

#### Scenario: State validates

- **GIVEN** a loop-state.json file produced by the state machine
- **WHEN** validated against convergence-state.schema.json
- **THEN** validation SHALL pass

### Requirement: Session Log Artifact

The system SHALL provide a `session-log.md` artifact that captures a structured summary of agent decisions at each workflow phase boundary for each OpenSpec change. The artifact is a **living document** — each phase appends a dated, agent-attributed section rather than generating the file once at cleanup. The artifact SHALL focus on decision rationale, trade-offs, alternatives considered, and key discussion points — not on replicating code diffs already stored in git.

#### Scenario: Session log appended at each workflow phase
- **WHEN** any workflow skill (`/plan-feature`, `/iterate-on-plan`, `/implement-feature`, `/iterate-on-implementation`, `/validate-feature`, `/cleanup-feature`) completes its substantive work
- **THEN** the skill SHALL append a phase entry to `openspec/changes/<change-id>/session-log.md`
- **AND** the entry SHALL identify the phase name, date, agent type, and session ID (if available; omit or write "N/A" when the runtime does not expose a session identifier)
- **AND** the entry SHALL contain: Decisions, Alternatives Considered, Trade-offs, Open Questions, and Context sections

#### Scenario: Session log created on first phase
- **WHEN** the first workflow skill runs for a change and no `session-log.md` exists
- **THEN** the skill SHALL create the file with a header (`# Session Log: <change-id>` and a brief description)
- **AND** SHALL create the parent directory (`openspec/changes/<change-id>/`) if it does not exist
- **AND** append the first phase entry

#### Scenario: Session log appended on subsequent phases
- **WHEN** a workflow skill runs and `session-log.md` already exists
- **THEN** the skill SHALL append a new phase entry separated by a horizontal rule (`---`)
- **AND** SHALL NOT modify or overwrite previous phase entries

#### Scenario: Parallel agents contributing to same change
- **WHEN** multiple agent sessions contribute to the same change (e.g., parallel implementation)
- **THEN** each agent SHALL append its own phase entry in its own worktree branch
- **AND** session-log.md merge conflicts SHALL be resolved during the integration merge step (append-only files merge cleanly in most cases; manual resolution uses chronological ordering by phase entry date)

#### Scenario: No decisions to record
- **WHEN** a phase completes but the agent made no significant decisions (e.g., validation passed cleanly)
- **THEN** the phase entry SHALL still be appended with a Context section noting the outcome
- **AND** the Decisions section MAY state "No significant decisions required"
- **AND** the Alternatives Considered, Trade-offs, and Open Questions sections MAY be omitted

#### Scenario: Session log is optional for archival
- **WHEN** a change is archived without a `session-log.md` (e.g., change abandoned mid-workflow, or pre-existing change from before this feature)
- **THEN** OpenSpec validation SHALL NOT report an error
- **AND** the change SHALL be considered complete

### Requirement: Session Log Content Structure

Each phase entry in `session-log.md` SHALL follow this structure:

- **Phase header**: Phase name, date (YYYY-MM-DD), agent type, and session ID (if available)
- **Decisions**: Numbered list of significant decisions with brief rationale
- **Alternatives Considered**: Alternatives discussed and why they were rejected
- **Trade-offs**: Explicit trade-offs accepted
- **Open Questions**: Unresolved questions as checklist items
- **Context**: 2-3 sentences describing the phase goal and outcome

#### Scenario: Content focuses on rationale not code
- **WHEN** a phase entry is written
- **THEN** it SHALL NOT include raw code blocks, full file contents, or diff output
- **AND** it SHALL reference files by path when relevant context requires it
- **AND** it SHALL focus on the reasoning behind decisions, not the mechanical steps taken

#### Scenario: Content is concise per phase
- **WHEN** a phase entry is written after a long session
- **THEN** the entry SHALL be a summarized distillation, not a full transcript
- **AND** each phase entry SHALL NOT exceed 80 lines
- **AND** the total session-log.md SHALL NOT exceed 500 lines unless the agent documents a rationale for exceeding the limit in the entry itself

#### Scenario: Template consistency across skills
- **WHEN** multiple workflow skills include session-log steps
- **THEN** all skills SHALL use identical section names (Decisions, Alternatives Considered, Trade-offs, Open Questions, Context)
- **AND** skill-specific guidance (e.g., "focus on architecture decisions" for plan-feature) MAY vary in the SKILL.md instructions
- **AND** the rendered output structure SHALL be identical across all skills

### Requirement: Session Log Sanitization

All session log content SHALL be sanitized before being committed to git to prevent accidental exposure of secrets or sensitive information.

#### Scenario: Secrets detected and redacted
- **WHEN** the session log content contains patterns matching known secret formats (API keys, tokens, passwords, connection strings, private keys, AWS credentials, environment variable values)
- **THEN** the sanitization script SHALL replace each detected secret with `[REDACTED:<type>]` (e.g., `[REDACTED:api-key]`, `[REDACTED:password]`)
- **AND** SHALL log a warning indicating the number and types of redactions performed

#### Scenario: High-entropy strings detected
- **WHEN** the session log content contains strings with high Shannon entropy (>4.5 bits/char) that are longer than 20 characters and not obviously code identifiers
- **THEN** the sanitization script SHALL flag them for review
- **AND** SHALL redact them by default with `[REDACTED:high-entropy]`

#### Scenario: Environment-specific paths redacted
- **WHEN** the session log contains user home directory paths, absolute system paths, or hostnames that could reveal infrastructure details
- **THEN** the sanitization script SHALL normalize them (e.g., `/home/user/...` → `~/.../`, hostnames → `[HOST]`)

#### Scenario: Sanitization script exit codes
- **WHEN** the sanitization script runs
- **THEN** it SHALL exit 0 if no secrets were found or all were successfully redacted
- **AND** it SHALL exit 1 if sanitization encountered an error that could allow secrets through
- **AND** the workflow SHALL abort committing the session log if the script exits non-zero

#### Scenario: No false positives on common patterns
- **WHEN** the session log contains UUIDs, git SHAs, OpenSpec change-ids, or file paths
- **THEN** these SHALL NOT be redacted as they are common development identifiers

### Requirement: Session Log Extraction

The system SHALL use **direct agent authorship** at phase boundaries as the primary session log generation mechanism. This replaces the previous 3-tier extraction strategy. The following legacy scenarios are RETIRED: "Claude Code session extraction" (Tier 1 transcript parsing), "Handoff documents as fallback source" (Tier 2 handoff compilation), and "Manual session log" (Tier 3 agent prompt). Direct agent authorship subsumes all three — the agent writes from its context window at each phase boundary.

#### Scenario: Agent writes phase entry directly
- **WHEN** a workflow skill reaches its session-log step
- **THEN** the agent SHALL write the phase entry from its current context window
- **AND** SHALL NOT rely on external transcript parsing or handoff document compilation

#### Scenario: Phase entry template embedded in skill
- **WHEN** a workflow skill includes a session-log step
- **THEN** the SKILL.md SHALL contain the phase entry template with clear guidance on what to capture for that specific phase
- **AND** the template SHALL use the same section names as defined in Session Log Content Structure

### Requirement: Cleanup Skill Session Log Integration

The cleanup skill SHALL append its own phase entry and ensure session-log.md is included in the archive, replacing the previous extraction-based approach.

#### Scenario: Cleanup appends final phase entry
- **WHEN** `/cleanup-feature <change-id>` reaches the session-log step
- **THEN** it SHALL append a Cleanup phase entry covering merge strategy and task migration decisions
- **AND** SHALL run sanitization on the complete session-log.md
- **AND** SHALL include the sanitized file in the archive commit

#### Scenario: Cleanup without prior session-log
- **WHEN** `/cleanup-feature <change-id>` runs and no `session-log.md` exists from prior phases
- **THEN** it SHALL create the file with the header and append a Cleanup phase entry
- **AND** the entry SHALL summarize the change from the agent's available context

#### Scenario: Session log generation failure does not block cleanup
- **WHEN** session log append or sanitization fails
- **THEN** the cleanup skill SHALL log a warning
- **AND** SHALL proceed with archive without the session log
- **AND** SHALL NOT retry or block the cleanup workflow

### Requirement: Sanitize-Then-Verify Flow

After every session-log append, the workflow SHALL run sanitization and agent verification to catch both secret leaks and over-redaction.

#### Scenario: Sanitization runs after every append
- **WHEN** an agent appends a phase entry to session-log.md or a merge-log entry
- **THEN** the skill SHALL run `sanitize_session_log.py` on the file (in-place: same path for input and output)
- **AND** the agent SHALL read the sanitized output and verify: (1) all phase entry sections are present and non-empty or intentionally omitted, (2) no `[REDACTED:*]` markers appear in narrative prose where the original content contained no secrets, (3) the markdown structure is intact

#### Scenario: Over-redaction detected
- **WHEN** the agent reads the sanitized output and finds meaningful content was incorrectly redacted (e.g., a technical term flagged as high-entropy)
- **THEN** the agent SHALL rewrite the affected section to convey the same information without including the triggering pattern
- **AND** SHALL re-run sanitization on the corrected content
- **AND** SHALL make at most one rewrite attempt; if sanitization still flags the rewrite, the skill SHALL proceed without the session log for that phase

#### Scenario: Sanitization failure on any skill
- **WHEN** `sanitize_session_log.py` exits non-zero during any workflow skill (not just cleanup)
- **THEN** the skill SHALL NOT commit the session-log.md
- **AND** SHALL log a warning and proceed without the session log for that phase
- **AND** SHALL NOT block the workflow

### Requirement: Merge Log Artifact

The `/merge-pull-requests` skill SHALL produce a dated merge log capturing
plan-level reasoning (merge order, kind overrides, runtime edges, remediations,
compact/resume), user decisions, and observations.

#### Scenario: Merge log written to dated file
- **WHEN** `/merge-pull-requests` completes a merge session
- **THEN** it SHALL write to `docs/merge-logs/YYYY-MM-DD.md` (using the current date)
- **AND** the entry SHALL contain: session timestamp (HH:MM), agent type, plan revision identity, PR table (PR number, origin, kind, action, rationale), iterate remediations run, vendor review / disagreement outcomes, user decisions, and observations

#### Scenario: Merge log directory auto-creation
- **WHEN** `/merge-pull-requests` attempts to write the merge log and `docs/merge-logs/` does not exist
- **THEN** the skill SHALL create the directory before writing
- **AND** the repository SHALL contain `docs/merge-logs/.gitkeep` to ensure directory persistence after initial setup

#### Scenario: Multiple merge sessions on same day
- **WHEN** multiple merge sessions occur on the same day
- **THEN** each session SHALL append to the existing day's file separated by a horizontal rule
- **AND** each entry SHALL include its own session timestamp

#### Scenario: Merge log captures cross-PR reasoning
- **WHEN** merge plan decisions span multiple PRs
- **THEN** the merge log SHALL capture the reasoning that connects them (order, runtime edges, cheap-path vs remediate)
- **AND** SHALL record user steering decisions (kind overrides, deferrals, close-obsolete)

#### Scenario: Merge log captures vendor review findings
- **WHEN** vendor reviews were dispatched during iterate remediations or residual merge-time review
- **THEN** the merge log SHALL summarize confirmed findings, unconfirmed findings, disagreements, and blocking issues per PR

#### Scenario: Vendor review incomplete or timed out
- **WHEN** vendor reviews were dispatched but one or more vendors did not respond or timed out
- **THEN** the merge log SHALL note which vendors responded and which timed out
- **AND** SHALL record findings from responding vendors only

#### Scenario: PR comments for contributor visibility
- **WHEN** a PR is closed or skipped during the pass
- **THEN** the skill SHALL still post a brief PR comment explaining the action
- **AND** the detailed rationale SHALL be in the merge log, not duplicated in the PR comment

#### Scenario: Merge log sanitization
- **WHEN** a merge-log entry is written
- **THEN** the skill SHALL run `sanitize_session_log.py` on the file before committing
- **AND** the agent SHALL verify the sanitized output using the same criteria as session-log verification

### Requirement: Phase Names for Session Log Entries

Each workflow skill SHALL use a consistent phase name when appending to session-log.md.

#### Scenario: Phase name mapping
- **WHEN** a workflow skill appends a session-log entry
- **THEN** it SHALL use the following phase names:
  - `/plan-feature` → `Plan`
  - `/iterate-on-plan` → `Plan Iteration <N>`
  - `/implement-feature` → `Implementation`
  - `/iterate-on-implementation` → `Implementation Iteration <N>`
  - `/validate-feature` → `Validation`
  - `/cleanup-feature` → `Cleanup`
  - `/merge-pull-requests` → (uses merge-log, not session-log)

#### Scenario: Iteration number auto-increment
- **WHEN** a skill uses an iteration phase name (`Plan Iteration <N>` or `Implementation Iteration <N>`)
- **THEN** it SHALL determine N by counting existing `## Phase: <exact-prefix>` headers in session-log.md (e.g., count `## Phase: Plan Iteration` headers for Plan Iteration, count `## Phase: Implementation Iteration` headers for Implementation Iteration — each prefix counted independently) and adding 1
- **AND** if no prior iteration entries exist for that prefix, N SHALL be 1
- **AND** iteration numbering SHALL be scoped to the change-id (not per-agent or per-branch)

### Requirement: Session Log Committed with Phase Artifacts

Session log updates SHALL be committed alongside other phase artifacts, not in separate commits.

#### Scenario: Skills that commit artifacts
- **WHEN** a skill already commits artifacts (plan-feature, implement-feature, cleanup-feature, iterate-on-plan, iterate-on-implementation)
- **THEN** the session-log.md SHALL be included in the same commit via `git add`
- **AND** SHALL NOT require a separate commit

#### Scenario: Skills that don't normally commit
- **WHEN** a skill does not normally commit artifacts but updates session-log.md (validate-feature)
- **THEN** the skill SHALL commit the session-log.md update as a small dedicated commit
- **AND** SHALL push to the feature branch

### Requirement: Bug-scrub parallel collector execution

Bug-scrub SHALL support a `--parallel` CLI flag that runs all selected collectors concurrently using `concurrent.futures.ThreadPoolExecutor`. When `--parallel` is set, bug-scrub SHALL accept `--max-workers <N>` to limit concurrency (default: number of selected sources, max 8). Parallel collector execution SHALL produce results in the same order as the source list (deterministic output). If any collector raises an exception during parallel execution, bug-scrub SHALL record a `SourceResult` with `status="error"` and continue collecting from remaining sources. Parallel mode SHALL produce reports with identical findings, ordering, and source statuses as sequential mode (transient fields `timestamp` and `duration_ms` are excluded from equivalence).

#### Scenario: parallel flag runs collectors concurrently
- GIVEN bug-scrub is invoked with `--parallel`
- WHEN the collection phase executes
- THEN all selected collectors run via ThreadPoolExecutor
- AND results are collected in submission order

#### Scenario: max-workers limits concurrency
- GIVEN bug-scrub is invoked with `--parallel --max-workers 4` and 8 sources selected
- WHEN collectors execute
- THEN at most 4 collectors run concurrently

#### Scenario: failed collector does not abort others
- GIVEN the mypy collector raises an exception during parallel execution
- WHEN all futures resolve
- THEN a SourceResult(source="mypy", status="error") is included in results
- AND all other collectors complete normally

#### Scenario: collector exceeds timeout
- GIVEN a collector exceeds the per-collector timeout (default 300s)
- WHEN parallel mode is active
- THEN the collector returns SourceResult(status="error") with a timeout message
- AND remaining collectors continue

#### Scenario: normalized equivalence between modes
- GIVEN a project with known findings
- WHEN bug-scrub runs sequentially and then with `--parallel`
- THEN both runs produce identical findings, ordering, and source statuses
- AND transient fields (timestamp, duration_ms) are excluded from comparison

### Requirement: Fix-scrub parallel auto-fix and verification

Fix-scrub SHALL support a `--parallel` CLI flag that runs auto-fix groups and verification checks concurrently. Parallel auto-fix execution SHALL only process file groups with non-overlapping `file_path` sets concurrently. Fix-scrub `plan_fixes()` SHALL assert non-overlap of file paths across auto-fix groups when parallel mode is requested. Parallel verification SHALL run pytest, mypy, ruff, and openspec concurrently using `concurrent.futures.ThreadPoolExecutor`. Parallel verification SHALL collect all results before reporting (no fail-fast). The `verify_parallel()` function SHALL accept the same `original_failures: dict[str, set[str]] | None` parameter as the existing `verify()` function to preserve regression-delta behavior.

#### Scenario: parallel auto-fix on non-overlapping groups
- GIVEN fix-scrub is invoked with `--parallel`
- AND auto-fix groups have non-overlapping file paths
- WHEN auto-fix executes
- THEN non-overlapping groups run concurrently via ThreadPoolExecutor

#### Scenario: overlapping groups prevented
- GIVEN a FixPlan has two auto_groups with overlapping file_paths
- WHEN parallel mode validates the plan
- THEN an AssertionError is raised with a descriptive message

#### Scenario: parallel verification runs all checks concurrently
- GIVEN fix-scrub runs with `--parallel`
- WHEN the verification phase executes
- THEN pytest, mypy, ruff, and openspec run as concurrent futures
- AND all results are collected before the VerificationResult is assembled

#### Scenario: failed check does not abort others
- GIVEN pytest fails during parallel verification
- WHEN all checks complete
- THEN the VerificationResult includes results from all 4 tools

#### Scenario: parallel verify preserves regression detection
- GIVEN fix-scrub runs with `--parallel` and original_failures provided
- WHEN a tool reports new failures not in original_failures
- THEN those are included in VerificationResult.regressions

### Requirement: Multi-vendor agent dispatch for fix-scrub

Fix-scrub SHALL support a `--vendors` CLI flag accepting a comma-separated list of vendor names for agent-tier dispatch. When `--vendors` is set, fix-scrub SHALL assign each file-group prompt to exactly one vendor using round-robin distribution, maintaining exclusive file ownership. Multi-vendor dispatch SHALL generate vendor-specific prompt files (`agent-fix-prompts-<vendor>.json`) for SKILL.md consumption. Vendor discovery SHALL use `ReviewOrchestrator.from_coordinator()` with fallback to `from_agents_yaml()`. If a specified vendor is unavailable, fix-scrub SHALL skip it and redistribute its file-groups to remaining vendors with a warning.

#### Scenario: vendors flag routes to specified vendors
- GIVEN fix-scrub is invoked with `--vendors claude,codex`
- WHEN agent-tier prompts are generated for 4 file-groups
- THEN file-groups are assigned round-robin: claude gets groups 0,2 and codex gets groups 1,3

#### Scenario: exclusive file ownership maintained
- GIVEN fix-scrub is invoked with `--vendors claude,codex`
- WHEN vendor routing executes
- THEN each file-group is assigned to exactly one vendor
- AND no file path appears in more than one vendor's prompt file

#### Scenario: unavailable vendor redistributed
- GIVEN codex is unavailable and `--vendors claude,codex` is set
- WHEN vendor routing executes
- THEN all file-groups are assigned to claude
- AND a warning is emitted about codex being unavailable

#### Scenario: per-vendor prompt files created
- GIVEN prompts routed to claude and codex
- WHEN prompt files are written
- THEN `agent-fix-prompts-claude.json` and `agent-fix-prompts-codex.json` are created

### Requirement: Backward compatibility for scrub skills

Without `--parallel`, both skills SHALL behave identically to their current sequential implementation. Without `--vendors`, fix-scrub SHALL generate a single `agent-fix-prompts.json` as it does today. All existing CLI flags and their defaults SHALL remain unchanged. `--parallel` and `--vendors` SHALL be orthogonal — they can be used independently or together.

#### Scenario: default mode is sequential
- GIVEN bug-scrub is invoked without `--parallel`
- WHEN collection executes
- THEN collectors run sequentially in a for-loop (existing behavior)

#### Scenario: default mode is single-vendor
- GIVEN fix-scrub is invoked without `--vendors`
- WHEN agent prompts are generated
- THEN a single `agent-fix-prompts.json` file is written

#### Scenario: existing flags preserved
- GIVEN bug-scrub is invoked with `--source pytest,ruff --severity medium`
- WHEN the command executes
- THEN behavior is identical to current implementation

#### Scenario: parallel and vendors used together
- GIVEN fix-scrub is invoked with `--parallel --vendors claude,codex`
- WHEN execution runs
- THEN parallel auto-fixes execute concurrently
- AND agent prompts are routed to specified vendors per file-group

### Requirement: SDK Vendor Dispatch Adapter

The system SHALL provide a `SdkVendorAdapter` that can dispatch review prompts to vendor APIs (Anthropic, OpenAI, Google) via their Python SDKs when the vendor's CLI is not installed.

- The `SdkVendorAdapter` SHALL implement the same `dispatch()` → `ReviewResult` interface as `CliVendorAdapter`.
- The `SdkVendorAdapter` SHALL only support the `review` dispatch mode (read-only). It SHALL NOT support `alternative` mode (write access).
- The `SdkVendorAdapter` SHALL lazy-import vendor SDK packages to avoid import errors when SDKs are not installed.

#### Scenario: SDK dispatch to Anthropic API

- GIVEN the `claude` CLI is not installed
- AND an API key is resolvable for Anthropic (via OpenBao or `ANTHROPIC_API_KEY` env var)
- WHEN the dispatcher selects reviewers
- THEN it creates a `SdkVendorAdapter` for `claude-remote`
- AND dispatches the review prompt via `anthropic.Anthropic().messages.create()`
- AND parses the JSON findings from the response

#### Scenario: SDK dispatch with model fallback

- GIVEN SDK dispatch to the primary model returns a 429 (rate limit) error
- WHEN the adapter retries with the next model in `model_fallbacks`
- THEN it succeeds with the fallback model
- AND `ReviewResult.models_attempted` contains both model names

#### Scenario: SDK package not installed

- GIVEN `openai` package is not installed in the Python environment
- WHEN `SdkVendorAdapter.can_dispatch("review")` is called for an OpenAI adapter
- THEN it returns False
- AND the vendor is skipped without error

### Requirement: Three-Tier Dispatch Selection

The `ReviewOrchestrator` SHALL select reviewers using a three-tier waterfall, evaluated per vendor:

1. **Tier 1 (Local CLI)**: If the vendor's CLI binary is installed on PATH, use `CliVendorAdapter` with the `*-local` agent config.
2. **Tier 2 (SDK/API)**: If the CLI is not installed but the vendor's Python SDK is importable AND an API key is resolvable, use `SdkVendorAdapter` with the `*-remote` agent config.
3. **Tier 3 (Skip)**: If neither CLI nor SDK dispatch is available, skip this vendor silently.

- The dispatcher SHALL select at most one reviewer per vendor type (no double dispatch).
- The dispatcher SHALL log which tier was selected for each vendor.

#### Scenario: Mixed CLI and SDK dispatch

- GIVEN `claude` CLI is installed but `codex` CLI is not
- AND an OpenAI API key is resolvable for `codex-remote`
- WHEN the dispatcher selects reviewers
- THEN it selects `claude-local` via CLI (Tier 1) and `codex-remote` via SDK (Tier 2)
- AND dispatches to both vendors

#### Scenario: No vendors available

- GIVEN no vendor CLIs are installed AND no API keys are resolvable
- WHEN the dispatcher selects reviewers
- THEN it returns an empty list
- AND logs a warning

#### Scenario: CLI always preferred over SDK for same vendor

- GIVEN `claude` CLI is installed AND Anthropic API key is resolvable
- WHEN the dispatcher selects reviewers for Anthropic/Claude
- THEN it selects `claude-local` via CLI (Tier 1)
- AND does NOT also dispatch via SDK

### Requirement: API Key Resolution via OpenBao

API keys for SDK dispatch SHALL be resolved securely at runtime. Keys SHALL NOT be stored in `agents.yaml`, git history, or any committed file.

- The `ApiKeyResolver` SHALL attempt OpenBao resolution first using the agent's `openbao_role_id`.
- If OpenBao is unavailable (no `OPENBAO_ADDR` set), the resolver SHALL fall back to the environment variable specified in `sdk.api_key_env`.
- If neither source provides a key, the resolver SHALL return `None` and the vendor SHALL be skipped.
- Resolved keys SHALL be cached for the lifetime of the resolver instance to avoid repeated vault lookups within a single dispatch cycle.

#### Scenario: API key resolved from OpenBao

- GIVEN `OPENBAO_ADDR` is set and the vault contains a secret for `openbao_role_id: claude-code-web`
- WHEN the resolver attempts to resolve the Anthropic API key
- THEN it reads the secret from OpenBao and returns the API key

#### Scenario: API key fallback to environment variable

- GIVEN `OPENBAO_ADDR` is not set
- AND `ANTHROPIC_API_KEY` environment variable is set
- WHEN the resolver attempts to resolve the Anthropic API key
- THEN it returns the value of `ANTHROPIC_API_KEY`

#### Scenario: No API key available

- GIVEN `OPENBAO_ADDR` is not set AND `ANTHROPIC_API_KEY` is not set
- WHEN the resolver attempts to resolve the Anthropic API key
- THEN it returns None
- AND the dispatcher skips the Anthropic vendor

### Requirement: SDK Configuration in agents.yaml

Each agent entry in `agents.yaml` SHALL support an optional `sdk` section specifying: `package` (Python SDK package name), `method` (API method to call), `model` (primary model), `model_fallbacks` (ordered fallback list), `api_key_env` (environment variable name for fallback key resolution), and `max_tokens` (maximum response tokens).

- Agents without an `sdk` section SHALL be excluded from SDK dispatch.
- The `get_dispatch_configs()` function SHALL include `sdk` configuration in its output when present.

#### Scenario: Agent with SDK config

- GIVEN agents.yaml contains a `sdk` section for `codex-remote` with `package: openai` and `model: gpt-5.4`
- WHEN `get_dispatch_configs()` is called
- THEN the output includes the `sdk` configuration for `codex-remote`

#### Scenario: Agent without SDK config

- GIVEN agents.yaml does not contain a `sdk` section for `codex-local`
- WHEN `get_dispatch_configs()` is called
- THEN the output for `codex-local` has `sdk: null`

### Requirement: Universal Planning Artifact Generation

The `/plan-feature` skill SHALL generate contracts and work-packages for ALL execution tiers, not only for `local-parallel` and `coordinated` tiers.

#### Scenario: Sequential-tier plan generates contracts
- **WHEN** `/plan-feature` runs at sequential tier
- **THEN** it SHALL generate contracts in `contracts/` using the same directory structure and file format as parallel tiers
- **AND** include only contract sub-types applicable to the feature (OpenAPI if API endpoints exist, DB schema if migrations exist, event schemas if events exist)
- **AND** if no contract sub-types are applicable, create `contracts/README.md` documenting that no machine-readable contracts apply to this feature

#### Scenario: Sequential-tier plan generates work-packages
- **WHEN** `/plan-feature` runs at sequential tier
- **THEN** it SHALL generate a `work-packages.yaml` containing a single `wp-main` package
- **AND** `wp-main` SHALL have `write_allow: ["**"]` covering the full feature scope
- **AND** `wp-main` SHALL have no dependencies (root package)
- **AND** the work-packages file SHALL conform to `openspec/schemas/work-packages.schema.json`

#### Scenario: No applicable contract sub-types
- **WHEN** a feature has no API endpoints, no database changes, and no events
- **THEN** `/plan-feature` SHALL create a `contracts/` directory containing only a `README.md` stub
- **AND** the README SHALL state which contract sub-types were evaluated and why none apply
- **AND** consuming skills SHALL treat a `contracts/` directory with only `README.md` as "no contracts applicable"

#### Scenario: Commit message reflects universal artifacts
- **WHEN** `/plan-feature` commits planning artifacts at any tier
- **THEN** the commit message SHALL always include "contracts, work-packages" regardless of tier

### Requirement: Implementation Contract Consumption

The `/implement-feature` skill SHALL consume contracts as input constraints at ALL execution tiers.

#### Scenario: Sequential-tier implementation uses contracts
- **WHEN** `/implement-feature` runs at sequential tier with contracts present
- **THEN** it SHALL read contracts to validate interface conformance during implementation
- **AND** the Requirement Traceability Matrix SHALL map requirements to contract refs
- **AND** failing tests SHALL assert against contracted schemas where applicable

#### Scenario: Partial contracts directory
- **WHEN** `/implement-feature` runs against a change where `contracts/` exists but contains only some sub-types (e.g., OpenAPI but no DB schema)
- **THEN** it SHALL validate against the contract sub-types that are present
- **AND** skip validation for absent sub-types without error
- **AND** the RTM SHALL use `---` for contract refs where no applicable contract exists

#### Scenario: Contract-less legacy implementation
- **WHEN** `/implement-feature` runs against a change that predates universal artifacts (no `contracts/` directory)
- **THEN** it SHALL proceed without contract validation
- **AND** log a warning that contract-based validation was skipped

#### Scenario: Malformed contract file
- **WHEN** a contract file exists but cannot be parsed (invalid YAML/JSON)
- **THEN** `/implement-feature` SHALL log an error identifying the malformed file
- **AND** skip validation for that contract sub-type
- **AND** proceed with implementation (do not block on parse failures)

### Requirement: Review Fallback Without Work-Packages

The `/parallel-review-implementation` skill SHALL support reviewing changes when `work-packages.yaml` is missing.

#### Scenario: Whole-branch review fallback
- **WHEN** `/parallel-review-implementation` is invoked for a change without `work-packages.yaml`
- **THEN** it SHALL treat the entire branch diff as a single review unit
- **AND** dispatch vendors with the full diff as context
- **AND** use `package_id: "whole-branch"` in findings output
- **AND** skip scope verification since no package scopes are defined
- **AND** skip contract compliance review if `contracts/` is also missing or contains only `README.md`

#### Scenario: Whole-branch review with contracts present
- **WHEN** `/parallel-review-implementation` is invoked without `work-packages.yaml` but with `contracts/` containing machine-readable artifacts
- **THEN** it SHALL include contract artifacts in the review context
- **AND** perform contract compliance review against the full diff

#### Scenario: Review with work-packages present
- **WHEN** `/parallel-review-implementation` is invoked for a change with `work-packages.yaml`
- **THEN** it SHALL use per-package scoped review as currently implemented
- **AND** behavior SHALL be unchanged from existing implementation

#### Scenario: Malformed work-packages file
- **WHEN** `work-packages.yaml` exists but cannot be parsed
- **THEN** the skill SHALL fall back to whole-branch review mode
- **AND** log a warning about the malformed file

### Requirement: Merge-Time Review Resilience

When `/merge-pull-requests` still dispatches PR-diff vendor review (nodes
without a current iterate consensus artifact), that dispatch SHALL handle PRs
regardless of whether planning artifacts exist. Nodes that completed iterate
with a consensus artifact whose HEAD matches the live PR head SHALL skip this
PR-diff dispatch; iterate's `/parallel-review-*` output is the review of record
for those nodes.

#### Scenario: Vendor review for PR with universal artifacts
- **WHEN** a PR has contracts and work-packages in its change directory and merge-time PR-diff review runs
- **THEN** vendor review SHALL include contract and scope information in the review prompt

#### Scenario: Vendor review for PR without planning artifacts
- **WHEN** a PR lacks contracts or work-packages (legacy, external contribution, non-OpenSpec) and merge-time PR-diff review runs
- **THEN** vendor review SHALL proceed using only the PR diff as context
- **AND** the review SHALL NOT fail or skip due to missing artifacts

#### Scenario: Iterate consensus is the review of record
- **WHEN** a node completed iterate with a consensus artifact matching the live PR head
- **THEN** merge-time PR-diff vendor review SHALL be skipped
- **AND** the merge log SHALL cite the iterate consensus path instead

### Requirement: Updated Tier Documentation

The tier table in `CLAUDE.md` SHALL accurately reflect the universal artifact generation.

#### Scenario: CLAUDE.md tier table update
- **WHEN** the tier table is rendered
- **THEN** the sequential tier's "Planning Artifacts" column SHALL read "Tasks.md + contracts + work-packages (single package)"
- **AND** the table SHALL note that contracts and work-packages are generated at all tiers

### Requirement: Rework Report Artifact

The workflow SHALL produce a machine-readable `rework-report.json` artifact during validation whenever scenario-based validation is executed.

The artifact SHALL include:
- failed scenario IDs
- scenario visibility (`public` or `holdout`)
- implicated requirement refs
- implicated interfaces or contracts
- likely owners or work packages
- recommended next action (`iterate`, `revise-spec`, `defer`, `block-cleanup`)

#### Scenario: Validation produces rework report
Given validation runs scenario-based checks and one or more scenarios fail
When validation completes
Then `rework-report.json` is written in the change directory with the failing scenarios and routing metadata

#### Scenario: Iterate consumes rework report
Given `rework-report.json` exists with recommended action `iterate`
When `/iterate-on-implementation` runs
Then it uses that artifact as the primary input for prioritizing fixes

#### Scenario: Holdout failure blocks cleanup
Given `rework-report.json` includes a failed holdout scenario with recommended action `block-cleanup`
When `/cleanup-feature` evaluates merge readiness
Then cleanup stops and reports the holdout failure as a blocking issue

#### Scenario: All scenarios pass produces empty rework report
Given validation runs scenario-based checks and all scenarios pass
When validation completes
Then `rework-report.json` is written with an empty failures list and recommended action `none`

### Requirement: Process Analysis Artifact

The workflow SHALL support optional `process-analysis.md` and `process-analysis.json` artifacts summarizing convergence behavior for a change.

The process-analysis artifact SHALL report at minimum:
- validation loops taken
- repeated findings or flaky scenarios
- time to first passing validation
- requirement or file churn
- deferred vs resolved finding counts

#### Scenario: Process analysis summarizes convergence
Given a change has gone through implementation, validation, and at least one rework loop
When process analysis is generated
Then it summarizes loops, churn, and outcome counts in machine-readable and markdown forms

#### Scenario: Process analysis tolerates missing optional artifacts
Given a change has validation-report and session-log but no impl-findings
When process analysis is generated
Then it still produces output and marks the missing artifact as absent rather than failing

#### Scenario: Archive mining can consume process analysis
Given `process-analysis.json` exists for an archived change
When archive mining runs
Then the process-analysis data is normalized into the archive index

### Requirement: Visibility-Aware Workflow Gates

The workflow SHALL enforce scenario visibility at phase boundaries.

`/implement-feature` and `/iterate-on-implementation` SHALL run public scenarios as soft gates when scenario packs exist. `/validate-feature`, `/cleanup-feature`, and merge-time validation SHALL be able to run holdout scenarios, with holdout failures treated as hard-gate evidence unless explicitly downgraded by policy.

#### Scenario: Implement feature runs public scenarios only
Given a change with public and holdout scenario packs
When `/implement-feature` executes validation-aware checks
Then only public scenarios are run in that phase

#### Scenario: Validate feature distinguishes public and holdout outcomes
Given both public and holdout scenarios are available
When `/validate-feature` runs
Then the validation artifacts report separate results for public and holdout scenarios

#### Scenario: Merge gate treats holdout failure as blocking
Given merge-time validation includes a failed holdout scenario
When `/merge-pull-requests` evaluates the PR
Then it blocks merge until the rework artifact no longer indicates a blocking holdout failure

### Requirement: Interactive Discovery Phase

The `/plan-feature` skill SHALL present discovered context and ask 2-5 clarifying questions (5-8 in `--explore` mode) using AskUserQuestion after gathering codebase context and BEFORE generating any proposal artifacts.

#### Scenario: Discovery questions after context exploration
- **WHEN** the plan-feature skill completes context exploration (Step 2)
- **THEN** the skill SHALL present a structured summary of related specs, code, conflicts, and constraints
- **AND** ask MIN_QUESTIONS to MAX_QUESTIONS clarifying questions across scope, trade-offs, constraints, decisions, and success criteria categories
- **AND** STOP and wait for user responses before proceeding to artifact generation

#### Scenario: Questions reference specific discoveries
- **WHEN** generating discovery questions
- **THEN** each question MUST reference at least one specific discovery from the context exploration
- **AND** questions about scope, trade-offs, or decisions SHALL use AskUserQuestion with preset options
- **AND** questions about constraints or success criteria SHALL use open-ended AskUserQuestion

#### Scenario: AskUserQuestion unavailable
- **WHEN** AskUserQuestion is not available in the current runtime
- **THEN** the skill SHALL present questions as a numbered list in regular output
- **AND** instruct the user to respond inline

### Requirement: Mandatory Approaches Considered

The `/plan-feature` skill SHALL generate 2-3 distinct approaches (3-5 in `--explore` mode) in the proposal's "Approaches Considered" section, each with description, pros, cons, and effort estimate.

#### Scenario: Proposal includes approaches
- **WHEN** the skill generates proposal.md
- **THEN** the proposal MUST include an "Approaches Considered" section
- **AND** each approach SHALL have a descriptive name, 1-2 sentence description, bullet-list pros and cons, and effort estimate (S/M/L)
- **AND** one approach SHALL be marked as "Recommended" with rationale

#### Scenario: Approaches are genuinely distinct
- **WHEN** generating approaches
- **THEN** each approach MUST represent a meaningfully different way to solve the problem
- **AND** approaches SHALL NOT be minor variations of the same solution

### Requirement: Two-Gate Approval

The `/plan-feature` skill SHALL implement two approval gates: Gate 1 (direction selection after proposal) and Gate 2 (plan approval after all artifacts).

#### Scenario: Gate 1 direction approval
- **WHEN** proposal.md is generated with approaches
- **THEN** the skill SHALL present the proposal and use AskUserQuestion to ask the user to select an approach
- **AND** offer options for each approach, plus "Modify approaches" and "Need more detail"
- **AND** STOP and wait for the user's selection before generating specs, tasks, or design

#### Scenario: Gate 1 revision loop
- **WHEN** the user selects "Modify approaches" or "Need more detail" at Gate 1
- **THEN** the skill SHALL gather feedback or ask follow-up questions
- **AND** loop back to regenerate the proposal with revised approaches

#### Scenario: Gate 1 selection recorded
- **WHEN** the user selects an approach at Gate 1
- **THEN** the skill SHALL update proposal.md with a "Selected Approach" subsection
- **AND** the selected approach MUST drive all subsequent artifact content

#### Scenario: Gate 2 plan approval
- **WHEN** all artifacts are generated and validated
- **THEN** the skill SHALL present the complete plan and use AskUserQuestion with options: "Approve", "Revise tasks", "Revise approach", "Reject"
- **AND** STOP and wait for the user's decision

#### Scenario: Gate 2 revision options
- **WHEN** the user selects "Revise tasks" at Gate 2
- **THEN** the skill SHALL loop back to artifact generation (Step 6)
- **WHEN** the user selects "Revise approach" at Gate 2
- **THEN** the skill SHALL loop back to proposal generation (Step 4)

### Requirement: Explore Mode

The `/plan-feature` skill SHALL support an `--explore` flag that enables deep-dive planning mode.

#### Scenario: Explore mode activation
- **WHEN** `$ARGUMENTS` contains `--explore`
- **THEN** the skill SHALL set MIN_QUESTIONS=5, MAX_QUESTIONS=8, MIN_APPROACHES=3, MAX_APPROACHES=5
- **AND** emit "Mode: explore" in the tier notification

#### Scenario: Explore mode prior art
- **WHEN** `--explore` is active and web search is available
- **THEN** the skill SHALL include a "Prior Art" section in the context presentation
- **AND** include prior art references in approach descriptions where relevant

#### Scenario: Explore mode web search unavailable
- **WHEN** `--explore` is active but web search is unavailable
- **THEN** the skill SHALL skip the prior art search and note this limitation

### Requirement: Assumption Surfacing in Plan Iteration

The `/iterate-on-plan` skill SHALL include "assumptions" as a finding type and surface assumption findings interactively.

#### Scenario: Assumptions detected during iteration
- **WHEN** the iterate-on-plan analysis identifies an implicit assumption that could reasonably go multiple ways
- **THEN** the finding SHALL be classified as type "assumptions"
- **AND** assumption findings that affect scope or technology choice SHALL be classified as high criticality

#### Scenario: Assumptions surfaced interactively
- **WHEN** implementing improvements for assumption-type findings
- **THEN** the skill SHALL use AskUserQuestion to present the assumption and its alternatives
- **AND** wait for the user's response
- **AND** update the relevant document to convert the assumption into an explicit, documented decision

#### Scenario: Assumption as plan smell
- **WHEN** checking for plan smells
- **THEN** the skill SHALL check for "Unstated assumption" — a plan that proceeds on an assumption about scope, technology choice, or constraint that was never confirmed with the user

### Requirement: Proposal Template Structure

The `openspec/schemas/feature-workflow/templates/proposal.md` template SHALL include an "Approaches Considered" section between "What Changes" and "Impact", with sub-sections for each approach and a "Selected Approach" placeholder.

#### Scenario: Template sections present
- **WHEN** a new proposal is created from the template
- **THEN** the proposal SHALL contain sections: Why, What Changes, Approaches Considered, Selected Approach, Impact

### Requirement: Plan Findings Type List

The plan-findings artifact instruction in `schema.yaml` SHALL include "assumptions" in the Types list alongside completeness, clarity, feasibility, scope, consistency, testability, and parallelizability.

#### Scenario: Assumptions in findings schema
- **WHEN** plan findings are generated
- **THEN** the Types list SHALL include "assumptions"
- **AND** assumption findings that could go either way MUST be surfaced to the user via AskUserQuestion

### Requirement: Phase Entry Decision Tagging

Session-log Phase Entries SHALL support an optional inline `architectural: <capability>` marker on individual Decision bullets to identify decisions that warrant inclusion in the per-capability decision index.

The tag SHALL use the syntax `` `architectural: <kebab-case-capability>` `` — a backtick-delimited inline code span containing the literal key `architectural`, a colon, a single space, and a kebab-case identifier matching a capability directory under `openspec/specs/`.

The tag SHALL appear immediately after the bullet's bold title and before the em-dash `—` rationale delimiter: `N. **<title>** \`architectural: <capability>\` — <rationale>`. This canonical placement keeps extraction deterministic and matches the convention documented in `skills/session-log/SKILL.md`. Only the first occurrence per bullet SHALL be counted by the index emitter; subsequent occurrences (pathological double-tagged bullets) SHALL be ignored.

Decision references in `supersedes:` markers SHALL support two equivalent forms:
- **Phased (preferred)**: `` `supersedes: <change-id>#<phase-slug>/D<n>` `` — disambiguates when the target change has multiple phases that both carry a D<n> at the same bullet position. The phase slug is the source phase name lowercased with spaces replaced by hyphens (e.g., `Plan` → `plan`, `Plan Iteration 2` → `plan-iteration-2`, `Implementation` → `implementation`).
- **Bare (legacy)**: `` `supersedes: <change-id>#D<n>` `` — accepted when the target change has exactly one phase with a D<n> at that bullet position. If multiple phases match, the emitter SHALL emit a warning and skip the link rather than silently marking every matching phase as superseded.

`<n>` SHALL resolve as the 1-indexed bullet position within the source phase entry, counting all Decision bullets — tagged and untagged — so the convention matches what a reader sees in the session-log.

Decision bullets without an `architectural:` tag SHALL remain valid and SHALL NOT be required to include one. Untagged Decisions document decisions that do not warrant cross-change surfacing (routine, scoped, already-superseded-in-same-change, etc.).

The tag MUST NOT alter the existing Phase Entry section structure (Decisions, Alternatives Considered, Trade-offs, Open Questions, Context). The `sanitize_session_log.py` rules SHALL continue to accept tagged entries without modification — verified by the existing allowlist for kebab-case identifiers up to 52 characters and the sanitizer's non-scanning of backtick inline code.

#### Scenario: Single tagged decision in a phase entry
- **WHEN** a workflow skill appends a Phase Entry containing `1. **Pin worktrees during overnight pauses** \`architectural: software-factory-tooling\` — prevents GC`
- **THEN** the entry SHALL be written to `session-log.md` unchanged after sanitization
- **AND** the decision-index emitter SHALL extract exactly one Decision tagged with capability `software-factory-tooling`

#### Scenario: Multiple decisions in one phase targeting different capabilities
- **WHEN** a phase entry contains two Decision bullets with different `architectural:` tags (e.g., `skill-workflow` and `agent-coordinator`)
- **THEN** each Decision SHALL appear in its respective capability's index file
- **AND** both references SHALL link back to the same originating phase entry

#### Scenario: Untagged decision remains valid
- **WHEN** a phase entry contains a Decision bullet without any `architectural:` tag
- **THEN** the entry SHALL validate and commit without warnings
- **AND** the Decision SHALL be excluded from `docs/decisions/<capability>.md` output

#### Scenario: Tag with invalid capability is reported
- **WHEN** a phase entry contains `\`architectural: no-such-capability\`` where no `openspec/specs/no-such-capability/` directory exists
- **THEN** the emitter SHALL emit a warning identifying the change-id, phase name, and invalid capability
- **AND** the emitter SHALL exit with a non-zero status if invoked in `--strict` mode (used by CI)
- **AND** in non-strict mode the emitter SHALL skip the malformed Decision and continue processing other entries

#### Scenario: Sanitizer preserves tagged decisions
- **WHEN** `sanitize_session_log.py` runs in-place on a session-log containing `\`architectural: skill-workflow\`` inline tags
- **THEN** the tag SHALL remain unredacted in the output
- **AND** no `[REDACTED:*]` markers SHALL appear on the tag string

### Requirement: Phase Record Data Model

The system SHALL provide a unified `PhaseRecord` data model in `skills/session-log/scripts/phase_record.py` that captures all information about a workflow phase boundary in a single structured object renderable to both markdown (for `session-log.md`) and JSON (for coordinator `handoff_documents`).

The `PhaseRecord` dataclass SHALL contain at minimum the following fields:
- `change_id: str`
- `phase_name: str` (e.g., `"Plan"`, `"Implementation Iteration 2"`)
- `agent_type: str`
- `session_id: str | None`
- `summary: str` (2-3 sentence overview)
- `decisions: list[Decision]`
- `alternatives: list[Alternative]`
- `trade_offs: list[TradeOff]`
- `open_questions: list[str]`
- `completed_work: list[str]`
- `in_progress: list[str]`
- `next_steps: list[str]`
- `relevant_files: list[FileRef]`

The `Decision` sub-dataclass SHALL contain `title: str`, `rationale: str`, `capability: str | None` (kebab-case capability identifier matching `openspec/specs/<capability>/`), and `supersedes: str | None` (`<change-id>#D<n>` reference).

The `FileRef` sub-dataclass SHALL contain `path: str` and `description: str` (≤120 chars).

#### Scenario: Round-trip equality through markdown
- **WHEN** a `PhaseRecord` is rendered via `render_markdown()` to a string `S`
- **AND** the string `S` is parsed back into a `PhaseRecord` via `parse_markdown(S)`
- **THEN** the resulting `PhaseRecord` SHALL equal the original (field-by-field equality)
- **AND** all `Decision.capability` and `Decision.supersedes` values SHALL be preserved without loss

#### Scenario: Round-trip equality through handoff payload
- **WHEN** a `PhaseRecord` is rendered via `to_handoff_payload()` to a `dict`
- **AND** the dict is constructed back into a `PhaseRecord` via `from_handoff_payload(d)`
- **THEN** the resulting `PhaseRecord` SHALL equal the original (field-by-field equality)

#### Scenario: Empty optional sections render compactly
- **WHEN** a `PhaseRecord` is rendered to markdown with empty `alternatives`, `trade_offs`, `open_questions`, `completed_work`, or `relevant_files`
- **THEN** the rendered markdown SHALL omit those sections entirely (no empty headers)
- **AND** the `summary`, `decisions` (if non-empty), and section header SHALL still be present

### Requirement: Phase Record Persistence Pipeline

The `PhaseRecord.write_both()` method SHALL persist the record through a four-step pipeline in this fixed order: (1) append the rendered markdown to `openspec/changes/<change-id>/session-log.md`, (2) run `sanitize_session_log.py` in-place on the file, (3) write the structured payload to the coordinator via `HandoffService.write(...)` or fall back to a local file, (4) regenerate the per-capability decision index that the appended markdown invalidates.

Each step SHALL be best-effort with independent failure handling. A failure in any step SHALL log a warning to stderr and SHALL NOT raise an exception. The method SHALL return a `PhaseWriteResult` dataclass containing `markdown_path: Path | None`, `sanitized: bool`, `handoff_id: str | None`, `handoff_local_path: Path | None`, and `warnings: list[str]`.

When the coordinator write fails (returns `success=False`, raises, or times out), `write_both()` SHALL write the same payload as JSON to `openspec/changes/<change-id>/handoffs/<phase-slug>-<N>.json` where `<phase-slug>` is `phase_name.lower().replace(" ", "-")` and `<N>` auto-increments per phase using the same counting logic as `count_phase_iterations`.

Step four SHALL run unconditionally, with no flag or environment variable governing it. A session-log entry carries the capability-tagged decisions the index is derived from, so writing one without regenerating produces drift the writer created and the writer alone can prevent.

#### Scenario: All three steps succeed
- **WHEN** `PhaseRecord(...).write_both()` is called with coordinator available
- **THEN** the markdown SHALL be appended to `session-log.md`
- **AND** the sanitizer SHALL run in-place and exit zero
- **AND** the coordinator SHALL receive a `write_handoff` call returning `success=True`
- **AND** the result SHALL contain `handoff_id` and `markdown_path`, with `warnings = []`

#### Scenario: Coordinator unavailable triggers local-file fallback
- **WHEN** `PhaseRecord(...).write_both()` is called and the coordinator returns `success=False` or raises
- **THEN** the markdown append and sanitization SHALL still complete
- **AND** the JSON payload SHALL be written to `openspec/changes/<change-id>/handoffs/<phase-slug>-<N>.json`
- **AND** the result SHALL contain `handoff_local_path` set to the JSON file path
- **AND** the result SHALL contain a warning describing the coordinator failure
- **AND** no exception SHALL be raised

#### Scenario: Sanitizer failure does not block coordinator write
- **WHEN** `PhaseRecord(...).write_both()` is called and the sanitizer exits non-zero
- **THEN** the markdown append SHALL still complete
- **AND** the coordinator write SHALL still proceed using the unsanitized in-memory payload
- **AND** the result SHALL contain `sanitized=False` and a warning describing the sanitizer failure

#### Scenario: Markdown append failure does not block coordinator write
- **WHEN** `PhaseRecord(...).write_both()` is called and the markdown append fails (e.g., disk full, permission denied)
- **THEN** the coordinator write SHALL still proceed
- **AND** the result SHALL contain `markdown_path=None` and a warning describing the append failure

#### Scenario: Regeneration leaves the decision index current
- **GIVEN** a session-log entry carrying at least one capability-tagged decision
- **WHEN** `PhaseRecord(...).write_both()` completes
- **THEN** the per-capability decision index SHALL match what a fresh regeneration would produce
- **AND** a subsequent regeneration SHALL produce no further change

#### Scenario: Regeneration failure does not lose the session log
- **WHEN** `PhaseRecord(...).write_both()` is called and the regeneration step raises or exits non-zero
- **THEN** the appended markdown SHALL remain on disk unchanged
- **AND** the result SHALL still report `markdown_path` and the handoff outcome
- **AND** the result SHALL contain a warning describing the regeneration failure
- **AND** no exception SHALL be raised

#### Scenario: Regeneration is skipped when the generator is absent
- **GIVEN** a checkout in which the decision-index generator cannot be resolved
- **WHEN** `PhaseRecord(...).write_both()` is called
- **THEN** the first three steps SHALL complete as before
- **AND** the result SHALL contain a warning naming the missing generator
- **AND** no exception SHALL be raised

### Requirement: Phase-Boundary Skill PhaseRecord Adoption

All six phase-boundary skills (`plan-feature`, `iterate-on-plan`, `implement-feature`, `iterate-on-implementation`, `validate-feature`, `cleanup-feature`) SHALL invoke `PhaseRecord(...).write_both()` at their phase-boundary write step in place of the previous `append_phase_entry(...)` call.

Each skill's "Append Session Log" step (or equivalently named step) SHALL construct a `PhaseRecord` with at least the `change_id`, `phase_name`, `agent_type`, `summary`, and at least one of `decisions` or a `summary` containing "No significant decisions required" before calling `write_both()`.

The legacy `append_phase_entry()` function in `skills/session-log/scripts/extract_session_log.py` SHALL remain available as a deprecation-warned compatibility shim that internally constructs a minimal `PhaseRecord` and calls `write_both()`. Calls to the shim SHALL emit a `DeprecationWarning`.

#### Scenario: A skill produces matching session-log and coordinator content
- **WHEN** any of the six phase-boundary skills runs to completion in coordinated tier
- **THEN** the resulting `session-log.md` entry for the phase SHALL contain the same `summary`, `decisions`, and `relevant_files` content as the corresponding row in `handoff_documents` (read back via `read_handoff`)
- **AND** the entry's structured fields SHALL be derivable from each other (round-trip)

#### Scenario: Legacy append_phase_entry callers continue working
- **WHEN** any caller (including out-of-tree scripts) invokes `append_phase_entry(change_id, phase_name, content)`
- **THEN** the call SHALL succeed
- **AND** a `DeprecationWarning` SHALL be emitted via the standard `warnings` module
- **AND** the markdown content SHALL be appended to `session-log.md`
- **AND** if the coordinator is available, a handoff row SHALL be written

### Requirement: Coordinator Handoff Population at Autopilot Phase Boundaries

The autopilot state machine in `skills/autopilot/scripts/autopilot.py` SHALL populate structured `PhaseRecord` payloads at each of the boundaries enumerated in `_HANDOFF_BOUNDARIES`. The `_maybe_handoff(prev_phase, next_phase, state, handoff_fn)` dispatch SHALL call `handoff_fn(state, build_phase_record(state, prev_phase, next_phase))` instead of passing a transition-description string.

The autopilot driver SHALL append the returned `handoff_id` to `LoopState.handoff_ids: list[str]` and set `LoopState.last_handoff_id: str | None`. The `LoopState` schema version SHALL increment to reflect the addition of `last_handoff_id`. Existing snapshots (without `last_handoff_id`) SHALL load successfully with `last_handoff_id=None`.

A new module `skills/autopilot/scripts/handoff_builder.py` SHALL expose `build_phase_record(state: LoopState, prev_phase: str, next_phase: str) -> PhaseRecord` and per-phase builder helpers that extract relevant `LoopState` fields into `PhaseRecord` content.

#### Scenario: Handoff is populated on each defined boundary
- **WHEN** autopilot transitions across any pair in `_HANDOFF_BOUNDARIES`
- **THEN** `_maybe_handoff` SHALL call `handoff_fn` with a `PhaseRecord` instance
- **AND** the `PhaseRecord` SHALL contain at minimum `change_id`, `phase_name=next_phase`, `agent_type="autopilot"`, and a non-empty `summary`
- **AND** the returned `handoff_id` SHALL be appended to `state.handoff_ids`
- **AND** `state.last_handoff_id` SHALL be updated to the returned id

#### Scenario: Existing autopilot snapshots load without migration
- **WHEN** an existing `LoopState` JSON snapshot lacking `last_handoff_id` is loaded
- **THEN** the load SHALL succeed
- **AND** `state.last_handoff_id` SHALL be `None`
- **AND** `state.handoff_ids` SHALL be an empty list (or its prior value if previously populated)

### Requirement: Autopilot Phase Sub-Agent Isolation

The autopilot driver SHALL invoke the three heaviest phases (`IMPLEMENT`, `IMPL_REVIEW`, `VALIDATE`) as ephemeral sub-agents via the `Agent` tool. The sub-agent prompt SHALL include: (1) an artifacts manifest listing relevant file paths with short descriptions, (2) the incoming `PhaseRecord` from the previous phase rendered as JSON, and (3) phase-specific task instructions.

The sub-agent SHALL return exactly two pieces of information to the driver: an `outcome: str` (matching the existing phase-callback outcome vocabulary) and a `handoff_id: str` referencing the structured `PhaseRecord` written at exit. The driver SHALL NOT consume any other content from the sub-agent's transcript.

A new module `skills/autopilot/scripts/phase_agent.py` SHALL expose `run_phase_subagent(phase: str, state: LoopState, incoming_handoff: PhaseRecord | None) -> tuple[str, str]` and SHALL apply `isolation: "worktree"` only when `phase == "IMPLEMENT"`.

The `IMPL_REVIEW` and `VALIDATE` sub-agents SHALL run in the shared checkout (no worktree isolation).

#### Scenario: Sub-agent return surfaces only outcome and handoff_id
- **WHEN** a Layer 2 phase sub-agent returns to the driver
- **THEN** the driver's `LoopState` delta SHALL be exactly `{handoff_ids: append(handoff_id), last_handoff_id: handoff_id, current_phase: <next>}` plus phase-specific outcome counters
- **AND** the driver's conversation context SHALL NOT contain the sub-agent's transcript content
- **AND** the driver SHALL update `state.last_handoff_id` to the returned id

#### Scenario: IMPLEMENT runs in worktree isolation
- **WHEN** the driver invokes `run_phase_subagent("IMPLEMENT", ...)`
- **THEN** the underlying `Agent(...)` call SHALL include `isolation="worktree"`
- **AND** the sub-agent's file mutations SHALL occur in the worktree, not the shared checkout

#### Scenario: IMPL_REVIEW and VALIDATE run in shared checkout
- **WHEN** the driver invokes `run_phase_subagent("IMPL_REVIEW", ...)` or `run_phase_subagent("VALIDATE", ...)`
- **THEN** the underlying `Agent(...)` call SHALL NOT include `isolation="worktree"`
- **AND** any artifacts produced (review-findings JSON, validation-report.md) SHALL be written to the shared checkout

### Requirement: Phase Sub-Agent Crash Recovery

When a Layer 2 phase sub-agent crashes (non-zero exit), times out, or returns malformed output, the driver SHALL retry the invocation with the same `(artifacts manifest, incoming PhaseRecord)` prompt up to 3 attempts (initial + 2 retries). Each retry SHALL be a fresh sub-agent (no transcript inheritance).

After the third failure, the driver SHALL write a `phase-failed` `PhaseRecord` containing the failing phase name and last-attempt error context, then raise `PhaseEscalationError(phase_name, attempts, last_error)` to the operator.

The retry contract SHALL document that phase sub-agents must be idempotent for irreversible side effects (e.g., `git push`, `gh pr merge`).

#### Scenario: First attempt succeeds, no retry
- **WHEN** a Layer 2 phase sub-agent returns a valid `(outcome, handoff_id)` on the first attempt
- **THEN** the driver SHALL accept the result without retrying
- **AND** the retry counter for the phase SHALL be 0

#### Scenario: Retry on malformed output
- **WHEN** a Layer 2 phase sub-agent returns output that does not parse as `(outcome, handoff_id)`
- **THEN** the driver SHALL retry up to 2 more times
- **AND** each retry SHALL receive the same incoming `PhaseRecord` and artifacts manifest
- **AND** if the third attempt also fails, the driver SHALL raise `PhaseEscalationError`

#### Scenario: Escalation writes phase-failed handoff
- **WHEN** all 3 retry attempts for a Layer 2 phase fail
- **THEN** the driver SHALL write a `PhaseRecord` with `summary` describing the failure and the last attempt's error
- **AND** the `phase_name` field SHALL be `<original-phase> (failed)`
- **AND** `PhaseEscalationError` SHALL be raised with `(phase_name, attempts=3, last_error=...)`

### Requirement: Context Window Token Instrumentation

Autopilot SHALL record token-count measurements at each phase boundary to support the success criterion of ≥30% peak-context-window reduction. A new module `skills/autopilot/scripts/phase_token_meter.py` SHALL expose `measure_context(messages: list[dict]) -> int`.

The meter SHALL use `anthropic.messages.count_tokens(...)` when the `anthropic` SDK is importable and the `ANTHROPIC_API_KEY` environment variable is set. Otherwise, it SHALL fall back to a transcript-length proxy: `sum(len(json.dumps(msg)) for msg in messages) // 4`.

The meter SHALL be no-op when the environment variable `AUTOPILOT_TOKEN_PROBE=disabled` is set, returning `-1` to indicate measurement was skipped.

At each `_HANDOFF_BOUNDARIES` transition, autopilot SHALL emit two coordinator audit-trail entries: `phase_token_pre` and `phase_token_post`, with `agent_id`, `change_id`, `phase_name`, `token_count`, and `meter_source` (one of `"anthropic_sdk"`, `"proxy"`, `"disabled"`).

#### Scenario: Meter uses SDK when available
- **WHEN** the `anthropic` SDK is importable and `ANTHROPIC_API_KEY` is set
- **AND** `measure_context(messages)` is called with a non-empty list
- **THEN** the meter SHALL call `anthropic.messages.count_tokens(...)` and return the result
- **AND** the audit entry SHALL have `meter_source="anthropic_sdk"`

#### Scenario: Meter falls back to proxy when SDK unavailable
- **WHEN** the `anthropic` SDK is not importable or `ANTHROPIC_API_KEY` is not set
- **AND** `measure_context(messages)` is called
- **THEN** the meter SHALL compute `sum(len(json.dumps(msg)) for msg in messages) // 4`
- **AND** the audit entry SHALL have `meter_source="proxy"`

#### Scenario: Meter is disabled when env flag set
- **WHEN** `AUTOPILOT_TOKEN_PROBE=disabled` is set in the environment
- **AND** `measure_context(messages)` is called
- **THEN** the meter SHALL return `-1` without invoking the SDK or computing the proxy
- **AND** the audit entry SHALL have `meter_source="disabled"`

### Requirement: PhaseRecord Markdown Round-Trip Preserves Decision Index Tags

The `PhaseRecord.render_markdown()` method SHALL preserve the inline backtick-delimited spans `` `architectural: <capability>` `` and `` `supersedes: <change-id>#D<n>` `` in their original format and position (between the decision title and the `—` rationale delimiter), so that the existing `make decisions` regenerator continues to parse them without modification.

The `parse_markdown()` (or equivalent) function SHALL extract these spans into `Decision.capability` and `Decision.supersedes` fields, with no other modifications to the surrounding content.

#### Scenario: Decision index regenerator output is unchanged
- **WHEN** `make decisions` is run before this change against a corpus of session-log entries
- **AND** the same corpus is rendered via `PhaseRecord.render_markdown()` after this change
- **AND** `make decisions` is run again
- **THEN** the regenerated `docs/decisions/<capability>.md` files SHALL be byte-identical (modulo timestamps in headers, if any)

#### Scenario: Capability tag survives round-trip
- **WHEN** a `PhaseRecord` containing a `Decision(capability="software-factory-tooling", ...)` is rendered to markdown
- **AND** the markdown is parsed back into a `PhaseRecord`
- **THEN** the resulting `Decision.capability` SHALL equal `"software-factory-tooling"`
- **AND** the inline span `` `architectural: software-factory-tooling` `` SHALL appear in the markdown text

#### Scenario: Supersedes tag survives round-trip
- **WHEN** a `PhaseRecord` containing a `Decision(supersedes="2026-01-15-old-change#D2", ...)` is rendered to markdown
- **AND** the markdown is parsed back
- **THEN** the resulting `Decision.supersedes` SHALL equal `"2026-01-15-old-change#D2"`
- **AND** the inline span `` `supersedes: 2026-01-15-old-change#D2` `` SHALL appear in the markdown text

### Requirement: Per-Phase Archetype Resolution in Autopilot

The autopilot state machine SHALL resolve an archetype for every non-terminal phase before dispatching phase work, SHALL build a provider-neutral phase dispatch payload for sub-agent-capable phases, and SHALL apply the resolved archetype on the production execution path.

The resolution SHALL:

1. Be performed inside `skills/autopilot/scripts/phase_agent.py:_build_options(phase, state_dict)` or a compatibility wrapper that preserves that public behavior.
2. Extract per-phase signals from `state_dict` based on the `signals` field of the phase mapping.
3. Call the coordinator endpoint `POST /archetypes/resolve_for_phase` via `coordination_bridge.try_resolve_archetype_for_phase(phase, signals)`.
4. Resolve a logical archetype and model tier to a provider-specific model identifier for the selected provider.
5. Record the resolved archetype name in `state_dict["_resolved_archetype"]` for downstream use by `LoopState.phase_archetype`.

The 13 non-terminal phases SHALL be: `INIT`, `PLAN`, `PLAN_ITERATE`, `PLAN_REVIEW`, `PLAN_FIX`, `IMPLEMENT`, `IMPL_ITERATE`, `IMPL_REVIEW`, `IMPL_FIX`, `VALIDATE`, `VAL_REVIEW`, `VAL_FIX`, `SUBMIT_PR`.

The `skills/autopilot/SKILL.md` orchestration prose SHALL dispatch the following 7 phases through the provider-neutral dispatch adapter when an adapter is available: `PLAN_ITERATE`, `PLAN_REVIEW`, `IMPLEMENT`, `IMPL_ITERATE`, `IMPL_REVIEW`, `VALIDATE`, `VAL_REVIEW` (when enabled). For these phases the dispatch SHALL pass the provider-specific model ID and SHALL fold the resolved `system_prompt` into the prompt text using the fixed separator `\n\n---\n\n`.

State-only phases (`INIT`, `PLAN`, `SUBMIT_PR`) SHALL still record `LoopState.phase_archetype` for their resolved archetype via a state-only resolver, even though they do not dispatch a phase sub-agent.

Convergence-loop-driven phases (`PLAN_FIX`, `IMPL_FIX`, `VAL_FIX`) SHALL inherit or record `LoopState.phase_archetype` for audit purposes via the convergence loop's existing path, but SHALL NOT receive a separate provider-adapter dispatch block in SKILL.md.

#### Scenario: PLAN phase resolves to provider-specific architect model

- **GIVEN** autopilot is running under provider `codex`
- **AND** `phase_mapping.PLAN.archetype` is `"architect"`
- **AND** the provider model map resolves `architect` or its tier to `gpt-5.5`
- **WHEN** autopilot enters the `PLAN` phase
- **THEN** the resolved phase metadata SHALL contain `"archetype": "architect"`
- **AND** the dispatch metadata SHALL contain `"model": "gpt-5.5"`
- **AND** the dispatch metadata SHALL NOT contain Claude-only model aliases unless the Codex mapping explicitly declares them

#### Scenario: IMPLEMENT phase resolves with provider-specific escalation

- **GIVEN** autopilot is running under provider `antigravity`
- **AND** a work package with `loc_estimate=250` is being processed
- **WHEN** autopilot enters the `IMPLEMENT` phase
- **THEN** the phase resolver SHALL extract `loc_estimate` from `state_dict` and pass it as a signal
- **AND** the resolved archetype SHALL be `"implementer"`
- **AND** the model tier SHALL escalate from `standard` to `premium`
- **AND** the provider-specific model SHALL be an antigravity model ID from the configured antigravity mapping

#### Scenario: Production autopilot run dispatches through provider adapter

- **GIVEN** a real autopilot run executing from `/autopilot <change-id>` against an available coordinator
- **AND** the active provider is `codex`
- **WHEN** the run reaches the `IMPLEMENT` phase
- **THEN** the SKILL.md dispatch block SHALL invoke the provider-neutral dispatch adapter
- **AND** the adapter SHALL receive a payload conforming to `contracts/phase-dispatch-contract.md`
- **AND** the payload's `model` SHALL be provider-specific for Codex
- **AND** the prompt passed to the adapter SHALL begin with the resolved `system_prompt` followed by `\n\n---\n\n` followed by the per-phase task prompt
- **AND** after the adapter returns, `LoopState.phase_archetype` in `loop-state.json` SHALL equal `"implementer"`
- **AND** `LoopState.last_handoff_id` SHALL be updated to the `handoff_id` returned from the dispatched provider result

#### Scenario: Claude remains supported

- **GIVEN** autopilot is running under provider `claude_code`
- **AND** the Claude dispatch adapter is available
- **WHEN** autopilot dispatches a phase that previously used `Agent(...)`
- **THEN** the provider-neutral adapter MAY invoke the existing Claude harness `Agent(...)` surface internally
- **AND** the public SKILL.md contract SHALL still describe the provider-neutral adapter rather than requiring non-Claude providers to expose `Agent(...)`

### Requirement: Per-Phase Archetype Resolution Override

The system SHALL support an environment variable `AUTOPILOT_PHASE_MODEL_OVERRIDE` that forces specific provider model IDs for specific phases, overriding the resolved provider-specific model.

Format: `<PHASE>=<model>[,<PHASE>=<model>]*`.

Override behavior:

- Override SHALL take precedence over archetype-resolved model.
- Override SHALL set only the dispatch model value; it SHALL NOT change the resolved archetype.
- Unknown phase names in the override string SHALL be logged as warnings and ignored.
- Unknown model names SHALL pass through only to the selected provider adapter, which is responsible for provider-specific validation or failure reporting.

#### Scenario: Override forces a Codex model for a phase

- **GIVEN** `AUTOPILOT_PROVIDER=codex`
- **AND** `AUTOPILOT_PHASE_MODEL_OVERRIDE=PLAN=gpt-5.4`
- **WHEN** autopilot enters the `PLAN` phase
- **THEN** the dispatch model SHALL be `"gpt-5.4"`
- **AND** the resolved archetype SHALL remain `"architect"`

### Requirement: Per-Phase Archetype Resolution Failure Mode

If the coordinator endpoint is unreachable or returns an error, OR if no provider adapter is available in the executing orchestrator, autopilot SHALL fall back to the existing inline-prose execution path for that phase and continue.

Fallback behavior:

- `coordination_bridge.try_resolve_archetype_for_phase(phase, signals)` SHALL return `None` on any failure.
- When `None` is returned, phase dispatch SHALL omit provider-specific model and system prompt values unless an override is present.
- `LoopState.phase_archetype` SHALL be set to `None` for that phase.
- A structured warning SHALL be logged including the phase name, selected provider, error reason, and a hint that operators can use `AUTOPILOT_PHASE_MODEL_OVERRIDE` or provider config as temporary mitigation.
- The phase SHALL still complete normally by falling through to the existing inline slash-command path.

#### Scenario: Provider adapter unavailable falls back gracefully

- **GIVEN** `AUTOPILOT_PROVIDER=antigravity`
- **AND** no antigravity dispatch adapter is configured in the current runtime
- **WHEN** autopilot enters the `IMPLEMENT` phase
- **THEN** the SKILL.md dispatch block SHALL detect the missing adapter
- **AND** it SHALL fall through to the inline `/implement-feature <change-id>` invocation
- **AND** `LoopState.phase_archetype` SHALL be `None` for that phase
- **AND** a structured warning SHALL identify the selected provider and adapter unavailability

#### Scenario: Retired provider is rejected rather than falling back

- **GIVEN** `AUTOPILOT_PROVIDER=gemini`
- **WHEN** autopilot resolves the provider before entering a phase
- **THEN** it SHALL fail with a structured configuration error naming `gemini` as a retired harness
- **AND** it SHALL NOT silently fall back to the inline path, because the provider selection itself is invalid

### Requirement: Prototype Feature Skill

The system SHALL provide a `prototype-feature` skill that dispatches N parallel agents to produce competing working skeletons from an approved proposal, scores them against cheap validation phases, and records outcomes for convergence-aware refinement.

The skill SHALL accept the following arguments:
- Change-id (required; or detected from current branch name matching `openspec/<change-id>` or `$OPENSPEC_BRANCH_OVERRIDE`)
- `--variants N` (optional; default 3; bounded 2 ≤ N ≤ 6)
- `--angles "a,b,c"` (optional; default `simplest,extensible,pragmatic`; count MUST equal N)

#### Scenario: Default variant dispatch
- **WHEN** the user invokes `/prototype-feature <change-id>` without flags
- **THEN** the skill SHALL dispatch exactly 3 parallel variant agents
- **AND** each variant SHALL run in an isolated worktree on branch `prototype/<change-id>/v<n>` for n ∈ {1, 2, 3}
- **AND** each variant SHALL receive the approved `proposal.md` and spec deltas as context
- **AND** each variant SHALL receive a distinct angle prompt from the default set (`simplest`, `extensible`, `pragmatic`)

#### Scenario: Custom variant count and angles
- **WHEN** the user invokes `/prototype-feature <change-id> --variants 4 --angles "simplest,extensible,pragmatic,perf-first"`
- **THEN** the skill SHALL dispatch 4 variant agents
- **AND** the count of angles SHALL match `--variants` exactly
- **AND** if counts mismatch, the skill SHALL fail fast before dispatching

#### Scenario: Variant count out of bounds
- **WHEN** the user passes `--variants 1` or `--variants 7`
- **THEN** the skill SHALL reject the invocation with an error message referencing the allowed range (2-6)
- **AND** no worktrees SHALL be created

#### Scenario: Isolated worktree per variant
- **WHEN** variants are dispatched
- **THEN** each variant agent SHALL operate in a dedicated worktree at `.git-worktrees/<change-id>/v<n>/`
- **AND** each variant's commits SHALL land on its own `prototype/<change-id>/v<n>` branch
- **AND** variant agents SHALL NOT write to the feature branch or to each other's branches

### Requirement: Vendor Diversity Policy with Fallback

The `prototype-feature` skill SHALL attempt vendor-diverse dispatch on a best-effort basis and SHALL fall back to single-vendor dispatch with prompt-steering when insufficient vendors are reachable. The skill SHALL NEVER hard-block on vendor availability.

#### Scenario: Sufficient vendors available
- **WHEN** the skill queries vendor availability and at least N distinct vendors are reachable (where N is the requested variant count)
- **THEN** the skill SHALL assign one distinct vendor per variant
- **AND** the vendor assignment SHALL be recorded in `prototype-findings.md` per variant

#### Scenario: Insufficient vendors available
- **WHEN** fewer than N distinct vendors are reachable
- **THEN** the skill SHALL run all N variants on the most-available vendor
- **AND** the skill SHALL inject temperature and seed variation to encourage stylistic divergence
- **AND** the skill SHALL emit a warning noting the fallback
- **AND** the dispatch SHALL proceed (no hard block)

#### Scenario: Vendor policy recorded in findings
- **WHEN** variants have been dispatched (with or without fallback)
- **THEN** `prototype-findings.md` SHALL record the actual vendor for each variant
- **AND** SHALL record whether fallback was triggered

### Requirement: Variant Scoring via Validation Phases

Each variant skeleton SHALL be scored using existing `/validate-feature` phases limited to `smoke` and `spec`. Heavier phases (`deploy`, `e2e`, `security`) SHALL NOT be applied to skeletons.

#### Scenario: Smoke and spec-compliance scoring
- **WHEN** all variant agents have committed their skeletons
- **THEN** the skill SHALL invoke `/validate-feature --phase smoke,spec` on each variant branch
- **AND** the skill SHALL collect per-variant pass/fail and spec-scenario-coverage metrics

#### Scenario: Skeleton fails to deploy
- **WHEN** a variant's smoke phase fails because the skeleton is incomplete
- **THEN** the skill SHALL record the failure in `prototype-findings.md` for that variant
- **AND** scoring for other variants SHALL continue
- **AND** the human pick-and-choose step SHALL still occur with the remaining scored variants

### Requirement: Prototype Findings Artifact

The `prototype-feature` skill SHALL produce `openspec/changes/<change-id>/prototype-findings.md` capturing variant descriptors, automated scores, and human pick-and-choose selections in a format consumable by `/iterate-on-plan`.

#### Scenario: Findings artifact produced
- **WHEN** variant dispatch, scoring, and human feedback have all completed
- **THEN** `prototype-findings.md` SHALL be written to the change directory
- **AND** the file SHALL contain one section per variant with: variant_id, angle, vendor, branch, automated_scores, human_picks, synthesis_hint
- **AND** the structured data SHALL conform to the `VariantDescriptor` schema in `contracts/schemas/variant-descriptor.schema.json`

#### Scenario: Human pick-and-choose feedback
- **WHEN** variants have been scored
- **THEN** the skill SHALL present a structured choice via `AskUserQuestion` with `multiSelect=true`
- **AND** options SHALL be grouped by aspect: data model / API surface / test approach / file layout
- **AND** each aspect SHALL list per-variant options plus a "rewrite" option
- **AND** user selections SHALL be recorded per variant in the `human_picks` field of the findings artifact

### Requirement: Convergence via Iterate-on-Plan

The `iterate-on-plan` skill SHALL accept a `--prototype-context <change-id>` flag. When present, the skill SHALL load prototype outcomes as additional context and perform convergence-aware refinement of `design.md` and `tasks.md`.

#### Scenario: Convergence mode activated via flag
- **WHEN** the user invokes `/iterate-on-plan <change-id> --prototype-context <change-id>`
- **THEN** the skill SHALL load `prototype-findings.md`, variant diffs (`git diff main...prototype/<change-id>/v<n>` for each variant), and validation reports in addition to proposal/design/tasks
- **AND** the skill SHALL emit findings that include `convergence.*` types (e.g., `convergence.prefer-variant-X`, `convergence.merge-A-data-model-with-B-api`)
- **AND** refinement commits SHALL land on the feature branch (never on prototype branches)

#### Scenario: Convergence without prototype context
- **WHEN** the user invokes `/iterate-on-plan <change-id>` without `--prototype-context`
- **THEN** the skill SHALL behave identically to its pre-prototyping behavior
- **AND** SHALL NOT attempt to load prototype artifacts
- **AND** SHALL NOT emit `convergence.*` findings

#### Scenario: Missing prototype artifacts
- **WHEN** `--prototype-context` is passed but `prototype-findings.md` does not exist
- **THEN** the skill SHALL fail fast with a clear error message
- **AND** SHALL NOT produce partial refinement commits

### Requirement: Prototype Recommendation Signal

The `iterate-on-plan` skill SHALL emit a non-actionable advisory finding of type `workflow.prototype-recommended` when the current refinement batch contains at least 3 high-criticality findings across the `clarity` and `feasibility` dimensions combined.

#### Scenario: Threshold met
- **WHEN** an `iterate-on-plan` refinement batch produces ≥3 high-criticality findings in `clarity` or `feasibility`
- **THEN** the skill SHALL append a `workflow.prototype-recommended` finding to the iteration report
- **AND** the finding SHALL reference the triggering findings
- **AND** the finding SHALL suggest running `/prototype-feature <change-id>`

#### Scenario: Threshold not met
- **WHEN** high-criticality `clarity` + `feasibility` findings number fewer than 3
- **THEN** the skill SHALL NOT emit a prototype-recommended finding

#### Scenario: Advisory only — never auto-triggers
- **WHEN** a `workflow.prototype-recommended` finding is emitted
- **THEN** the skill SHALL NOT invoke `/prototype-feature` automatically
- **AND** the decision SHALL remain with the user

### Requirement: Prototype Worktree and Branch Support

The `skills/worktree/scripts/worktree.py` script SHALL support the `prototype/<change-id>/v<n>` branch naming convention and compose correctly with the `--agent-id` suffix scheme used for parallel work packages.

#### Scenario: Prototype branch creation
- **WHEN** `worktree.py setup <change-id> --agent-id v1 --branch-prefix prototype` is invoked
- **THEN** the resulting worktree SHALL be on branch `prototype/<change-id>/v1`
- **AND** the worktree SHALL be at `.git-worktrees/<change-id>/v1/`

#### Scenario: Branch override composition
- **WHEN** `OPENSPEC_BRANCH_OVERRIDE` is set AND `--branch-prefix prototype` is passed
- **THEN** the prototype prefix SHALL take precedence for prototype worktrees
- **AND** the override SHALL still govern the parent feature branch

#### Scenario: Worktree pin
- **WHEN** prototype worktrees are created
- **THEN** they SHALL be pinned to survive the default 24-hour GC timer
- **AND** they SHALL remain pinned until `/cleanup-feature` teardown

### Requirement: Variant Descriptor Schema

The `skills/parallel-infrastructure/` consensus synthesizer SHALL provide a `VariantDescriptor` schema and a `synthesize_variants(descriptors) -> synthesis_plan` function.

#### Scenario: VariantDescriptor schema published
- **WHEN** `skills/parallel-infrastructure/` is installed
- **THEN** `contracts/schemas/variant-descriptor.schema.json` (or the equivalent published location) SHALL define fields: `variant_id`, `angle`, `vendor`, `branch`, `automated_scores`, `human_picks`, `synthesis_hint`
- **AND** every field except `synthesis_hint` SHALL be required

#### Scenario: Synthesis plan generation
- **WHEN** `synthesize_variants(descriptors)` is called with a list of VariantDescriptor objects
- **THEN** the function SHALL return a synthesis plan enumerating per-aspect (data model, API, tests, layout) source-variant picks
- **AND** the plan SHALL be consumable by iterate-on-plan's `--prototype-context` loader

### Requirement: Cleanup Includes Prototype Branches

The `cleanup-feature` skill SHALL delete prototype branches (local and remote) and tear down prototype worktrees as part of feature cleanup.

#### Scenario: Prototype cleanup on merge
- **WHEN** `/cleanup-feature <change-id>` runs after PR merge
- **THEN** the skill SHALL enumerate `prototype/<change-id>/v*` branches (local and remote)
- **AND** SHALL delete them alongside the feature branch
- **AND** SHALL tear down associated worktrees

#### Scenario: Prototype branches present but no prototype-findings
- **WHEN** prototype branches exist without a corresponding `prototype-findings.md` (stale state)
- **THEN** the skill SHALL still delete the branches
- **AND** SHALL log the anomaly for operator awareness

### Requirement: Workflow Documentation Updates

The `docs/skills-workflow.md` document SHALL describe the optional prototyping stage between `/plan-feature` and `/implement-feature`, and SHALL document the design principle *"Divergence is first-class on both sides of the approval gate."* The `CLAUDE.md` workflow diagram SHALL include the optional `/prototype-feature` step.

#### Scenario: Workflow doc describes prototype stage
- **WHEN** `docs/skills-workflow.md` is read
- **THEN** the skills-flow diagram SHALL show `/prototype-feature` as an optional step between proposal approval and implementation
- **AND** a new "Divergence is first-class on both sides of the approval gate" section SHALL appear under Design Principles

#### Scenario: CLAUDE.md workflow diagram updated
- **WHEN** `CLAUDE.md` is read
- **THEN** the workflow diagram in the Workflow section SHALL include an optional `/prototype-feature <change-id>` step
- **AND** SHALL reference `/iterate-on-plan --prototype-context` as the convergence mechanism

### Requirement: Sub-Agent Dispatch Protocol Helpers

`skills/autopilot/scripts/phase_agent.py` SHALL expose pure-Python helper entry points that the SKILL.md orchestration prose calls across the prose/Python boundary:

1. `build_phase_dispatch_kwargs(phase: str, change_id: str) -> dict` SHALL remain backward compatible and return a JSON-serializable dict containing at least `{prompt, model, system_prompt, isolation, archetype}` for the given phase.
2. `build_phase_dispatch_payload(phase: str, change_id: str, provider: str | None = None) -> dict` SHALL return a provider-neutral payload conforming to `contracts/phase-dispatch-contract.md`.
3. `apply_phase_outcome(change_id: str, phase: str, outcome: str, handoff_id: str) -> None` SHALL continue to update `loop-state.json` with the new `last_handoff_id`, append to `handoff_ids`, and set `phase_archetype` from the resolution cache.

The helper surface SHALL validate `change_id`, read `loop-state.json`, hydrate or bootstrap incoming handoff context, atomically write the phase-resolution cache, and remain idempotent under replay.

#### Scenario: build_phase_dispatch_payload returns provider-neutral payload

- **GIVEN** an autopilot run is at the `IMPLEMENT` phase with provider `codex`
- **WHEN** `python3 runner.py build-dispatch --phase IMPLEMENT --change-id <id> --provider codex` is invoked
- **THEN** stdout SHALL contain a single JSON object with `prompt`, `model`, `system_prompt`, `isolation`, `archetype`, `provider`, `phase`, and `expected_outcomes`
- **AND** `model` SHALL be a Codex model ID from provider mapping
- **AND** `isolation` SHALL be `"worktree"` because IMPLEMENT is worktree-isolated
- **AND** the resolution cache SHALL still contain the logical archetype for `apply_phase_outcome`

#### Scenario: Joined prompt token budget is provider aware

- **GIVEN** the joined prompt for any phase exceeds 75% of the selected provider model's context window
- **WHEN** the autopilot token-budget CI check runs across all sub-agent-dispatching phases
- **THEN** the check SHALL fail with a non-zero exit code
- **AND** the failure message SHALL identify the phase, provider, provider-specific model, joined-prompt token count, and context window
- **AND** at the 60-75% range the check SHALL emit a warning but exit zero

### Requirement: Vendor Findings Checkpoint Layout

The system SHALL define a single canonical on-disk layout for per-vendor review findings, used by both the in-process `converge()` API and the CLI dispatcher. The layout SHALL be writable and readable by a shared helper module so neither caller hardcodes filenames or directory structure.

The shared helper SHALL live under `skills/parallel-infrastructure/scripts/checkpoint_findings.py` so that the dependency direction is one-way: `autopilot` imports from `parallel-infrastructure`, never the reverse.

The helper SHALL be responsible for constructing the per-vendor file's wrapper-object envelope (`review_type`, `target`, `reviewer_vendor`, `findings: [...]`). Callers pass in the raw `ReviewResult.findings` list and the wrapping metadata; the helper builds the wrapper object before writing. This keeps the wire-format contract centralized and prevents callers from accidentally writing raw arrays.

The canonical layout SHALL use:

- Per-vendor finding files at the existing dispatcher path (`<output_dir>/findings-{vendor}-{review_type}.json`) for CLI invocations, and at `<artifacts_dir>/.review-cache/round-N/findings-{vendor}-{review_type}.json` for in-process callers (where `N` is the convergence-loop round number, starting at 1; per-round subdivision preserves cross-round audit history). The two locations SHALL NOT be unified by this proposal; each call site continues writing where it already writes (or, for in-process, where this proposal newly writes).
- Per-vendor finding file contents SHALL preserve the existing wrapper-object shape: `{review_type, target, reviewer_vendor, findings: [...]}`. This proposal does NOT change the per-vendor file format.
- Manifest at `<output_dir>/review-manifest.json` (CLI) or `<artifacts_dir>/.review-cache/round-N/review-manifest.json` (in-process; one manifest per round). The manifest format SHALL be a strict superset of the format currently written by `review_dispatcher.py:write_manifest()`.

The manifest SHALL preserve all fields the existing dispatcher writes (`review_type`, `target`, `dispatches[]`, `quorum_requested`, `quorum_received`) AND SHALL add: `schema_version` (integer, currently `1`), `change_id` (string), `created_at` (ISO-8601 UTC string), and `vendors[]` (per-vendor index with `name`, `findings_path`, `finding_count`).

The shared helper SHALL write the manifest atomically (write-to-temp, fsync, rename, fsync parent directory) so a crash mid-write SHALL NOT leave a partially-written `review-manifest.json`. Per-vendor finding files SHALL be written via the same atomic-rename pattern.

#### Scenario: Round-trip preserves vendor findings
- **WHEN** the helper writes findings for vendor `claude` to a checkpoint directory
- **AND** the helper reads from the same directory
- **THEN** the returned dict (keyed by vendor name, values are lists of `ReviewFinding`) SHALL contain the same findings (id, type, criticality, description, disposition, file_path, line_range, vendor) as the original
- **AND** the read SHALL succeed even if other vendor files are absent

#### Scenario: Manifest is sufficient to enumerate vendors
- **WHEN** an operator reads `review-manifest.json`
- **THEN** the manifest SHALL list every vendor that produced findings in this review round
- **AND** each entry SHALL point at a `findings_path` that exists on disk
- **AND** the manifest SHALL NOT reference vendors whose finding files are missing

#### Scenario: Manifest preserves existing dispatcher fields
- **WHEN** the helper writes a manifest in a context where dispatch metadata is available (the CLI dispatcher's call site)
- **THEN** the resulting `review-manifest.json` SHALL contain ALL of `review_type`, `target`, `dispatches[]`, `quorum_requested`, `quorum_received` (existing CLI fields)
- **AND** SHALL ALSO contain `schema_version`, `change_id`, `created_at`, `vendors[]` (new fields)
- **AND** existing CLI consumers reading the manifest SHALL continue to function without modification

#### Scenario: In-process callers without dispatch metadata
- **WHEN** the in-process `converge()` API writes a manifest
- **AND** dispatch metadata (`model_used`, `elapsed_seconds`, etc.) is available from `ReviewResult` objects
- **THEN** the helper SHALL pass that metadata through into the `dispatches[]` field
- **AND** if dispatch metadata is absent (e.g., test fixtures), the helper SHALL write `dispatches: []` and the schema SHALL accept that shape

#### Scenario: quorum_received reflects actual successful vendors
- **WHEN** the helper writes a manifest
- **THEN** `quorum_received` SHALL equal the count of vendors with non-empty `findings` (or, when dispatch metadata is provided, the count of `dispatches[].success == true`)
- **AND** `quorum_received` SHALL NOT be silently set equal to `quorum_requested` (the count of vendors dispatched) — operators reading the manifest need to see the actual successful count, not the requested count

#### Scenario: change_id is optional for CLI dispatcher
- **WHEN** the CLI dispatcher (`review_dispatcher.py`) writes a manifest
- **AND** the dispatcher has no `change_id` source (its existing `target` argument is used for generic feature/package identifiers like `cli-dispatch`)
- **THEN** the helper SHALL accept `change_id=None` and the manifest's `change_id` field SHALL be `null`
- **AND** the schema SHALL validate the manifest with `change_id: null`
- **AND** in-process callers (`converge()`) SHALL populate `change_id` since they always have it

#### Scenario: Manifest write is atomic
- **WHEN** the helper writes `review-manifest.json`
- **THEN** the bytes SHALL be written to a temporary path, fsync'd, atomically renamed to the final path, and the parent directory SHALL be fsync'd to persist the directory entry
- **AND** an interrupt or crash mid-write SHALL leave EITHER the previous manifest intact OR a complete new manifest, never a partial file

#### Scenario: Concurrent converge calls use distinct cache directories
- **WHEN** two `converge()` invocations run with different `artifacts_dir` arguments
- **THEN** each invocation SHALL write to its own checkpoint area under its own `artifacts_dir`
- **AND** neither invocation SHALL read or modify the other's checkpoint files

### Requirement: In-Process Converge Checkpoints Before Synthesis

The `converge()` API in `skills/autopilot/scripts/convergence_loop.py` SHALL persist per-vendor findings to disk BEFORE invoking `synthesizer.synthesize()`. The checkpoint SHALL be written for every successful dispatch, regardless of whether synthesis subsequently succeeds. If synthesis raises, the exception SHALL propagate to the caller; this proposal does NOT introduce automatic recovery.

#### Scenario: Successful synthesis path also writes checkpoints
- **WHEN** `converge()` completes a review round (round number `N`) successfully
- **THEN** `<artifacts_dir>/.review-cache/round-N/findings-{vendor}-{review_type}.json` SHALL exist for every vendor that returned findings
- **AND** `<artifacts_dir>/.review-cache/round-N/review-manifest.json` SHALL exist
- **AND** the returned `ConvergenceResult` SHALL have `checkpoint_dir` set to `<artifacts_dir>/.review-cache/round-N/`
- **AND** earlier rounds' checkpoints (`round-1/`, `round-2/`, …) SHALL remain on disk for audit history

#### Scenario: Synthesis failure leaves checkpoint intact and exception propagates
- **WHEN** `synthesizer.synthesize()` raises an exception
- **THEN** the per-vendor finding files SHALL remain on disk
- **AND** `review-manifest.json` SHALL remain on disk
- **AND** `converge()` SHALL re-raise the original synthesis exception (no fallback, no recovery)
- **AND** an operator SHALL be able to manually invoke `consensus_synthesizer.py` against the checkpoint after diagnosing the underlying issue

#### Scenario: Empty review round still produces a manifest
- **WHEN** all vendors return zero findings (or no vendors are reachable)
- **THEN** the checkpoint helper SHALL still write `review-manifest.json`
- **AND** the manifest's `vendors[]` array MAY be empty
- **AND** no per-vendor finding files SHALL be written for vendors that produced no output

#### Scenario: Checkpoint write permission error
- **WHEN** writing checkpoint files fails with `OSError`/`PermissionError` (filesystem full, directory not writable, etc.)
- **THEN** `converge()` SHALL surface the error as a hard failure
- **AND** synthesis SHALL NOT be attempted (the prerequisite for downstream recovery — readable on-disk findings — is impossible)
- **AND** any partially-written per-vendor finding files SHALL be left in place for manual inspection

### Requirement: ConvergenceResult Observability Field

The `ConvergenceResult` dataclass returned by `converge()` SHALL include one new field: `checkpoint_dir: Path | None` (default `None`). The field SHALL be set to the absolute path of the checkpoint directory when the checkpoint write succeeded.

**Why a single field, not two:** an earlier draft proposed a second `synthesis_failed: bool` field, but multi-vendor review caught that the field is unreachable: when synthesis raises, the exception propagates from `converge()` and no `ConvergenceResult` is returned. A boolean flag never set on the success path and never observed on the failure path is dead code. The exception itself is a perfectly observable signal that synthesis failed; callers that need recovery context can read `checkpoint_dir` from a `ConvergenceResult` they constructed themselves before the exception, or simply locate `<artifacts_dir>/.review-cache/` from caller-known state.

#### Scenario: Existing callers see no behavior change
- **WHEN** an existing caller of `converge()` does not read the new field
- **THEN** every previously-passing test SHALL continue to pass
- **AND** the result's other fields (findings, status, iterations, etc.) SHALL retain their prior semantics

#### Scenario: Recovery-aware callers can locate the checkpoint
- **WHEN** a caller checks `result.checkpoint_dir`
- **AND** the checkpoint write succeeded for this invocation
- **THEN** the value SHALL be a `Path` pointing at the absolute path of the checkpoint directory
- **AND** the path SHALL exist on disk

### Requirement: Structured Logging of Synthesis Failures

The system SHALL emit a structured log entry when synthesis fails with a checkpoint present. This makes chronic synthesis failures observable to operators monitoring logs (or downstream log-aggregation systems like the journal) even if no human notices the immediate exception.

The log emission SHALL use Python's standard `logging` module at level `ERROR` with a structured payload via `extra={...}`. The event identity SHALL be carried in BOTH `LogRecord.msg` (so the rendered text is human-readable and greppable) AND in `extra["event"]` (so automated test assertions and log-aggregation filters can match against a stable structured field rather than formatter-dependent rendered text). This proposal does NOT introduce a new HTTP audit endpoint or a new `coordination_bridge` helper; it uses the logging primitive that already exists.

The structured payload SHALL include `event` (stable identifier — `"convergence.synthesis_failed_with_checkpoint"` or `"convergence.checkpoint_write_failed"`), `change_id` (or `null` if not applicable), `review_type`, `original_exception_class`, `original_exception_message`, `checkpoint_dir` (absolute path, post-`Path.resolve()`; or `artifacts_dir` for the checkpoint-write-failed case), and `timestamp` (ISO-8601 UTC).

The log emission SHALL be wrapped in a small helper (`_safe_log_error`) that catches and suppresses any exception from the underlying `logger.error()` call. This is necessary because Python's logging module does NOT absorb exceptions from arbitrary custom handlers — a misconfigured `Handler.emit()` that raises would otherwise mask the original synthesis or checkpoint-write exception that prompted the log call.

A separate log entry — `convergence.checkpoint_write_failed` — SHALL be emitted when the checkpoint write itself fails (OSError/PermissionError before synthesis). Same structured-payload pattern. Uses `artifacts_dir` instead of `checkpoint_dir` (since no checkpoint dir exists in this case).

#### Scenario: Synthesis failure with checkpoint emits structured log entry
- **WHEN** the checkpoint write succeeded AND synthesis raised
- **THEN** exactly one `ERROR`-level log entry SHALL be emitted whose `LogRecord.extra["event"]` equals `"convergence.synthesis_failed_with_checkpoint"`
- **AND** the log entry's structured payload SHALL contain all required fields
- **AND** the original synthesis exception SHALL still propagate to the caller

#### Scenario: Synthesis success emits no log entry
- **WHEN** synthesis completes without raising
- **THEN** NO log entry with `extra["event"] == "convergence.synthesis_failed_with_checkpoint"` SHALL be emitted

#### Scenario: Checkpoint write failure emits a different log entry
- **WHEN** the checkpoint write itself raises (filesystem full, permission denied, etc.) before synthesis is attempted
- **THEN** exactly one `ERROR`-level log entry SHALL be emitted whose `LogRecord.extra["event"]` equals `"convergence.checkpoint_write_failed"`
- **AND** the log entry's structured payload SHALL contain `change_id`, `review_type`, `original_exception_class`, `original_exception_message`, `artifacts_dir`, `timestamp`
- **AND** the OSError/PermissionError SHALL still propagate to the caller

#### Scenario: Logging failure does not mask result
- **WHEN** a custom log handler raises from its `emit()` method during `_safe_log_error()`
- **THEN** the helper SHALL catch and discard the handler's exception
- **AND** `converge()` SHALL still re-raise the original synthesis exception (or original OSError, as appropriate)
- **AND** the helper SHALL NOT log the swallowed handler exception (avoids infinite recursion if THAT handler also fails)

### Requirement: Checkpoint Path Safety

The shared checkpoint helper SHALL guard against unsafe path inputs reaching the filesystem. The two attack surfaces are: (a) the caller-supplied `artifacts_dir` argument, and (b) vendor-supplied `vendor` names that interpolate into per-vendor filenames. Both SHALL be validated before any disk operation.

#### Scenario: artifacts_dir is normalized
- **WHEN** the helper is invoked with an `artifacts_dir` that contains symlinks, `..` segments, or unusual separators
- **THEN** the helper SHALL resolve the path with `Path.resolve(strict=False)` to its canonical absolute form before any read/write
- **AND** the resolved path SHALL be used for all subsequent operations (no string concatenation against the original)

#### Scenario: vendor name with path separators is rejected
- **WHEN** a finding's `vendor` field contains `/`, `\`, `..`, NUL, or any character outside `[A-Za-z0-9_-]`
- **THEN** the helper SHALL reject the finding before any disk write
- **AND** SHALL raise a structured validation error naming the vendor field and the offending characters

#### Scenario: review_type is constrained
- **WHEN** the helper is invoked with a `review_type` value outside `{"plan", "implementation"}`
- **THEN** the helper SHALL reject the invocation before any disk write
- **AND** SHALL raise a structured validation error

#### Scenario: Manifest-referenced paths stay within manifest's directory
- **WHEN** a reader follows `vendors[].findings_path` entries from a manifest
- **THEN** each `findings_path` SHALL be a simple filename (no directory components, no `..`)
- **AND** each resolved file SHALL have a parent directory equal to the manifest's directory (no escape via symlinks)
- **AND** any `findings_path` failing these checks SHALL cause the reader to refuse with a structured error

### Requirement: Lifecycle Skills Use Provider-Neutral Dispatch Terminology

The lifecycle skills called by `/autopilot` SHALL describe phase or task delegation using provider-neutral dispatch terminology rather than Claude-only `Agent(...)` terminology.

This requirement applies to:

- `skills/autopilot/SKILL.md`
- `skills/plan-feature/SKILL.md`
- `skills/implement-feature/SKILL.md`
- `skills/iterate-on-plan/SKILL.md`
- `skills/iterate-on-implementation/SKILL.md`
- `skills/parallel-review-plan/SKILL.md`
- `skills/parallel-review-implementation/SKILL.md`
- `skills/validate-feature/SKILL.md`

#### Scenario: Skill docs do not make Agent the canonical cross-provider path

- **WHEN** lifecycle skill docs are scanned for provider-dispatch instructions
- **THEN** Claude-specific `Agent(...)` references SHALL be labeled as Claude adapter internals or examples
- **AND** the canonical instruction SHALL refer to the provider-neutral dispatch adapter or inline fallback
- **AND** Codex, antigravity, grok, and pi SHALL be described as first-class providers where adapters are configured
- **AND** no lifecycle skill doc SHALL name Gemini or Jules as a dispatch provider

### Requirement: Manual Provider Smoke Path

The system SHALL provide an end-to-end smoke path that can be manually triggered by an operator from a specific agent CLI and verifies `/autopilot` provider-neutral dispatch behavior.

The smoke path SHALL:

- Accept a provider selector restricted to the supported roster (`claude_code`, `codex`, `antigravity`, `grok`, `pi`, `local`).
- Use a fixture or minimal change-id.
- Exercise the same provider model mapping used by real phase dispatch.
- Exercise the provider dispatch adapter in dry-run or real mode.
- Verify normalized `outcome` and `handoff_id` handling.
- Fail if a non-Claude provider receives `opus`, `sonnet`, or `haiku` without explicit mapping.
- Reject `gemini` as an unknown provider selector.

#### Scenario: Codex CLI smoke succeeds

- **WHEN** the operator runs the smoke path with provider `codex` and the smoke reaches the provider dispatch step
- **THEN** the dispatch payload SHALL contain a Codex model ID
- **AND** the dispatch result SHALL normalize to `(outcome, handoff_id)`
- **AND** the smoke SHALL report a pass/fail summary suitable for manual verification

#### Scenario: grok CLI smoke succeeds in configured mode

- **WHEN** the operator runs the smoke path with provider `grok` configured for dry-run or sync CLI mode and the smoke reaches the provider dispatch step
- **THEN** the dispatch payload SHALL contain a grok model ID
- **AND** the dispatch result SHALL normalize to `(outcome, handoff_id)`
- **AND** the smoke SHALL report any adapter limitations as warnings rather than silently skipping the provider

#### Scenario: local smoke succeeds in configured mode

- **WHEN** the operator runs the smoke path with provider `local` in dry-run mode, or in real mode with a reachable endpoint
- **THEN** the dispatch payload SHALL contain a `local` roster model identifier
- **AND** the dispatch result SHALL normalize to `(outcome, handoff_id)`
- **AND** a real-mode run against an unreachable endpoint SHALL report the fallback degradation as the smoke outcome rather than hanging

#### Scenario: Gemini CLI smoke succeeds in configured mode

- **WHEN** the operator runs the smoke path with provider `gemini` and the smoke validates the provider selector
- **THEN** the smoke SHALL reject `gemini` as an unsupported selector before dispatch (the gemini CLI harness is retired)
- **AND** the smoke SHALL report the failure with the supported roster rather than attempting a gemini dispatch

#### Scenario: Retired provider selector is rejected

- **WHEN** the operator runs the smoke path with provider `gemini` and the selector is parsed
- **THEN** the smoke SHALL exit non-zero with an error naming the supported roster
- **AND** it SHALL NOT attempt any dispatch

### Requirement: Local CLI Mutations Require Worktree Isolation

The system SHALL enforce local CLI worktree isolation for repository mutations.
In local CLI execution, every skill phase that creates, modifies, deletes,
formats, commits, pushes, or otherwise mutates repository files or git state
MUST run inside a managed worktree unless it is an explicit sync-point
operation.

#### Scenario: Mutating skill starts from shared checkout

- **WHEN** a local CLI caller invokes a mutating skill from the shared checkout
- **THEN** the skill MUST call `worktree.py setup` before its first write-capable
  step
- **AND** subsequent file writes, generated artifacts, commits, and pushes MUST
  occur inside the resolved worktree
- **AND** the shared checkout outside `.git-worktrees/` MUST remain unchanged

#### Scenario: Mutating skill starts from managed worktree

- **WHEN** a local CLI caller invokes a mutating skill from inside the matching
  managed worktree
- **THEN** the skill MAY continue in that worktree
- **AND** it MUST NOT switch back to the shared checkout for writes

#### Scenario: Isolated harness execution

- **WHEN** `EnvironmentProfile.detect()` reports `isolation_provided=true`
- **THEN** a mutating skill MAY write in the current checkout
- **AND** it MUST NOT create redundant local `.git-worktrees/` state only to
  satisfy the local CLI invariant

### Requirement: Shared Checkout Mutation Policy Guard

The shared skill runtime SHALL provide a reusable checkout mutation policy guard
that mutating skills and scripts can call before writing.

#### Scenario: Local shared checkout is blocked

- **WHEN** `AGENT_EXECUTION_ENV=local` or default local detection applies
- **AND** the current checkout root is not under `.git-worktrees/`
- **AND** the caller does not declare an approved sync-point
- **THEN** the checkout policy guard MUST reject mutation
- **AND** it MUST return a message instructing the caller to enter a managed
  worktree or use a sync-point skill

#### Scenario: Managed worktree is allowed

- **WHEN** local detection applies
- **AND** the current checkout root is under `.git-worktrees/`
- **THEN** the checkout policy guard MUST allow mutation
- **AND** it MUST report the reason as `managed_worktree`

#### Scenario: Sync-point requires explicit declaration

- **WHEN** local detection applies
- **AND** the current checkout is the shared checkout
- **AND** the caller declares `sync_point=true`
- **THEN** the checkout policy guard MAY allow mutation
- **AND** it MUST report the reason as `approved_sync_point`
- **AND** the sync-point skill MUST still run clean-tree and active-agent checks

### Requirement: Artifact-Producing Exploration Uses Worktrees

The `explore-feature` skill MUST distinguish read-only conversational
exploration from artifact-producing exploration.

#### Scenario: Read-only exploration

- **WHEN** `/explore-feature` only reads repository state and returns a
  recommendation in chat
- **THEN** it MAY run from the shared checkout
- **AND** it MUST NOT write files, refresh generated artifacts, create proposals,
  seed coordinator issues, or update issue state

#### Scenario: Artifact-producing exploration

- **WHEN** `/explore-feature` will write `opportunities.json`, refresh
  architecture artifacts, create OpenSpec changes, update docs, seed coordinator
  issues, or persist any other repository artifact
- **THEN** it MUST first enter a managed worktree in local CLI execution
- **AND** it MUST commit and push those artifacts on a feature branch rather than
  writing them to local main

### Requirement: Autopilot Write-Capable Phases Use Worktree Isolation

Autopilot SHALL dispatch every write-capable phase with worktree isolation in
local CLI execution.

#### Scenario: Planning phase writes artifacts

- **WHEN** autopilot runs `PLAN`, `PLAN_ITERATE`, `PLAN_FIX`, or a
  checkpoint-writing `PLAN_REVIEW`
- **THEN** the phase MUST run in a managed worktree or isolated harness checkout
- **AND** plan artifacts MUST land on the feature branch

#### Scenario: Implementation phase writes artifacts

- **WHEN** autopilot runs `IMPLEMENT`, `IMPL_ITERATE`, `IMPL_FIX`, or a
  checkpoint-writing `IMPL_REVIEW`
- **THEN** the phase MUST run in a managed worktree or isolated harness checkout
- **AND** implementation artifacts MUST land on the feature branch

#### Scenario: Validation phase writes artifacts

- **WHEN** autopilot runs `VALIDATE`, `VAL_FIX`, or an artifact-writing
  `VAL_REVIEW`
- **THEN** validation reports, evidence, and fixes MUST be written in a managed
  worktree or isolated harness checkout
- **AND** those artifacts MUST be reviewable in the PR

### Requirement: Quick Tasks Are Read-Only Unless Isolated

The `quick-task` skill MUST NOT run read-write vendor work against the shared
checkout in local CLI execution.

#### Scenario: Quick task has no write isolation

- **WHEN** a quick task is dispatched from the shared checkout in local CLI
  execution
- **THEN** the task MUST be read-only
- **AND** the vendor prompt MUST forbid file writes, commits, pushes, and
  generated artifacts

#### Scenario: Quick task needs writes

- **WHEN** the operator requests a quick task that may modify files
- **THEN** the skill MUST create or enter a managed worktree first
- **AND** the task MUST push changes on a branch for PR review

### Requirement: Main Receives Work Through PR Sync Points

The system SHALL route completed local CLI work to main through PR sync points.
In local CLI execution, completed planning, implementation, fix, validation, and
artifact-generation work MUST reach main only through PR review followed by an
explicit sync-point operation.

A sync-point operation SHALL be explicitly user-invoked by default. A sync-point
skill MAY instead run as a scheduled invocation only under a sync window that the
repository's trust posture contract (`TRUST_POSTURE.md`, `sync_windows`) explicitly
declares and that lists that skill. A scheduled invocation SHALL NOT relax the
clean-tree check, the active-agent guard, or any validation gate.

#### Scenario: Plan refinement completes

- **WHEN** `/iterate-on-plan` updates proposal, design, task, contract, or spec
  artifacts
- **THEN** it MUST commit those updates on the feature branch in a worktree
- **AND** it MUST NOT commit directly to local main

#### Scenario: Sync-point skill touches main

- **WHEN** `/merge-pull-requests`, `/update-specs`, or the main-touching portion
  of `/cleanup-feature` modifies the shared checkout
- **THEN** the skill MUST be explicitly user-invoked, or run as a scheduled
  invocation authorized by a declared sync window
- **AND** it MUST verify a clean working tree
- **AND** it MUST verify that no active agents hold non-stale worktrees unless
  the operator explicitly uses a force escape hatch

#### Scenario: Scheduled invocation names a window and passes authorization first

- **WHEN** a scheduler or any other non-user trigger starts a sync-point skill
- **THEN** the trigger MUST name a sync window id, and MUST NOT start the skill
  without one
- **AND** the skill MUST call the trust posture sync-window authorization check
  before any other work, including PR discovery, remediation, branch writes, or
  any other externally visible side effect
- **AND** when that check fails the skill MUST stop without performing any of
  that work and without touching main
- **AND** the trigger MUST start the skill only at times the window's declared
  `cadence` permits; computing fire times and their tolerance is the
  scheduler's responsibility

#### Scenario: No sync window declared keeps the user-invoked default

- **WHEN** the trust posture contract is absent, or declares no `sync_windows`
- **AND** a scheduler or any other non-user trigger starts a sync-point skill
- **THEN** the sync-window authorization check MUST fail for every window id
- **AND** the skill MUST stop without touching main
- **AND** user invocation MUST remain the only path by which the skill can
  touch main

#### Scenario: Scheduled invocation names an undeclared window or skill

- **WHEN** a scheduled invocation names a sync window id that the trust posture
  does not declare, or names a window that does not list the invoked skill
- **THEN** the skill MUST refuse to touch main
- **AND** it MUST report which declaration was missing

#### Scenario: Scheduled invocation keeps the guards unchanged

- **WHEN** a sync-point skill runs as a scheduled invocation under a declared
  sync window
- **THEN** it MUST run the same clean-tree check and active-agent guard as a
  user-invoked run
- **AND** it MUST NOT use the force escape hatch, which remains available only
  to an explicit operator
- **AND** when an active agent holds a non-stale worktree it MUST stop without
  touching main

#### Scenario: Scheduled invocation keeps validation gates unchanged

- **WHEN** a sync-point skill runs as a scheduled invocation under a declared
  sync window
- **THEN** every validation gate, CI check, and readiness verdict that a
  user-invoked run requires before merging MUST still be required
- **AND** a PR that fails any of them MUST NOT be merged by the scheduled run

#### Scenario: Scheduled invocation is bounded by the window's sources and ceiling

- **WHEN** a sync-point skill runs as a scheduled invocation under a declared
  sync window
- **THEN** whenever it selects, remediates, or merges pull requests, it MUST
  act only on pull requests whose origin is listed in the window's
  `allowed_sources`
- **AND** it MUST NOT merge unattended a pull request whose kind exceeds the
  window's `auto_merge_ceiling`, or whose kind cannot be classified
- **AND** a window whose `auto_merge_ceiling` is `none` MUST NOT merge any pull
  request unattended

#### Scenario: Sync window does not override gate dispositions

- **WHEN** a sync-point skill runs as a scheduled invocation under a declared
  sync window
- **THEN** the window's authorization MUST be treated as necessary but not
  sufficient
- **AND** the window MUST NOT change any trust posture gate disposition; every
  gate that applies to the scheduled action MUST be evaluated exactly as it
  would be without the window
- **AND** a gate that resolves to `block` MUST stop the scheduled run's action
- **AND** which gates apply to a scheduled sync-point action is defined by the
  change that adds that scheduled caller (`ri-12` headless merge, `ri-13`
  drain); this requirement defines no new gate applicability

### Requirement: Engineering Methodology Skill Suite

The skills system SHALL provide a methodology layer of ten new skills under `skills/<name>/`, each ported from the public `addyosmani/agent-skills` repository and adapted to our frontmatter schema and Python-first stack. Each new skill SHALL be installable via the existing `skills/install.sh` auto-discovery mechanism (any directory containing `SKILL.md` is installed).

The ten new skills and their `user_invocable` assignments SHALL be:

| Skill | `user_invocable` |
|---|---|
| `test-driven-development` | `true` |
| `debugging-and-error-recovery` | `true` |
| `context-engineering` | `false` |
| `source-driven-development` | `false` |
| `performance-optimization` | `true` |
| `frontend-ui-engineering` | `true` |
| `api-and-interface-design` | `true` |
| `browser-testing-with-devtools` | `false` |
| `deprecation-and-migration` | `true` |
| `documentation-and-adrs` | `true` |

Each new skill SHALL preserve the original JS/TS examples from the source repository and SHALL include Python/pytest/FastAPI/pydantic equivalents alongside, never in place.

#### Scenario: New methodology skill is auto-discovered

**WHEN** `skills/install.sh` runs against a target directory
**THEN** each of the ten new skills SHALL be installed under `.claude/skills/<name>/` and `.agents/skills/<name>/`
**AND** the installed `SKILL.md` SHALL contain the original JS/TS examples
**AND** the installed `SKILL.md` SHALL contain at least one Python equivalent example per top-level technique section

#### Scenario: user_invocable assignment is honored by skill discovery

**WHEN** an agent enumerates user-invocable skills
**THEN** the seven skills assigned `user_invocable: true` SHALL appear in the slash-command palette
**AND** the three skills assigned `user_invocable: false` SHALL NOT appear in the slash-command palette
**AND** the three orchestrator-loaded skills SHALL still be loadable by other skills via the `Skill` tool or by direct file read

#### Scenario: Frontmatter schema preserved

**WHEN** any new methodology skill is loaded
**THEN** its YAML frontmatter SHALL conform to the existing schema: required `name`, `description`, `category`, `tags`, `triggers`; optional `user_invocable`, `requires`, `related`
**AND** the minimal `name + description` form used by the source repository SHALL NOT be adopted

---

### Requirement: Common Tail Block Convention for User-Invocable Skills

Every skill where `user_invocable: true` SHALL end its `SKILL.md` with three sub-sections in this exact order:

1. `## Common Rationalizations` — a Markdown table with two columns: "Rationalization" and "Why it's wrong"
2. `## Red Flags` — a bulleted list of observable signals indicating the skill is being violated
3. `## Verification` — a numbered checklist a reviewer or agent runs to confirm the skill was applied

The convention SHALL apply to:
- The three pilot skills: `simplify-implementation`, `bug-scrub`, `tech-debt-analysis`
- The ten new methodology skills (built in from day one)
- The eight ADAPT-target skills modified by this change: `implement-feature`, `parallel-review-plan`, `parallel-review-implementation`, `simplify-implementation` (already pilot), `security-review`, `plan-feature`, `cleanup-feature`, `merge-pull-requests`, `explore-feature`

Skills with `user_invocable: false` (infrastructure skills) SHALL be exempt.

A canonical template SHALL exist at `skills/references/skill-tail-template.md` for new skill authors to copy-paste.

#### Scenario: User-invocable skill ships tail block

**WHEN** any user-invocable skill is read
**THEN** its `SKILL.md` SHALL contain `## Common Rationalizations`, `## Red Flags`, and `## Verification` sections
**AND** the three sections SHALL appear in that exact order
**AND** the `## Common Rationalizations` table SHALL contain at least three rows
**AND** the `## Red Flags` list SHALL contain at least three bullets
**AND** the `## Verification` checklist SHALL contain at least three numbered items

#### Scenario: Infrastructure skill is exempt

**WHEN** a skill with `user_invocable: false` is read
**THEN** the tail block sections MAY be omitted without violating the convention

#### Scenario: Tail-block template is available

**WHEN** an author copies `skills/references/skill-tail-template.md`
**THEN** the template SHALL contain placeholders for all three sections
**AND** the template SHALL include at least one filled-in example per section

---

### Requirement: Shared References Library

The skills system SHALL provide a shared `skills/references/` directory containing reusable Markdown documents that multiple skills cite. The directory SHALL ship with at least these four files at the time of this change:

- `security-checklist.md`
- `performance-checklist.md`
- `accessibility-checklist.md`
- `testing-patterns.md`

Plus the `skill-tail-template.md` introduced in the tail block requirement.

The `skills/references/` directory SHALL NOT contain a `SKILL.md` and SHALL NOT be treated as a skill by `install.sh`. It SHALL be installed alongside skills (rsynced into `.claude/skills/references/` and `.agents/skills/references/`) so that skills referencing relative paths like `references/security-checklist.md` resolve correctly at runtime.

#### Scenario: References library installed alongside skills

**WHEN** `skills/install.sh` runs in `--mode rsync`
**THEN** `skills/references/` SHALL be synced to `.claude/skills/references/` and `.agents/skills/references/`
**AND** the four checklist files SHALL exist at the destinations
**AND** `skill-tail-template.md` SHALL exist at the destinations

#### Scenario: References library is not auto-discovered as a skill

**WHEN** `skills/install.sh` enumerates skill directories
**THEN** `skills/references/` SHALL NOT be treated as a skill
**AND** the install.sh skill discovery loop SHALL skip the `references/` subdirectory

#### Scenario: Cross-skill reference resolves

**WHEN** a skill's `SKILL.md` cites `references/security-checklist.md`
**THEN** the file SHALL exist at the cited path relative to the installed skill's parent directory

---

### Requirement: `related:` Frontmatter Key

The skill frontmatter schema SHALL accept an optional `related:` key whose value is a YAML list of skill names. The key SHALL follow the same conventions as the existing `requires:` key and SHALL NOT change the meaning or behavior of any other frontmatter key.

The `related:` key SHALL declare cross-references for graph rendering and discovery; it SHALL NOT impose a hard dependency at runtime (unlike `requires:`).

`skills/install.sh` SHALL validate that every entry in any skill's `related:` list points to a skill directory that exists in `skills/`. If a `related:` entry references a non-existent skill, `install.sh` SHALL emit a warning but SHALL NOT fail the install.

#### Scenario: related key is parsed without breaking existing frontmatter

**WHEN** a skill's frontmatter declares `related: [test-driven-development, debugging-and-error-recovery]`
**THEN** the YAML SHALL parse without error
**AND** the existing keys (`name`, `description`, `category`, `tags`, `triggers`, `user_invocable`, `requires`) SHALL retain their meaning

#### Scenario: install.sh warns on unknown related target

**WHEN** a skill declares `related: [nonexistent-skill]`
**AND** `skills/install.sh` runs
**THEN** install.sh SHALL emit a warning naming the source skill and the unknown target
**AND** install.sh SHALL exit with status 0 (warning, not error)

#### Scenario: related key is optional

**WHEN** a skill omits the `related:` key
**THEN** install.sh SHALL not emit any warning
**AND** the skill SHALL install normally

---

### Requirement: Content-Invariant Test Framework for Skills

The skills test suite SHALL include a shared test framework at `skills/tests/_shared/conftest.py` that provides reusable assertions for skill quality invariants. The framework SHALL expose at minimum:

- `assert_frontmatter_parses(skill_path)` — YAML frontmatter loads without error
- `assert_required_keys_present(skill_path)` — `name`, `description`, `category`, `tags`, `triggers` are all present
- `assert_references_resolve(skill_path)` — every `references/<file>.md` cited in the SKILL.md body exists
- `assert_related_resolve(skill_path)` — every entry in the `related:` list points to an existing skill directory
- `assert_tail_block_present(skill_path)` — only when `user_invocable: true`, the three tail-block sections exist in correct order

Each new and adapted skill SHALL ship with a test file `skills/tests/<skill-name>/test_skill_md.py` invoking these assertions for that skill. `skills/pyproject.toml`'s `[tool.pytest.ini_options]` `testpaths` SHALL list every new test directory.

#### Scenario: Frontmatter parse failure is caught by tests

**WHEN** any new or adapted SKILL.md has malformed YAML frontmatter
**AND** `skills/.venv/bin/python -m pytest skills/tests/<skill-name>/` runs
**THEN** the test SHALL fail with a clear error message identifying the parse error

#### Scenario: Missing tail block is caught for user-invocable skills

**WHEN** a user-invocable skill's SKILL.md is missing any of the three tail-block sections
**AND** the test suite runs
**THEN** `assert_tail_block_present` SHALL fail with a message naming the missing section

#### Scenario: Reference cross-link rot is caught

**WHEN** a SKILL.md cites `references/security-checklist.md`
**AND** the file is removed or renamed
**AND** the test suite runs
**THEN** `assert_references_resolve` SHALL fail with a message naming the unresolved citation

#### Scenario: Test paths registered in pyproject

**WHEN** `cd skills && uv run pytest --collect-only` runs
**THEN** every new and adapted skill's test directory SHALL be collected
**AND** the collection SHALL include at least 18 new test directories (10 new skills + 8 ADAPT targets)

---

### Requirement: Pattern-Extraction Adaptations to Existing Skills

Eight existing skills SHALL be edited to incorporate specific patterns extracted from external methodology skills. Each ADAPT edit SHALL be combined in a single edit pass with the addition of the tail-block convention to that skill (avoiding double-touching files).

The eight adaptations SHALL be:

| Local skill modified | Patterns added |
|---|---|
| `implement-feature` | "Rules 0–5" framing; `NOTICED BUT NOT TOUCHING:` template injected into work-package execution prompts |
| `parallel-review-plan` and `parallel-review-implementation` | 5-axis review schema (Correctness / Readability / Architecture / Security / Performance); 5 severity prefixes (Critical / Nit / Optional / FYI / none) |
| `simplify-implementation` | Chesterton's Fence pre-check; "Rule of 500" trigger; pattern catalog |
| `security-review` | Three-tier boundary system; OWASP Top 10 prevention rules — added as a "preventive mode" alongside the existing scanner runner |
| `plan-feature` | XS/S/M/L/XL task sizing; "title contains 'and' → split signal"; explicit checkpoint cadence |
| `cleanup-feature` | 5%→25%→50%→100% staged rollout sequence; rollback triggers; pre-launch checklist phase |
| `merge-pull-requests` and `CLAUDE.md` | Save Point Pattern; Change Summary template (CHANGES MADE / DIDN'T TOUCH / CONCERNS) |
| `explore-feature` | "How Might We" reframing; 8 ideation lenses; explicit `NOT DOING:` list |

#### Scenario: implement-feature contains scope-discipline template

**WHEN** `implement-feature/SKILL.md` is read
**THEN** it SHALL contain a `NOTICED BUT NOT TOUCHING:` template
**AND** it SHALL contain a Rules 0–5 framing section

#### Scenario: simplify contains Chesterton's Fence pre-check

**WHEN** `simplify-implementation/SKILL.md` is read
**THEN** it SHALL contain a section titled "Chesterton's Fence" or referencing the pre-simplification questions
**AND** it SHALL contain a "Rule of 500" trigger description

#### Scenario: security-review contains preventive mode

**WHEN** `security-review/SKILL.md` is read
**THEN** it SHALL contain a section describing a preventive review mode using the three-tier boundary system
**AND** the existing scanner-runner mode SHALL remain documented

---

### Requirement: Review Findings Schema Extension

The schema at `openspec/schemas/review-findings.schema.json` (mirrored at
`skills/parallel-infrastructure/install_assets/openspec/schemas/review-findings.schema.json`
and inlined in `agent-coordinator/agents.yaml`) SHALL encode an 8-axis review
categorization and the 5 severity prefixes.

The schema SHALL define:

- An `axis` field on each finding with enum values: `correctness`, `readability`,
  `architecture`, `security`, `performance`, `observability`, `resilience`,
  `compatibility`
- A `severity` field on each finding with enum values: `critical`, `nit`, `optional`,
  `fyi`, `none`

Both fields SHALL be required for new findings. Findings produced before this change
SHALL be migratable by setting `axis: "correctness"` and `severity: "fyi"` as defaults.
All copies of the schema (canonical, install-assets mirror, `agents.yaml` inline) SHALL
carry the identical enum.

#### Scenario: New finding includes axis and severity

**WHEN** a parallel-review skill produces a finding
**THEN** the finding JSON SHALL include both `axis` and `severity` fields
**AND** the values SHALL match the schema enums

#### Scenario: NFR axes accepted by the schema

**WHEN** a finding with `axis` set to `observability`, `resilience`, or `compatibility`
is validated against the schema
**THEN** validation SHALL pass

#### Scenario: Schema validation rejects missing fields

**WHEN** a finding without `axis` or `severity` is validated against the updated schema
**THEN** validation SHALL fail with a clear error identifying the missing field

#### Scenario: Existing schema fields preserved

**WHEN** the updated schema is loaded
**THEN** all pre-existing required fields SHALL remain required
**AND** all pre-existing enum values SHALL remain valid

#### Scenario: Schema copies stay identical

**WHEN** the canonical schema, the install-assets mirror, and the `agents.yaml` inline
copy are compared
**THEN** their `axis` and `severity` enums SHALL be identical

### Requirement: Priorities Run-ID Format

The `prioritize-proposals` skill SHALL identify each run by a deterministic `run_id` of the form `<YYYY-MM-DD>-HHMMSS-<short-git-sha>`, where `<short-git-sha>` is the first 7 characters of `HEAD`. This run-id SHALL appear in the dated directory name AND in the `run_id` field of the artifact header on `report.json`.

#### Scenario: Run-id construction

- **WHEN** the skill starts a run at UTC `2026-06-10T14:30:52Z` with `HEAD = a93fe59a8b...`
- **THEN** the run-id SHALL be `2026-06-10-143052-a93fe59`
- **AND** the dated directory SHALL be `openspec/priorities/2026-06-10-143052-a93fe59/`
- **AND** the `run_id` field in `report.json`'s header block SHALL be `2026-06-10-143052-a93fe59`

#### Scenario: Run-id stability under reruns

- **WHEN** the same skill invocation is retried after a transient failure
- **THEN** a fresh run-id MUST be generated using the *current* UTC second and HEAD
- **AND** the failed run's directory MUST NOT be reused (a new directory MUST be created)

### Requirement: Mandatory Artifact Header on Report JSON

Every `report.json` written by `prioritize-proposals` SHALL begin with a top-level `_header` object carrying the mandatory event-artifact header fields. The header schema SHALL match the codeviz event-artifact convention: `schema_version`, `generated_at`, `git_sha`, `generator`, `run_id`, `event_kind`. Until `skills/shared/artifact_header.py` is available (codeviz roadmap), this skill SHALL construct the header inline via a small private helper.

#### Scenario: Header fields populated

- **WHEN** `report.json` is written
- **THEN** the top-level `_header` object SHALL contain:
  - `schema_version` (integer, currently `1`)
  - `generated_at` (ISO-8601 UTC timestamp with `Z` suffix)
  - `git_sha` (full 40-character SHA of HEAD at run time)
  - `generator` (string, format `"prioritize-proposals@<version>"`)
  - `run_id` (string matching the dated-directory run-id)
  - `event_kind` (string, `"priorities-report"`)

#### Scenario: Header migration to shared helper

- **WHEN** `skills/shared/artifact_header.py` becomes available in a future change
- **THEN** `prioritize-proposals` SHALL migrate to that helper without changing the on-disk header schema
- **AND** existing dated artifacts SHALL remain readable without rewriting

### Requirement: Priorities Retention Policy

The `prioritize-proposals` skill SHALL keep the most recent `N` dated directories in `openspec/priorities/` (default `N=30`, overridable via `--retain N`). Directories that fall outside the retention window SHALL be moved to `openspec/priorities/archive/` rather than deleted. The retention scan SHALL run after each successful write of a new dated artifact directory.

#### Scenario: Default retention preserves 30 most recent

- **GIVEN** `openspec/priorities/` contains 31 dated directories
- **WHEN** `/prioritize-proposals` is invoked with no `--retain` flag
- **THEN** after writing the new run, exactly 30 directories SHALL remain in `openspec/priorities/`
- **AND** the oldest one SHALL be moved to `openspec/priorities/archive/`

#### Scenario: Custom retention

- **GIVEN** `openspec/priorities/` contains 11 dated directories
- **WHEN** `/prioritize-proposals --retain 5` is invoked
- **THEN** after writing the new run, exactly 5 directories SHALL remain in `openspec/priorities/`
- **AND** 7 directories SHALL have been moved to `openspec/priorities/archive/` (the 6 oldest existing + the newly-bumped-out one)

#### Scenario: Archive accumulates, never deletes

- **WHEN** a directory is moved to `openspec/priorities/archive/`
- **THEN** the skill SHALL NOT subsequently delete it
- **AND** the archive subdirectory SHALL preserve the original `<YYYY-MM-DD>-HHMMSS-<short-git-sha>/` directory name

### Requirement: Pre-Migration Header Allowance

Dated directories created before this change shipped (i.e., the one-time legacy migration entry at `openspec/priorities/2026-05-04-legacy/`) MAY omit the mandatory `_header` block on their `report.json`. The skill MUST NOT fail when reading or listing such entries, and any future header-validation lint SHALL whitelist the literal directory name `2026-05-04-legacy`.

#### Scenario: Legacy entry is readable

- **GIVEN** `openspec/priorities/2026-05-04-legacy/report.md` exists from the one-time migration
- **WHEN** a future tool enumerates the priorities tree
- **THEN** the legacy entry SHALL be listed normally
- **AND** any header-presence check SHALL skip directories whose name matches the literal string `2026-05-04-legacy`

### Requirement: Install Payload Dependency Closure

The install payload SHALL be closed over runtime code and documentation references. Validation MUST inspect direct imports, computed `sys.path` additions, fixed `parents[N]` traversal, subprocess import strings, shell commands, hook commands, and local Markdown links.

#### Scenario: Coordinator internals are referenced directly
- **WHEN** a shipped Python file imports `src.*`, adds `agent-coordinator` to `sys.path`, or executes a subprocess importing coordinator internals
- **THEN** dependency-direction validation SHALL fail
- **AND** require use of an installed helper or the public HTTP/MCP coordination boundary

#### Scenario: Optional coordinator integration is unavailable
- **WHEN** a consumer runs a skill without a local coordinator source checkout
- **THEN** the skill SHALL use HTTP, MCP, or `coordination-bridge` when coordinator behavior is requested
- **AND** documented optional behavior SHALL degrade cleanly when those public interfaces are unavailable

### Requirement: Consumer-Layout Regression Gate

CI SHALL install the complete distribution into an isolated temporary consumer and run blocking portability probes over the installed output. The probes SHALL include `merge-pull-requests/scripts/discover_prs.py`, `parallel-infrastructure/scripts/result_validator.py`, and `autopilot/scripts/smoke_provider_dispatch.py`, and SHALL scan the complete payload rather than only changed files.

#### Scenario: Known regression entry points are portable
- **WHEN** the clean-consumer regression test runs after installation
- **THEN** the three known regression entry points SHALL import or return help successfully without `agent-coordinator/src`
- **AND** PR classification behavior SHALL remain consistent between skill and coordinator consumers

#### Scenario: A future unchanged-file violation exists
- **WHEN** a non-portable reference exists in a shipped file not touched by the current commit
- **THEN** the full-payload gate SHALL still detect and report it
- **AND** CI SHALL fail until the dependency is shipped, replaced, documented as consumer-owned, or excluded from distribution

### Requirement: Install Manifest Completeness

`install.sh` SHALL expose or derive a deterministic manifest containing selected skills, shared libraries, reference libraries, and installed OpenSpec assets. Every shipped runtime reference SHALL resolve within that manifest or to a declared external/consumer-owned prerequisite.

#### Scenario: Distributable skill has complete closure
- **WHEN** a skill is selected for consumer installation
- **THEN** its scripts, local references, cross-skill dependencies, and required shared helpers SHALL be present after sync
- **AND** manifest validation SHALL pass before installation is considered successful

#### Scenario: Skill is intentionally repository-scoped
- **WHEN** a skill cannot provide meaningful behavior outside the source repository
- **THEN** it SHALL be explicitly marked non-distributable with a tested rationale
- **AND** `install.sh` SHALL omit it rather than installing a broken runtime copy

### Requirement: Portable Configuration Discovery

Shipped skills SHALL prefer explicit paths, environment variables, and public HTTP/MCP configuration over source-repository defaults. Local `agent-coordinator/agents.yaml`, `.secrets.yaml`, `.venv`, compose files, and Makefile targets MAY be optional compatibility fallbacks but MUST NOT be required for import, help output, or documented baseline behavior.

#### Scenario: Explicit consumer configuration is provided
- **WHEN** a consumer provides `AGENTS_YAML`, an explicit compose file, secrets path, or public coordinator endpoint
- **THEN** the skill SHALL use that configuration without searching for a bundled coordinator source tree
- **AND** its entry point SHALL remain importable before the configured external resource is contacted

#### Scenario: Source-repository fallback is absent
- **WHEN** no explicit configuration and no source-repository fallback exists
- **THEN** the skill SHALL emit an actionable missing-configuration diagnostic or disable only the optional feature
- **AND** SHALL NOT fail with `ModuleNotFoundError` or a fabricated repository path

### Requirement: Work Package Context Impact Declaration

A work package SHALL be able to declare, in an optional `context_impact` block,
which derived project-context surfaces it may affect. The declaration SHALL name
zero or more of the six canonical surfaces `capabilities`, `apis`,
`architecture`, `decisions`, `documentation`, and `semantic_code`, each of which
SHALL correspond to the producer or skill that canonically owns it.

<!-- Scenario ID: skill-workflow.context-impact-schema -->
#### Scenario: Schema accepts a context impact declaration

- **WHEN** a `work-packages.yaml` declares `context_impact.surfaces` on a package
- **THEN** `work-packages.schema.json` SHALL validate the document
- **AND** SHALL reject any surface name outside the six canonical surfaces
- **AND** SHALL require `surfaces` whenever the `context_impact` block is present

<!-- Scenario ID: skill-workflow.context-impact-optional -->
#### Scenario: Existing work packages remain valid

- **WHEN** a `work-packages.yaml` omits `context_impact` on every package
- **THEN** the schema SHALL validate the document unchanged
- **AND** no existing required field SHALL gain or lose a constraint

### Requirement: Undeclared Context Impact Detection

The system SHALL infer the context surfaces a work package affects from its
changed files and the change's declared contract files, independently of what the
package declared. Inference SHALL use a reviewable glob rule table, SHALL
consider only changed files matching the package's `scope.write_allow`, and SHALL
NOT depend on file modification times.

<!-- Scenario ID: skill-workflow.context-impact-inference -->
#### Scenario: Changed files imply surfaces

- **WHEN** the detector is given a package's `scope.write_allow` and the branch's
  changed files
- **THEN** it SHALL return the set of surfaces implied by the matching files
- **AND** SHALL exclude changed files that fall outside `scope.write_allow`
- **AND** SHALL imply `apis` when a changed file is listed in
  `contracts.openapi.files`

<!-- Scenario ID: skill-workflow.context-impact-rule-integrity -->
#### Scenario: Rule table integrity is enforced

- **WHEN** the rule table is loaded
- **THEN** loading SHALL fail when a rule names a surface outside the six
  canonical surfaces
- **AND** SHALL fail when the rule file is missing rather than infer an empty
  rule set

### Requirement: Context Impact Validation Gate

Validation SHALL fail when a work package that declares a `context_impact` block
omits a surface the detector implies, unless an approved rationale is recorded for
that surface. A rationale SHALL carry a non-empty reason and a non-empty
`approved_by` attribution.

<!-- Scenario ID: skill-workflow.context-impact-undeclared -->
#### Scenario: Undeclared implied surface fails validation

- **WHEN** a package declares `context_impact` and the detector implies a surface
  absent from `surfaces` with no rationale for it
- **THEN** the gate SHALL report that package as `undeclared`, naming the surface
  and the changed files that implied it
- **AND** SHALL exit non-zero

<!-- Scenario ID: skill-workflow.context-impact-rationale -->
#### Scenario: Approved rationale permits omission

- **WHEN** a package records a rationale with a non-empty `approved_by` for an
  implied but undeclared surface
- **THEN** the gate SHALL report that surface as `rationalized` and SHALL exit
  zero
- **AND** SHALL report a rationale for a surface the detector does not imply as
  `spurious_rationale` and exit non-zero

<!-- Scenario ID: skill-workflow.context-impact-empty-declaration -->
#### Scenario: An empty surface list is a strict assertion

- **WHEN** a package declares `context_impact.surfaces` as an empty list
- **THEN** the gate SHALL treat any implied surface as `undeclared`
- **AND** SHALL NOT treat the package as unmigrated

### Requirement: Context Impact Migration Compatibility

A work package that omits `context_impact` entirely SHALL receive an explicit
`unmigrated` compatibility result rather than a failure. The result SHALL name
the surfaces the detector inferred so the declaration can be adopted mechanically,
and a `--strict-legacy` mode SHALL promote `unmigrated` to a failure.

<!-- Scenario ID: skill-workflow.context-impact-unmigrated -->
#### Scenario: Legacy package reports a compatibility result

- **WHEN** a package without a `context_impact` block has implied surfaces
- **THEN** the gate SHALL report it as `unmigrated` with the inferred surface list
- **AND** SHALL exit zero in the default mode
- **AND** SHALL exit non-zero when `--strict-legacy` is requested

### Requirement: Declared Package Scopes Available To Context Consumers

The system SHALL expose each work package's resolved read scope so downstream
semantic indexing and context injection query the planner's declared boundaries
rather than re-deriving them. Resolution SHALL return the package's
`scope.read_allow` and `scope.deny` globs, with `deny` taking precedence.

<!-- Scenario ID: skill-workflow.context-impact-index-scopes -->
#### Scenario: Resolved scopes are queryable

- **WHEN** a caller resolves the index scopes for a work package
- **THEN** the result SHALL contain the package's `read_allow` and `deny` globs
- **AND** a path matching both SHALL resolve as denied
- **AND** resolution SHALL NOT introduce a second copy of the globs in the schema

### Requirement: Simplify Skill Behavior-Preservation Contract

The `simplify-implementation` skill SHALL preserve observable behavior of the code under edit. Before modifying production source, the skill SHALL apply a **coverage gate**:

1. Identify the behavioral surface (public inputs, outputs, errors, and side-effect ordering relevant to the candidate change).
2. Determine whether existing **state-based** tests pin that surface.
3. If the surface is not pinned, the skill SHALL write **characterization tests** that pass against the **current** code (green-on-baseline), commit them separately (conventional `test` type), and only then apply simplifications.

Simplification commits SHALL NOT modify test expectation bodies (`assert` / `expect` arguments or equivalent) to make the suite pass. If expectations must change for the suite to pass, the simplification SHALL be reverted and re-evaluated — the change is treated as a behavior change outside this skill's scope.

The skill SHALL perform **dual-run verification**: the selected test suite SHALL pass on the pre-simplify baseline tip and on the post-simplify tip. Primary invoke remains `/simplify-implementation`; invocation SHALL remain operator-manual (not default-enabled in autopilot).

#### Scenario: Unpinned surface blocks production edits

- **GIVEN** a module with no tests covering the function under consideration
- **WHEN** an agent runs `/simplify-implementation` on that module
- **THEN** the agent SHALL write characterization tests that pass on the baseline code before editing production source
- **AND** the characterization tests SHALL be committed separately from refactor commits

#### Scenario: Assertion mutation is rejected

- **GIVEN** a simplification that changes return values or error messages
- **WHEN** existing tests fail unless their expectations are edited
- **THEN** the agent SHALL revert the simplification
- **AND** SHALL NOT land expectation-body edits as part of the simplify workflow

#### Scenario: Dual-run proves preservation

- **GIVEN** characterization coverage (existing or newly added) for the surface
- **WHEN** simplifications are complete
- **THEN** the test suite SHALL pass on the commit immediately before the first simplify production edit
- **AND** the test suite SHALL pass on HEAD after all simplify commits

#### Scenario: Manual invocation only

- **GIVEN** an autopilot or implement-feature run
- **WHEN** no operator explicitly requests `/simplify-implementation`
- **THEN** the orchestrator SHALL NOT automatically run a simplify phase by default

---

### Requirement: Simplify Pattern Catalog Includes Isomorphic DRY

The `simplify-implementation` skill's pattern catalog SHALL include, in addition to local clarity patterns (guard clauses, extract helpers from long functions, nested ternaries, boolean flag splits, domain naming, premature-abstraction inline):

- **Isomorphic extract** — structural duplication across call sites collapsed into a shared helper without changing observable behavior, only when characterization tests pin all rewritten sites
- **Dead code removal** — unreachable or unreferenced code removed only after Chesterton's Fence and call-graph/test evidence
- **Redundant intermediate** — pure-forwarding wrappers inlined when they add no policy and are not a public or documented extension point

Large structural changes remain subject to the Rule of 500 (≤500 lines and ≤5 files by hand, else automate or split, else escalate to `/plan-feature`).

#### Scenario: Isomorphic extract requires pinned sites

- **GIVEN** the same multi-line structural block in two modules
- **WHEN** the agent extracts a shared helper
- **THEN** characterization or existing behavioral tests SHALL cover both call sites before the extract lands
- **AND** the suite SHALL remain green without expectation edits

---

### Requirement: Simplify Mechanical Helper Scripts

The `simplify-implementation` skill SHALL ship optional helper scripts under `skills/simplify-implementation/scripts/`:

| Script | Behavior |
|---|---|
| `check_scope.py` | Compares a git diff range to the Rule of 500 / 5-file limit; exits non-zero when exceeded unless `--allow-codemod` is set |
| `check_test_contract.py` | Examines a git diff for changes to assertion/expect bodies in test paths; exits non-zero when expectation bodies change |
| `verify_behavior_preservation.py` | Runs a configured test command at a baseline ref and at HEAD (or records dual-run results); writes a machine-readable report |

Scripts SHALL be invocable via `<skill-base-dir>/scripts/...` and MUST NOT require agent-coordinator. The skill remains valid when scripts are unavailable; Verification SHOULD recommend running them when git history is present.

#### Scenario: Scope check fails oversized manual diff

- **GIVEN** a diff touching more than 5 files or more than 500 lines
- **WHEN** `check_scope.py` runs without `--allow-codemod`
- **THEN** the process exits non-zero
- **AND** the message references Rule of 500

#### Scenario: Test contract check fails expectation edits

- **GIVEN** a diff that changes `assert result == 1` to `assert result == 2` in a test file
- **WHEN** `check_test_contract.py` runs on that diff
- **THEN** the process exits non-zero

---

### Requirement: Tech-Debt Remediation Routing to Simplify

The `tech-debt-analysis` skill SHALL document remediation routing for findings:

- Local complexity / nesting / naming / local duplication → recommend `/simplify-implementation`
- Hub nodes, high coupling, large extract-class work → recommend `/plan-feature`
- Zombie or unused public surfaces → recommend `/deprecation-and-migration`
- Measured performance hotspots → recommend `/performance-optimization`

#### Scenario: Quick-win finding routes to simplify

- **GIVEN** a tech-debt report finding for deep nesting in a single file under 500 lines
- **WHEN** the operator follows remediation routing
- **THEN** the recommended next skill SHALL be `/simplify-implementation` rather than a full OpenSpec feature plan

---

### Requirement: Optional Post-Implementation Simplify Polish

The `implement-feature` and `iterate-on-implementation` skills SHALL document an **optional** next step to invoke `/simplify-implementation` for behavior-preserving polish after the suite is green. Any such polish SHALL land as separate `refactor` commits and SHALL NOT mix with `feat` / `fix` commits from the feature work.

#### Scenario: Optional polish is not required for implement completion

- **GIVEN** implement-feature has created a PR with a green suite
- **WHEN** the operator does not request simplify
- **THEN** implement-feature completion remains valid without a simplify pass

### Requirement: Evidence-Gated Injection Default

Semantic context injection SHALL remain disabled by default unless a valid, current, passing evaluation report authorizes it, and that report SHALL demonstrate both a retrieval-quality result and a coding-context utility result for every named consumer. The effective default SHALL be expressed as a single machine-readable declaration in the retrieval helper, so that changing it is one reviewable line.

#### Scenario: Enablement without evidence is rejected

- **WHEN** the declared default is enabled and no valid passing evaluation
  report exists
- **THEN** the enablement check SHALL fail
- **AND** it SHALL name which condition was unmet

#### Scenario: One gate passing is not enough

- **WHEN** the retrieval-quality result passes and the coding-context utility
  result does not, or the reverse
- **THEN** enablement SHALL NOT be authorized

#### Scenario: The default is one declaration

- **WHEN** the effective default is read
- **THEN** it SHALL come from a single named declaration rather than being
  inferred from the absence of an environment variable
- **AND** while that declaration is disabled, assembled context SHALL be
  identical to its behavior before this capability existed

#### Scenario: A consumer regression blocks enablement

- **WHEN** any named consumer's measured coding-context utility is below its own
  exact-search baseline
- **THEN** enablement SHALL NOT be authorized
- **AND** improvements measured for other consumers SHALL NOT offset it

### Requirement: Evidence Expiry Withdraws Injection Authorization

When the evidence authorizing injection ceases to describe the current system, the enablement check SHALL fail until the default is disabled or the evaluation is retaken. This check SHALL NOT duplicate the per-request fail-closed fallback the retrieval helper already performs.

#### Scenario: Stale evidence withdraws authorization

- **WHEN** the evaluation corpus, its thresholds, the harness version, the
  embedding fingerprint, or the reachability of the report's index revision
  changes such that the report no longer describes the tree under test
- **THEN** the enablement check SHALL fail
- **AND** disabling the default SHALL restore it to passing

#### Scenario: Runtime fallback remains the retrieval helper's responsibility

- **WHEN** an index for the exact requested revision is unavailable at request
  time
- **THEN** the retrieval helper SHALL continue to return an explicit
  exact-search fallback carrying zero hits without blocking the coding job
- **AND** the enablement check SHALL NOT introduce a second runtime path for
  that decision

### Requirement: Validation-Time Requirement Traceability Gate

The `/validate-feature` skill SHALL run the requirement-traceability gate
(`check_traceability.py`) in change scope during its spec-compliance phase, and
SHALL fail validation when the gate exits non-zero. Where the gate or
`openspec/contracts/` is absent, the skill SHALL print an explicit SKIP naming
what is missing and SHALL NOT fail validation.

The gate is the enforcement point for the requirement-to-contract edge: an
operation the change touches must cite the requirements it serves, and a
requirement the change adds must be cited or excluded, before the change
validates. Pre-existing violations the change did not create are reported by
the gate without failing it, so this wiring blocks only new debt.

The detection path is not optional politeness. `skills/validate-feature/` ships
via `install.sh` into consumer repositories that have no `packages/gen-eval/`
and no `openspec/contracts/`, where the gate cannot run at all; wiring it
unconditionally would fail every validation in every downstream repo. The
skill's existing gen-eval phase already does detection-plus-printed-SKIP, so
the pattern is in the file being edited. The SKIP is printed rather than silent
for the usual reason — an unprinted skip and a passing gate are the same
observation.

#### Scenario: Gate runs during validation

- **WHEN** `/validate-feature` reaches the spec-compliance phase for a change
- **THEN** it SHALL invoke the traceability gate with `--scope change` and the
  active change's identifier
- **AND** it SHALL invoke the gate bare, not through a pipeline, so the gate's
  exit status is the observed status

#### Scenario: Gate failure fails validation

- **WHEN** the traceability gate exits non-zero
- **THEN** `/validate-feature` SHALL record the validation as failed
- **AND** the validation report SHALL include the gate's output naming the
  violations

#### Scenario: Gate absent in a consumer repository

- **WHEN** `/validate-feature` runs in a repository where
  `packages/gen-eval/scripts/check_traceability.py` or `openspec/contracts/` is
  absent
- **THEN** it SHALL print a SKIP naming the missing path
- **AND** it SHALL NOT record the validation as failed on that account

#### Scenario: Skill wiring is covered by skill tests

- **WHEN** the traceability gate wiring is added to `/validate-feature`
- **THEN** the skill's own tests SHALL assert the gate is invoked in change
  scope and that a non-zero gate exit fails validation
- **AND** they SHALL assert that an absent gate produces a printed SKIP and a
  passing validation

### Requirement: Implementation dispatch triggers context checkpoints per work package

The implementation workflow SHALL evaluate each completed work package for context impact
and run a branch-local context checkpoint when the package's context-impact surfaces
indicate that project context was invalidated.

The trigger is derived from the package's declared or inferred context-impact surfaces,
evaluated from the package's own changed-file list rather than from a git range, so the
decision holds for uncommitted work inside a feature worktree.

#### Scenario: A context-invalidating package produces a checkpoint

- **WHEN** a work package completes
- **AND** its context-impact surfaces include a context-invalidating surface
- **THEN** a branch-local context checkpoint runs for that package
- **AND** the checkpoint report is recorded against the change

#### Scenario: A package with no context impact produces no checkpoint

- **WHEN** a work package completes
- **AND** its declared context-impact surfaces are explicitly empty
- **THEN** no checkpoint runs for that package
- **AND** the implementation summary records that the package asserted no impact

#### Scenario: Checkpoint evaluation uses the package's changed-file list

- **WHEN** the workflow evaluates a package for context impact
- **THEN** it supplies the package's changed-file list directly
- **AND** the evaluation succeeds without requiring the changes to be committed

### Requirement: Unmigrated packages are reported as unmigrated rather than as impact-free

The implementation workflow SHALL distinguish a work package that declares no
context-impact block from one that declares an empty set of surfaces, and SHALL report the
former as unmigrated.

A missing declaration is absence of evidence; an explicit empty declaration is an
assertion that nothing is affected. Collapsing the two would let an unmigrated package
appear verified.

#### Scenario: Missing declaration is reported as unmigrated

- **WHEN** a work package completes and declares no context-impact block
- **THEN** the implementation summary records the package as unmigrated
- **AND** it does not record the package as having no context impact

#### Scenario: Empty declaration is reported as an assertion

- **WHEN** a work package completes and declares an empty context-impact surface list
- **THEN** the implementation summary records the package as asserting no impact
- **AND** it does not record the package as unmigrated

### Requirement: Checkpoint execution honours the work package scope

The implementation workflow SHALL pass the completed package's resolved read scope to the
checkpoint, so that checkpoint execution cannot read files the package was not permitted
to read.

#### Scenario: Package scope is supplied to the checkpoint

- **WHEN** the workflow runs a checkpoint for a package
- **THEN** it supplies that package's read-allow and deny globs
- **AND** the checkpoint restricts its execution to the resolved scope

### Requirement: Session-log persistence is orchestrator-scoped

`PhaseRecord.write_both()` SHALL be invoked only from orchestrator phase-boundary steps, never from a work-package worker.

Step four writes the decision index at `docs/decisions/`, which lies outside the declared write scope of every work package. A worker that called `write_both()` would therefore write outside its `write_allow` and fail the deterministic scope check. The restriction is presently a convention of how the phase-boundary skills are written; this requirement makes it enforceable so the coupling cannot be broken silently by a future skill.

#### Scenario: No worker call site invokes the persistence pipeline
- **WHEN** the skill payload is inspected for `write_both()` call sites
- **THEN** every call site SHALL belong to an orchestrator phase-boundary step
- **AND** no work-package worker prompt SHALL invoke it

### Requirement: Decision-index drift remains a gate finding

Binding regeneration to session-log writes SHALL NOT remove, weaken, or make optional the drift gate's check on the decision index.

The binding removes one cause of drift; other causes remain, including a hand-edited session log, a manual archive move, and any future writer that bypasses `PhaseRecord`. A check that stopped reporting those would trade a narrow convenience for the class of silent divergence the gate exists to prevent.

#### Scenario: A hand-edited session log still reports drift
- **GIVEN** a session-log file edited directly, without `PhaseRecord.write_both()`
- **WHEN** the deterministic context drift gate runs
- **THEN** the decision-index producer SHALL report drift
- **AND** that finding SHALL contribute to the blocking exit code on every event where blocking drift counts

### Requirement: Autopilot Gate Call Sites

The autopilot loop in `skills/autopilot/scripts/autopilot.py` SHALL evaluate every member of `skills/shared/trust_posture.Gate` through `ApprovalGate.evaluate()` at exactly one code call site each, via an injected `GateEvaluator` seam whose default is `approval_gate.build_default_gate()`. The call sites SHALL be: `gatekeeper_escalation` on the GATEKEEPER `escalate` verdict; `proposal_approval` on the PLAN → PLAN_ITERATE edge; `plan_review_convergence_failure` on PLAN_REVIEW `max_iter` and PLAN_FIX `stuck`; `validation_failure` on VALIDATE `failed` and VAL_FIX `stuck`; `escalate_resume` on the ESCALATE → `_previous_phase` edge; `pr_creation` in SUBMIT_PR before the PR is created; `merge` on the SUBMIT_PR → DONE edge. (`replan_required` is evaluated by `autopilot-roadmap`, and `roadmap_approval` by the supervise skill's gate router; see the `roadmap-orchestration` and `supervise` capabilities.) A `merge` decision of `proceed` SHALL record merge authorization only; the loop SHALL NOT perform a merge.

Every `ApprovalDecision` returned by a call site SHALL be appended to `LoopState.gate_decisions` as `ApprovalDecision.to_audit_record()` before the loop acts on it. The orchestrator SHALL remain the only actor that mutates `LoopState.current_phase`.

#### Scenario: Default posture parks at the same points as today
- **GIVEN** no `TRUST_POSTURE.md` exists in the repository
- **WHEN** an interactive `/autopilot <change-id>` run reaches the PLAN → PLAN_ITERATE edge
- **THEN** `ApprovalGate.evaluate(Gate.PROPOSAL_APPROVAL)` SHALL return `outcome=blocked, resolution=posture_block`
- **AND** the loop SHALL surface a `gate_pending` outcome for `proposal_approval` rather than exiting
- **AND** `current_phase` SHALL remain `PLAN` until a decision is recorded

#### Scenario: Auto posture reaches SUBMIT_PR without interaction
- **GIVEN** a `TRUST_POSTURE.md` whose gates are all `auto` (the count is deliberately unstated here — this scenario is about the seven gates autopilot itself evaluates, not the total in `Gate`, which grows independently of this requirement)
- **WHEN** `run_loop()` executes a change whose phases all succeed
- **THEN** the run SHALL reach `SUBMIT_PR` with zero `gate_pending` outcomes
- **AND** `LoopState.gate_decisions` SHALL contain one record per evaluated gate, each with `resolution=auto`

#### Scenario: Coordinator unreachable during notify parks the loop
- **GIVEN** a posture that sets `merge` to `notify_with_timeout` with `default_action: proceed`
- **WHEN** the coordinator raises `CoordinatorUnavailable` while the `merge` gate is evaluated
- **THEN** the decision SHALL be `outcome=blocked, resolution=coordinator_unreachable`
- **AND** the loop SHALL save `loop-state.json` with `current_phase=SUBMIT_PR` and exit
- **AND** the run SHALL NOT transition to DONE

#### Scenario: Escalate resume is a gate, not a stub
- **GIVEN** `loop-state.json` with `current_phase=ESCALATE` and `previous_phase=IMPLEMENT`
- **WHEN** the loop is re-invoked
- **THEN** `Gate.ESCALATE_RESUME` SHALL be evaluated
- **AND** on `proceed` the loop SHALL transition to `IMPLEMENT`
- **AND** on `blocked` the loop SHALL remain in `ESCALATE` and record the decision

#### Scenario: Gate decision persisted before the loop acts
- **WHEN** any gate evaluation returns
- **THEN** `loop-state.json` on disk SHALL contain the decision's audit record
- **AND** only then SHALL the loop transition, park, or surface `gate_pending`

### Requirement: Console Interviewer Protocol

When a gate decision is `blocked` with `resolution=posture_block` and the loop is running host-assisted (the `runner.py` cross-process path), the loop SHALL NOT exit. It SHALL persist a `GateRequest` (gate name, phase, context, prompt text, `requested_at`) as `LoopState.pending_gate` and return the outcome `gate_pending`. `runner.py` SHALL provide `gate-check <change-id>` (prints the pending `GateRequest` as JSON conforming to `contracts/events/gate-request.schema.json`, exit 0 when one is pending, exit 3 when none) and `gate-answer <change-id> --gate <name> --decision approved|rejected [--note TEXT]` (records an `ApprovalDecision` with `resolution=console_approved` or `console_rejected`, clears `pending_gate`, and applies the corresponding transition). `gate-answer` SHALL refuse with exit 2 when no gate is pending or the gate name does not match the pending request. Decisions with resolution `notify_with_timeout`, `timeout_default_block`, or `coordinator_unreachable` SHALL park the loop (save state, exit) exactly as ESCALATE does.

#### Scenario: Host asks and answers a pending gate
- **GIVEN** `loop-state.json` with `pending_gate.gate = "proposal_approval"`
- **WHEN** the host runs `runner.py gate-check <change-id>`
- **THEN** stdout SHALL be the `GateRequest` JSON and the exit code SHALL be 0
- **WHEN** the host then runs `runner.py gate-answer <change-id> --gate proposal_approval --decision approved`
- **THEN** `LoopState.gate_decisions` SHALL gain a record with `resolution=console_approved`
- **AND** `pending_gate` SHALL be cleared
- **AND** `current_phase` SHALL become `PLAN_ITERATE`

#### Scenario: Loop cannot advance past a pending gate
- **GIVEN** `loop-state.json` with a non-null `pending_gate`
- **WHEN** `run_loop()` or `runner.py apply-outcome` is invoked for that change
- **THEN** the loop SHALL NOT transition `current_phase`
- **AND** it SHALL report the pending gate name and exit without error

#### Scenario: Rejected console decision routes to ESCALATE
- **WHEN** the host runs `gate-answer --gate proposal_approval --decision rejected --note "scope too wide"`
- **THEN** the loop SHALL enter ESCALATE with `escalation_reason` containing the gate name and the note
- **AND** the decision SHALL be recorded with `resolution=console_rejected`

#### Scenario: Mismatched gate answer is refused
- **GIVEN** `pending_gate.gate = "merge"`
- **WHEN** the host runs `gate-answer --gate proposal_approval --decision approved`
- **THEN** the command SHALL exit 2, mutate nothing, and print the pending gate name

### Requirement: Goal Gate at DONE

The loop SHALL consult `goal_gate.check_goal_gate(state, change_dir)` in `_apply_transition()` before applying any transition whose target is `DONE`, except `ESCALATE` → `abandoned`. `transition()` itself SHALL stay a pure function of `(state, outcome)`. The check SHALL return `passed` only when both hold: (a) `validate_feature.gate_logic.check_phase_status()` reports `pass` for every required section of `openspec/changes/<change-id>/validation-report.md` (and the Validation Review section when `val_review_enabled`), and (b) `LoopState.phase_history` contains an entry `{"phase": "VALIDATE", "outcome": "passed"}` whose `at` timestamp is not earlier than the report's last-modified time. When the check does not pass, `_apply_transition()` SHALL raise `GoalGateRefused` carrying the failing condition, the loop SHALL enter ESCALATE with that reason, and `LoopState.goal_gate` SHALL record the verdict. `ESCALATE` → `abandoned` SHALL record `goal_gate = {"verdict": "abandoned"}` and reach DONE.

#### Scenario: Missing VALIDATE record cannot reach DONE
- **GIVEN** `loop-state.json` hand-edited to `current_phase=SUBMIT_PR` with an empty `phase_history`
- **WHEN** the SUBMIT_PR phase returns `created`
- **THEN** `_apply_transition()` SHALL raise `GoalGateRefused("no VALIDATE passed record")`
- **AND** the loop SHALL enter ESCALATE
- **AND** `current_phase` SHALL never equal `DONE`

#### Scenario: Failed validation report cannot reach DONE
- **GIVEN** `phase_history` contains `VALIDATE: passed` but `validation-report.md` reports `**Status**: fail` for the Smoke Tests section
- **WHEN** the SUBMIT_PR → DONE edge is attempted
- **THEN** the goal gate SHALL refuse with the failing section named
- **AND** `LoopState.goal_gate.verdict` SHALL be `refused`

#### Scenario: Stale report from an earlier run is rejected
- **GIVEN** `validation-report.md` last modified after the only `VALIDATE: passed` entry's `at` timestamp
- **WHEN** the goal gate runs
- **THEN** it SHALL refuse with reason `validate record predates report`

#### Scenario: Passing evidence reaches DONE
- **GIVEN** a report whose required sections all read `pass` and a `VALIDATE: passed` history entry recorded after it
- **WHEN** the `merge` gate proceeds and SUBMIT_PR returns `created`
- **THEN** `current_phase` SHALL become `DONE` and `LoopState.goal_gate.verdict` SHALL be `passed`

#### Scenario: Abandoned escalation bypasses evidence but records it
- **WHEN** ESCALATE resolves with outcome `abandoned`
- **THEN** the loop SHALL reach DONE without consulting the validation report
- **AND** `LoopState.goal_gate` SHALL equal `{"verdict": "abandoned"}`

### Requirement: Loop State Gate Records

`LoopState` SHALL advance to `schema_version` 5, adding `gate_decisions: list[dict]` (append-only audit records from `ApprovalDecision.to_audit_record()` plus console resolutions), `pending_gate: dict | None` (a `GateRequest`), and `goal_gate: dict | None`. `load_state()` SHALL migrate v4 files by supplying empty defaults for the new fields and SHALL preserve `phase_history`.

#### Scenario: v4 loop state loads with empty gate fields
- **GIVEN** a `loop-state.json` with `schema_version: 4`
- **WHEN** `load_state()` reads it
- **THEN** the result SHALL have `schema_version=5`, `gate_decisions=[]`, `pending_gate=None`, `goal_gate=None`
- **AND** every v4 field, including `phase_history`, SHALL be unchanged

#### Scenario: Gate records survive the dataclass round-trip
- **WHEN** a state with two `gate_decisions` entries and a `pending_gate` is saved and reloaded
- **THEN** both lists SHALL be byte-identical after `save_state()` → `load_state()`

### Requirement: Prose-Free Gate Enforcement

`skills/autopilot/SKILL.md` SHALL contain no gate whose only enforcement is prose. Every section that previously instructed the model to wait, stop, or ask (proposal approval, ESCALATE resume, PR creation, merge handoff) SHALL instead instruct it to run `runner.py gate-check` and, when a gate is pending, ask the operator and record the answer with `runner.py gate-answer`. The VALIDATE outcome vocabulary in `SKILL.md` SHALL match `TRANSITIONS` (`passed` / `failed`). `skills/autopilot-roadmap/SKILL.md` SHALL replace its "Deferred: automated re-decomposition" section with the replan protocol. A test SHALL assert, over the SKILL.md text, that every occurrence of a gate name from `Gate` appears within a `runner.py gate-check` / `gate-answer` block.

#### Scenario: Grep finds no prose-only gate
- **WHEN** the test scans `skills/autopilot/SKILL.md` for the phrases `Wait for proposal approval`, `STOP — Await human approval`, and `Ask if the issue has been resolved`
- **THEN** none SHALL be present outside a `gate-check` protocol block

#### Scenario: VALIDATE vocabulary matches the transition table
- **WHEN** the test extracts the documented VALIDATE outcomes from `SKILL.md`
- **THEN** they SHALL equal the keys of `TRANSITIONS["VALIDATE"]`

#### Scenario: Mirrors resynced
- **WHEN** `install.sh` runs after the SKILL.md edits
- **THEN** `.claude/skills/autopilot/SKILL.md` and `.agents/skills/autopilot/SKILL.md` SHALL be byte-identical to `skills/autopilot/SKILL.md`

### Requirement: Archetypes Declare Write-Capability via a Structured Field

Every archetype entry in `agent-coordinator/archetypes.yaml` SHALL include a boolean `write_capable` field. The runner's archetype resolver SHALL enforce that all `phase_mapping` entries for write-capable phases resolve to an archetype with `write_capable: true`.

Write-capable phases are: `PLAN`, `PLAN_ITERATE`, `PLAN_REVIEW`, `PLAN_FIX`, `IMPLEMENT`, `IMPL_ITERATE`, `IMPL_REVIEW`, `IMPL_FIX`, `VALIDATE`, `VAL_REVIEW`, `VAL_FIX`. State-only phases (`INIT`, `SUBMIT_PR`) MAY map to archetypes with `write_capable: false`.

The capability check SHALL be enforced via the structured field. It SHALL NOT rely on substring matching over the archetype's `system_prompt` text — that approach was considered and rejected (per Design D3) because it is brittle to rephrasing and silently fails on synonymous wording.

#### Scenario: VALIDATE archetype is write-capable via structured field

- **WHEN** the runner resolves the archetype for phase `VALIDATE` via `archetypes.yaml` `phase_mapping.VALIDATE`
- **THEN** the resolved archetype's `write_capable` field SHALL be `true`
- **AND** the rendered dispatch prompt (from `runner.py build-dispatch --phase VALIDATE`) SHALL include a `write_capable: true` indicator in its archetype metadata

#### Scenario: VAL_FIX archetype is write-capable via structured field

- **WHEN** the runner resolves the archetype for phase `VAL_FIX` via `archetypes.yaml` `phase_mapping.VAL_FIX`
- **THEN** the resolved archetype's `write_capable` field SHALL be `true`
- **AND** the resolved archetype SHALL be `implementer` (per design D2 — VAL_FIX fixes code, not artifacts)

#### Scenario: CI guard enforces write_capable for all write-capable phases

- **WHEN** a CI check inspects `archetypes.yaml` `phase_mapping` entries
- **AND** iterates the canonical write-capable phase list (per the requirement above)
- **THEN** every resolved archetype's `write_capable` field SHALL be `true`
- **AND** any phase whose resolved archetype has `write_capable: false` or omits the field SHALL cause the check to fail with a clear message identifying the offending phase and archetype

#### Scenario: validator archetype system prompt is free of role-confusion phrasing

- **WHEN** the validator archetype is defined in `archetypes.yaml`
- **THEN** its `system_prompt` SHALL NOT contain the substrings "do not modify source code", "without making changes", "without modifying", "only synthesize"
- **AND** this check serves as a secondary defense-in-depth guard against the role's own framing drifting toward read-only; the primary capability gate remains the structured `write_capable` field

### Requirement: `apply-outcome` Does Not Transition `current_phase`

The `runner.py apply-outcome` subcommand SHALL NOT modify `loop-state.json` `current_phase`. The orchestrator is the sole writer of `current_phase`.

`apply-outcome` SHALL update only the fields it owns: `last_handoff_id`, `handoff_ids` (append), `phase_archetype`, and an entry in `phase_history` recording the outcome.

#### Scenario: apply-outcome preserves current_phase

- **WHEN** loop-state has `current_phase = "IMPLEMENT"`
- **AND** the operator invokes `runner.py apply-outcome --change-id <id> --phase IMPLEMENT --outcome complete --handoff-id <path>`
- **THEN** after the call, `current_phase` SHALL still equal `"IMPLEMENT"`
- **AND** `last_handoff_id` SHALL equal `<path>`
- **AND** `handoff_ids` SHALL contain `<path>`
- **AND** `phase_history` SHALL contain a new entry with `phase: "IMPLEMENT"`, `outcome: "complete"`

#### Scenario: apply-outcome rejects phase mismatch with mention of `--allow-phase-mismatch`

- **WHEN** loop-state has `current_phase = "IMPLEMENT"`
- **AND** the operator invokes `runner.py apply-outcome --change-id <id> --phase PLAN_REVIEW --outcome converged --handoff-id <path>` (mismatched `--phase`)
- **THEN** the command SHALL exit with a non-zero status
- **AND** SHALL emit a clear error message identifying the mismatch (expected `IMPLEMENT`, got `PLAN_REVIEW`)
- **AND** the error message SHALL explicitly mention the `--allow-phase-mismatch` flag as the escape hatch
- **AND** `loop-state.json` SHALL remain unchanged

#### Scenario: `--allow-phase-mismatch` bypasses the guard but does not modify current_phase

- **WHEN** loop-state has `current_phase = "IMPLEMENT"`
- **AND** the operator invokes `runner.py apply-outcome --change-id <id> --phase PLAN_REVIEW --outcome converged --handoff-id <path> --allow-phase-mismatch`
- **THEN** the command SHALL succeed
- **AND** SHALL update `last_handoff_id`/`handoff_ids`/`phase_archetype` for the `PLAN_REVIEW` outcome
- **AND** SHALL NOT modify `current_phase` (the flag bypasses the guard, not the no-transition contract — per design D4)

#### Scenario: apply-outcome failure transitions orchestrator to ESCALATE

- **WHEN** the orchestrator invokes `runner.py apply-outcome` and the command exits non-zero (disk full, lock contention, malformed loop-state, transient FS error)
- **THEN** the orchestrator SHALL detect the non-zero exit code
- **AND** SHALL retain the un-applied handoff file at its existing path under `openspec/changes/<id>/handoffs/`
- **AND** SHALL append a `phase_history` entry recording the apply-outcome failure
- **AND** SHALL transition `current_phase` to `ESCALATE` with `previous_phase` set to the failing phase
- **AND** the failure SHALL surface to the operator so the underlying cause can be addressed before resume

### Requirement: Sub-Agent Dispatch Prompts Forbid State Mutation by Two Paths

The per-phase dispatch prompts rendered by `runner.py build-dispatch` for write-capable phases SHALL include two explicit prohibitions:

1. **Subcommand prohibition (Layer B)**: the sub-agent MUST NOT run `runner.py apply-outcome` (or any other `runner.py` subcommand that modifies orchestrator state).
2. **Direct-edit prohibition (Layer C)**: the sub-agent MUST NOT edit `openspec/changes/<id>/loop-state.json` by any means (`python3 -c`, `sed`, `jq`, or any other shell tool).

The sub-agent's contract is to return `(outcome, handoff_id)` only; the orchestrator handles all state transitions.

The prohibitions SHALL appear in the dispatch prompt for every write-capable phase: `PLAN`, `PLAN_ITERATE`, `PLAN_REVIEW`, `PLAN_FIX`, `IMPLEMENT`, `IMPL_ITERATE`, `IMPL_REVIEW`, `IMPL_FIX`, `VALIDATE`, `VAL_REVIEW`, `VAL_FIX`.

#### Scenario: IMPLEMENT phase prompt includes Layer B + Layer C prohibitions

- **WHEN** `runner.py build-dispatch --phase IMPLEMENT --change-id <id>` is invoked
- **THEN** the rendered `prompt` field SHALL contain an explicit instruction forbidding the sub-agent from running `runner.py apply-outcome`
- **AND** SHALL contain an explicit instruction forbidding direct edits to `openspec/changes/<id>/loop-state.json` via any shell tool
- **AND** SHALL clarify that the sub-agent returns `(outcome, handoff_id)` and the orchestrator handles state transitions

#### Scenario: All write-capable phase prompts include the prohibitions

- **WHEN** `runner.py build-dispatch` is invoked for any of: `PLAN`, `PLAN_ITERATE`, `PLAN_REVIEW`, `PLAN_FIX`, `IMPLEMENT`, `IMPL_ITERATE`, `IMPL_REVIEW`, `IMPL_FIX`, `VALIDATE`, `VAL_REVIEW`, `VAL_FIX`
- **THEN** the rendered prompt SHALL contain both Layer B (subcommand) and Layer C (direct-edit) prohibitions

#### Scenario: Read-only phase prompts do not include the prohibitions

- **WHEN** `runner.py build-dispatch` is invoked for `INIT` or `SUBMIT_PR`
- **THEN** the rendered prompt MAY or MAY NOT contain the prohibitions (they are state-only phases that don't need them; adding them is harmless but not required)

### Requirement: Orchestrator's Next-Phase Decision Matches the Canonical State Machine

The autopilot orchestrator's next-phase decision logic (whether a `phase_transitions` table, hardcoded dict, branched control flow, or any equivalent) SHALL produce a next-phase that matches the canonical state machine documented in `skills/autopilot/SKILL.md` sections 4-8.

The decision logic SHALL be implemented as a single auditable structure (table, dict, or equivalent), not distributed across multiple control-flow branches that would require manual reconstruction to audit.

#### Scenario: IMPLEMENT=complete transitions to IMPL_ITERATE

- **WHEN** loop-state has `current_phase = "IMPLEMENT"` and the most recent `phase_history` entry has `outcome = "complete"` for IMPLEMENT
- **AND** the orchestrator computes the next phase
- **THEN** the orchestrator's next-phase decision SHALL be `IMPL_ITERATE`
- **AND** the decision SHALL NOT be `CLEANUP` (CLEANUP is not a state in the autopilot state machine; it is a separate user-invoked skill)

#### Scenario: IMPL_ITERATE=complete transitions per cli_review_enabled

- **WHEN** loop-state has `current_phase = "IMPL_ITERATE"` and the most recent `phase_history` entry has `outcome = "complete"`
- **AND** `cli_review_enabled = true` in loop-state
- **THEN** the orchestrator's next-phase decision SHALL be `IMPL_REVIEW`
- **AND** if `cli_review_enabled = false`, the next-phase decision SHALL be `VALIDATE`

#### Scenario: Next-phase decision logic is centralized

- **WHEN** the orchestrator's next-phase decision is invoked
- **THEN** the underlying implementation SHALL be a single auditable structure (e.g. a YAML `phase_transitions` table, a Python dict)
- **AND** SHALL NOT be distributed across multiple control-flow branches that require manual reconstruction to audit

### Requirement: Compact-Hook Phase-Boundary Gate on Applied Handoff

The `check_compact.py` Stop hook's phase-boundary detector (`_recent_phase_boundary()`) SHALL only treat a recently-modified handoff JSON as a phase-completion signal when that handoff has been recorded as the change's most-recently-applied phase outcome AND belongs to the session named in the hook payload.

The applied-handoff state is canonically captured by the orchestrator (e.g. autopilot's `apply-outcome` step) in `openspec/changes/<id>/loop-state.json` as the `last_handoff_id` field. The hook SHALL cross-reference handoff filenames against `last_handoff_id` before classifying them as boundaries.

A handoff belongs to the session when the most specific worktree root containing it is a worktree the session has worked in, per the `cwd` recorded on the session's transcript rows or the payload `cwd`, AND the handoff's change id appears in the session's transcript.

#### Scenario: Applied handoff inside the recent window triggers compaction

- **WHEN** a handoff JSON under `openspec/changes/<id>/handoffs/` has an mtime newer than `PHASE_BOUNDARY_WINDOW_SEC` (300s)
- **AND** the same change directory contains a `loop-state.json` whose `last_handoff_id` filename component matches the handoff filename
- **AND** the handoff belongs to the session in the hook payload
- **THEN** `_recent_phase_boundary()` SHALL return the handoff's phase name
- **AND** the hook SHALL emit a `{"decision": "block", "reason": "..."}` JSON object requesting `/compact`

#### Scenario: Unapplied handoff inside the recent window does not trigger compaction

- **WHEN** a handoff JSON has an mtime newer than the boundary window
- **AND** the change's `loop-state.json` exists but `last_handoff_id` does NOT match the handoff filename
- **THEN** `_recent_phase_boundary()` SHALL skip that handoff
- **AND** the hook SHALL NOT request `/compact` based on that handoff
- **AND** any other applied handoffs in the window MAY still trigger compaction

#### Scenario: Missing or malformed loop-state defers compaction

- **WHEN** a handoff JSON has an mtime newer than the boundary window
- **AND** the change directory has no `loop-state.json`, OR the file exists but fails JSON decode
- **THEN** `_recent_phase_boundary()` SHALL skip that handoff
- **AND** the hook SHALL fail closed — no phase-boundary `/compact` request based on that handoff
- **AND** the threshold-based trigger SHALL continue to operate independently

#### Scenario: `last_handoff_id` absent or null in loop-state

- **WHEN** `loop-state.json` exists but the `last_handoff_id` field is missing, `null`, or an empty string
- **THEN** `_recent_phase_boundary()` SHALL treat the change as having no applied handoff
- **AND** SHALL NOT classify any handoff in the window as a boundary

#### Scenario: Sibling worktrees write unrelated handoffs

- **WHEN** the hook globs handoff files across all worktrees known to the current repository
- **AND** a handoff from a sibling worktree falls inside the recent window but does not match its own change's `last_handoff_id`
- **THEN** that handoff SHALL NOT propagate as a boundary signal into the current session

#### Scenario: Another session's applied handoff does not trigger compaction

- **WHEN** an applied handoff falls inside the recent window
- **AND** it lives in a worktree the session never worked in, OR its change id does not appear in the session's transcript
- **THEN** `_recent_phase_boundary()` SHALL skip that handoff
- **AND** a session that worked only in the main checkout SHALL NOT own handoffs in linked worktrees nested beneath it

#### Scenario: Session ownership is evaluated only for applied candidates

- **WHEN** no handoff passes the recency and applied-handoff gates
- **THEN** the hook SHALL NOT read the session transcript for the ownership check

### Requirement: Scoped Semantic Context Retrieval

Context assembly SHALL request semantic code results only for the exact
repository revision the coding job is working against and only within the work
package's declared read scope. The requesting revision SHALL be the full Git
object ID of `HEAD` in the agent's own worktree, and the requested scope SHALL
be derived from the package's resolved `read_allow` and `deny` globs with `deny`
taking precedence.

<!-- Scenario ID: skill-workflow.semantic-context-exact-revision -->
#### Scenario: The exact worktree revision is requested

- **WHEN** a coding job assembles context inside a worktree
- **THEN** the request SHALL carry the full 40-character object ID of that
  worktree's `HEAD`
- **AND** it SHALL NOT substitute the integration branch tip, a merge base, or
  an abbreviated revision

<!-- Scenario ID: skill-workflow.semantic-context-declared-scope -->
#### Scenario: The declared package scope is the requested scope

- **WHEN** the job belongs to a work package
- **THEN** the requested read scope SHALL be that package's resolved
  `read_allow` and `deny` globs
- **AND** a path matching both SHALL be excluded
- **AND** the assembly SHALL NOT widen the scope to the repository root

<!-- Scenario ID: skill-workflow.semantic-context-no-declared-scope -->
#### Scenario: A job with no declared scope does not invent one

- **WHEN** a coding job has no work package and therefore no declared read scope
- **THEN** context assembly SHALL NOT issue a semantic request
- **AND** it SHALL emit an out-of-scope fallback

### Requirement: Bounded Semantic Code Context Section

Context assembly SHALL be able to supply a coding job with a single
`Semantic code context` section, bounded by an explicit budget over hit count,
distinct file count, total rendered lines, and per-hit rendered lines.

<!-- Scenario ID: skill-workflow.semantic-context-consumers -->
#### Scenario: Every named coding job can receive the section

- **WHEN** implementation, quick-task, iteration, debugging, validation, or
  implementation review assembles its context
- **THEN** each of those jobs SHALL be able to receive the
  `Semantic code context` section through one shared retrieval helper
- **AND** each SHALL identify itself with a distinct consumer identifier

<!-- Scenario ID: skill-workflow.semantic-context-single-section -->
#### Scenario: The section appears at most once

- **WHEN** a context block is assembled for one coding job
- **THEN** it SHALL contain at most one `Semantic code context` section

### Requirement: Semantic Hit Provenance

Every injected semantic hit SHALL carry its file path, its start and end line
numbers, its relevance score, the commit the serving index was built from, the
serving index identifier, and its scope decision.

<!-- Scenario ID: skill-workflow.semantic-context-hit-provenance -->
#### Scenario: A rendered hit is fully attributed

- **WHEN** a hit is rendered into the section
- **THEN** it SHALL display the file path, the line range, the score, the
  indexed commit, the index identifier, and the scope decision
- **AND** the machine-readable record SHALL contain the same six values

<!-- Scenario ID: skill-workflow.semantic-context-section-provenance -->
#### Scenario: The section states which index answered

- **WHEN** the section is injected
- **THEN** its header SHALL identify the repository, the requested revision, the
  index namespace, the serving index identifier, and the resolved scope decision

### Requirement: Deterministic Semantic Hit Omission

Duplicate and over-budget hits SHALL be omitted deterministically. Ordering,
deduplication, and budget admission SHALL depend only on the retrieval response
and the configured budget, never on wall-clock time, hash-set iteration order,
process identity, or the order in which the service returned results.

<!-- Scenario ID: skill-workflow.semantic-context-stable-order -->
#### Scenario: Reordered input produces identical output

- **WHEN** the same set of hits is processed twice in different input orders
- **THEN** the retained hits, their sequence, and every omission reason SHALL be
  identical

<!-- Scenario ID: skill-workflow.semantic-context-duplicates -->
#### Scenario: Duplicate hits are omitted with a reason

- **WHEN** two hits share a file path and line range, or one hit's line range is
  contained within a retained hit's range for the same file
- **THEN** exactly one SHALL be retained
- **AND** the omitted hit SHALL be recorded with a duplicate reason

<!-- Scenario ID: skill-workflow.semantic-context-budget -->
#### Scenario: Over-budget hits are omitted with a reason

- **WHEN** admitting a hit would exceed the hit-count, file-count,
  total-line, or per-hit-line bound
- **THEN** that hit SHALL be omitted with the corresponding reason
- **AND** a later hit that still fits SHALL still be admitted
- **AND** omitted hits SHALL NOT be truncated and presented as complete

### Requirement: Explicit Semantic Context Fallback

A stale, unavailable, revision-mismatched, or out-of-scope retrieval outcome
SHALL produce an explicit exact-search fallback instruction and SHALL NOT block
or fail the coding job. Retrieval SHALL never raise to its caller.

<!-- Scenario ID: skill-workflow.semantic-context-fallback-stale -->
#### Scenario: A stale working tree falls back

- **WHEN** the worktree has uncommitted changes, or no index exists for the
  requested revision
- **THEN** the outcome SHALL be a stale fallback
- **AND** it SHALL instruct exact search and direct source reading
- **AND** it SHALL carry zero semantic hits

<!-- Scenario ID: skill-workflow.semantic-context-fallback-unavailable -->
#### Scenario: An unavailable service falls back

- **WHEN** injection is disabled, the code-search capability is absent, the
  transport cannot carry the query, or the service reports unavailable,
  not-configured, or overloaded
- **THEN** the outcome SHALL be an unavailable fallback with a distinct reason
  for each of those causes

<!-- Scenario ID: skill-workflow.semantic-context-fallback-mismatched -->
#### Scenario: A revision mismatch falls back

- **WHEN** the service reports that its index revision differs from the
  requested revision
- **THEN** the outcome SHALL be a mismatched fallback
- **AND** no result SHALL be presented as current

<!-- Scenario ID: skill-workflow.semantic-context-fallback-out-of-scope -->
#### Scenario: An out-of-scope outcome falls back

- **WHEN** the service rejects the requested scope, the package declares no
  usable read scope, or every returned hit fails the local scope re-check
- **THEN** the outcome SHALL be an out-of-scope fallback
- **AND** no hit outside the declared scope SHALL be rendered

<!-- Scenario ID: skill-workflow.semantic-context-fallback-nonblocking -->
#### Scenario: Fallback never blocks the coding job

- **WHEN** any fallback trigger fires
- **THEN** retrieval SHALL return a result rather than raise
- **AND** the coding job SHALL proceed
- **AND** an unrecognized service state SHALL map to an unavailable fallback
  rather than to injection

### Requirement: Opt-In Semantic Context Injection

Semantic context injection SHALL be disabled by default. With the feature
disabled, every coding job's assembled context SHALL be identical to its
behavior before this capability existed.

<!-- Scenario ID: skill-workflow.semantic-context-default-off -->
#### Scenario: Disabled injection changes nothing

- **WHEN** the semantic context injection switch is unset or set to any value
  outside the accepted truthy set
- **THEN** no semantic query SHALL be issued
- **AND** no `Semantic code context` section SHALL appear in the assembled
  context, not even a fallback notice

<!-- Scenario ID: skill-workflow.semantic-context-separate-switch -->
#### Scenario: Injection has its own switch

- **WHEN** the coordinator's code-search service is enabled
- **THEN** that alone SHALL NOT enable injection into coding jobs
- **AND** enabling injection SHALL require its own explicit switch

### Requirement: Local Provider Dispatch Adapter

The provider dispatch layer SHALL support a `local` provider whose adapter launches the existing Pi coding-agent harness. A one-shot Pi extension SHALL register the distinct `local` provider against the configured OpenAI-compatible endpoint so the model operates through a real file, command, edit, and handoff tool loop. The adapter SHALL:

- Read the endpoint from `LOCAL_INFERENCE_BASE_URL` and an optional `LOCAL_INFERENCE_API_KEY`.
- Probe endpoint health before the first dispatch of a session and surface probe failure as adapter unavailability, not a dispatch error.
- Enforce a configured concurrency cap (`LOCAL_INFERENCE_MAX_CONCURRENCY`) on simultaneous local dispatches; requests beyond the cap SHALL queue rather than error.
- Require an explicit real `handoff_id` from the agent harness and normalize it through the same `(outcome, handoff_id)` contract as every other provider adapter; plain model text MUST NOT count as a completed phase.

When the endpoint is unconfigured or unreachable, dispatch SHALL degrade to the existing structured `fallback` result with a warning naming the `local` provider, and the calling skill layer SHALL continue through its documented fallback path. The adapter MUST NOT block a phase indefinitely on a dead endpoint.

#### Scenario: Configured endpoint dispatches successfully

- **WHEN** a `runner` phase dispatches under provider `local` with `LOCAL_INFERENCE_BASE_URL` set and the health probe passing
- **THEN** the adapter SHALL launch Pi headlessly with the local endpoint registered as its `local` provider
- **AND** Pi SHALL retain its coding-agent tools so the phase can inspect files, run commands, make permitted changes, and write a durable handoff
- **AND** only an explicit `(outcome, handoff_id)` from the final agent message SHALL normalize with `dispatch_tier` recording a harness dispatch
- **AND** `model_used` SHALL be the roster model identifier

#### Scenario: Unreachable endpoint degrades to fallback

- **WHEN** a phase dispatches under provider `local` and the health probe fails or `LOCAL_INFERENCE_BASE_URL` is unset
- **THEN** the adapter SHALL return the structured `fallback` result with a warning naming provider `local`
- **AND** no phase SHALL hang waiting on the endpoint
- **AND** the usage-limit policy engine SHALL NOT select `local` as a switch target while the probe fails

#### Scenario: Concurrency cap respected under fan-out

- **WHEN** more simultaneous local dispatches are requested than `LOCAL_INFERENCE_MAX_CONCURRENCY` allows
- **THEN** excess dispatches SHALL queue until a slot frees
- **AND** no dispatch SHALL be dropped or failed solely due to the cap

### Requirement: Validator Surface Documentation

The repository SHALL document the two validator surfaces (scrutiny via `parallel-review-*`, behavioral via `gen-eval`) under a single Three-Role section in `README.md` and a corresponding section in `docs/skills-workflow.md`. Both sections MUST map each existing skill onto exactly one of the three roles: Orchestrator, Worker, or Validator.

The `docs/skills-workflow.md` validator section MUST reference both validator surfaces and explain that gen-eval findings are merged into the same consensus surface as scrutiny findings (per the Behavioral Findings in Consensus Surface requirement in evaluation-framework).

#### Scenario: README opener leads with attention bottleneck

- **GIVEN** the rewritten `README.md`
- **WHEN** examined as a text file
- **THEN** the substring `human attention` (case-insensitive) MUST appear within the first 500 characters of the file body (after the H1 title)
- **AND** the substring `Three Roles` (or `Three-Role`) MUST appear in a heading line (matching `^##? .*Three[- ]Roles?`) that precedes the first occurrence of `## Projects`
- **AND** all of `/plan-feature`, `/implement-feature`, `/parallel-review-plan`, `/parallel-review-implementation`, and `/gen-eval` MUST appear as substrings within the body of the Three-Roles section (between its heading and the next `^##? ` heading)

#### Scenario: Each skill mapped to exactly one role

- **GIVEN** the rewritten `README.md` Three-Roles section
- **WHEN** a reader examines the role-to-skill mapping
- **THEN** every user-invocable skill listed in `skills/` MUST appear under exactly one role heading
- **AND** the mapping MUST list at minimum: `/plan-feature` and `/implement-feature` under Orchestrator/Workers, and `/parallel-review-plan`, `/parallel-review-implementation`, and `/gen-eval` under Validators

---

### Requirement: Five-Tier Multi-Agent Taxonomy Documentation

The `docs/parallel-agentic-development.md` document SHALL include a "Five-Tier Multi-Agent Taxonomy" section that names and maps the five communication patterns identified in the Factory Missions architecture onto the repo's existing primitives:

- **Delegation** → `submit_work` / `get_work` queue operations
- **Creator-Verifier** → orchestrator + `parallel-review-*` + gen-eval validator pair
- **Direct Communication** → MCP tools (with documented warning about state fragmentation)
- **Negotiation** → merge queue with lock-key prefix serialization
- **Broadcast** → coordinator discovery and heartbeat

The section MUST be additive — no existing content in `docs/parallel-agentic-development.md` may be removed or restructured by this change.

#### Scenario: Taxonomy table present and complete

- **GIVEN** the updated `docs/parallel-agentic-development.md`
- **WHEN** examined as a text file
- **THEN** a heading line matching `^##? .*(Five-Tier|Multi-Agent Taxonomy)` MUST exist
- **AND** the section under that heading (until the next `^##? ` heading) MUST contain all 5 pattern names as substrings: `Delegation`, `Creator-Verifier`, `Direct Communication`, `Negotiation`, `Broadcast`
- **AND** for each pattern, the section MUST contain at least one repo-relative file path (matching the regex `\b(skills|agent-coordinator|docs)/[A-Za-z0-9_./-]+`) within the lines describing that pattern

---

### Requirement: Scope-Isolated Parallelism Documentation

The `docs/parallel-agentic-development.md` document SHALL include a named "Scope-Isolated Parallelism" pattern section that:

- Acknowledges the Factory Missions talk's diagnosis ("agents step on each other when parallelizing").
- States the repo's alternative prescription (write-scope isolation via `write_allow` globs, lock-key prefix serialization in the merge queue) rather than the talk's "run features serially" prescription.
- References the enforcement code at `skills/parallel-infrastructure/scripts/scope_checker.py` and the merge-queue serialization in `agent-coordinator/`.

#### Scenario: Section names the talk and the divergence

- **GIVEN** the updated `docs/parallel-agentic-development.md`
- **WHEN** examined as a text file
- **THEN** a heading line containing `Scope-Isolated Parallelism` MUST exist
- **AND** the section under that heading (until the next `^##? ` heading) MUST contain the substring `Factory Missions` (citing the talk by name)
- **AND** the section MUST contain at least one of the substrings `serial`, `serially`, or `serialize` (acknowledging the talk's prescription)
- **AND** the section MUST contain the path `skills/parallel-infrastructure/scripts/scope_checker.py` OR a reference to the merge queue in `agent-coordinator/`

---

### Requirement: Mission Glossary Entry

The `docs/lessons-learned.md` or `docs/skills-workflow.md` document SHALL include a glossary entry mapping the term "Mission" (as used in the Factory Missions architecture) to "one OpenSpec change-id flowing through `/plan-feature` → `/implement-feature` → `/validate-feature` → `/cleanup-feature`."

#### Scenario: Glossary entry exists and is searchable

- **GIVEN** the updated `docs/skills-workflow.md` (or `docs/lessons-learned.md`)
- **WHEN** examined as a text file
- **THEN** a section heading or definition list entry containing `Mission` MUST exist
- **AND** the entry's body MUST contain the substring `OpenSpec change-id`
- **AND** the entry's body MUST contain all four exact substrings: `/plan-feature`, `/implement-feature`, `/validate-feature`, `/cleanup-feature`

---

### Requirement: Self-Healing at Milestone Boundaries Reframing

The `docs/lessons-learned.md` document SHALL include a section heading titled "Self-Healing at Milestone Boundaries" that frames the existing `escalation_handler.py` behavior in those terms.

The section MUST be additive (a new heading + paragraph) and MUST NOT modify the existing escalation-handler section content.

#### Scenario: New heading anchors existing content

- **GIVEN** the updated `docs/lessons-learned.md`
- **WHEN** a reader searches for "Self-Healing at Milestone Boundaries"
- **THEN** they MUST find a heading
- **AND** the section under it MUST cross-reference the existing escalation_handler.py documentation (without duplicating it)

### Requirement: Choices ledger artifact pair

Each change MAY carry a choices ledger recording implementation-time decisions
made where the spec was silent. When present, the ledger SHALL consist of
`openspec/changes/<change-id>/choices.json` (machine-readable source of truth,
valid against `openspec/schemas/decision-choices.schema.json`) and
`openspec/changes/<change-id>/choices.md` (human-readable rendering derived
from the JSON). `choices.json` SHALL carry the six-field codeviz artifact
header (`schema_version`, `generated_at`, `git_sha`, `generator`, `run_id`,
`event_kind`). The artifact SHALL be optional: its absence MUST NOT fail
validation or block archive.

#### Scenario: Ledger pair is schema-valid

- WHEN an audit run completes for a change
- THEN `choices.json` SHALL validate against
  `openspec/schemas/decision-choices.schema.json`
- AND the artifact header SHALL contain all six required fields
- AND `choices.md` SHALL be regenerated from `choices.json` in the same run

#### Scenario: Missing ledger does not block archive

- WHEN a change without a `choices.json` reaches validation or archive
- THEN validation SHALL NOT fail on the missing artifact
- AND archive SHALL proceed without it

### Requirement: Independent read-only choices audit

The choices ledger SHALL be produced by an auditor pass that is independent of
the implementing agent: a separately dispatched sub-agent whose input is the
change's git history (`git log` / `git diff` over the change branch) and its
planning artifacts (`proposal.md`, `design.md`, spec deltas, `session-log.md`,
`impl-findings.md` when present). The auditor MUST NOT write to
`session-log.md`, `docs/decisions/`, or any source file, and MUST exit with
status 0 regardless of the verdicts recorded.

The set of files the auditor may create or modify depends on which form it was
invoked in, and is closed in both. For a change-id audit it is
`openspec/changes/<change-id>/choices.json` and `choices.md`. For a standalone
commit-range audit it is that run's ledger pair under the standalone-audit
root, the `latest.json` and `latest.md` copies at that root, and the archive
move retention performs. Nothing else, in either form.

#### Scenario: Auditor writes only the ledger pair

- WHEN the audit-choices skill runs against a change
- THEN the only files created or modified SHALL be
  `openspec/changes/<change-id>/choices.json` and
  `openspec/changes/<change-id>/choices.md`
- AND a snapshot comparison of the rest of the working tree SHALL show no
  changes

#### Scenario: A standalone audit writes only its run directory and the latest pointers

- WHEN the audit-choices skill runs in its standalone commit-range form
- THEN the only files created or modified SHALL be that run's `choices.json`
  and `choices.md`, the `latest.json` and `latest.md` copies at the
  standalone-audit root, and any archive move retention performs
- AND a snapshot comparison of the rest of the working tree SHALL show no
  changes, including no file under `openspec/changes/`

#### Scenario: Adverse verdicts never block

- WHEN the audit records entries with verdict `unsound` or `needs-user`
- THEN the audit process SHALL still exit with status 0
- AND no workflow step SHALL be halted by the audit itself

### Requirement: Choices ledger entry content

Each ledger entry SHALL record: the choice (headline plus a concrete scenario),
the gap (what the spec or design left unspecified), the reach (what the choice
constrains or enables for future work), a verdict (`sound`, `unsound`, or
`needs-user`) with rationale, a confidence level (`low`, `medium`, or `high`),
and provenance (commit range and touched files). Each entry SHALL carry a
content-derived `stable_id` so that re-running the audit is idempotent for
unchanged decisions. Each entry SHALL either cross-reference the matching
self-reported decision as `<change-id>#D<n>` (optionally phase-qualified) or
be flagged `self_reported: false` when the implementer did not report it.

#### Scenario: Unreported decision is flagged

- WHEN the auditor identifies a decision in the diff that has no matching
  `Decisions` bullet in the change's `session-log.md`
- THEN the ledger entry SHALL set `self_reported: false`
- AND the entry SHALL still include gap, reach, verdict, and confidence

#### Scenario: Re-audit is idempotent

- WHEN the audit runs twice over the same commit range with no new commits
- THEN entries for unchanged decisions SHALL keep the same `stable_id`
- AND no duplicate entries SHALL be appended

### Requirement: Least-confident-first ranking

The rendered `choices.md` SHALL order entries ascending by confidence
(`low` before `medium` before `high`), and within equal confidence SHALL order
verdicts `needs-user`, then `unsound`, then `sound`. The ranking SHALL be a
property of the renderer so it can be verified by a unit test against
`choices.json` fixtures.

#### Scenario: Rendering enforces the ranking invariant

- WHEN `choices.md` is rendered from a `choices.json` containing mixed
  confidence levels
- THEN the first entry SHALL be a lowest-confidence entry
- AND no entry SHALL appear before another entry of strictly lower confidence

### Requirement: Merge Conductor Invokes Iterate Skills

`/merge-pull-requests` in its default plan-then-execute path SHALL be allowed to
invoke `/iterate-on-plan` and `/iterate-on-implementation` as remediations for
open pull requests. Those invocations SHALL run in the iterate skill's managed
feature worktree and SHALL NOT write `main`. The merge skill remains the
sync-point for merges into `main`: it is user-invoked by default, or runs as a
scheduled invocation only under a declared sync window as defined by "Main
Receives Work Through PR Sync Points".

<!-- Scenario ID: skill-workflow.merge-invokes-iterate -->
#### Scenario: Merge-triggered iterate writes the feature branch only

- **WHEN** `/merge-pull-requests` invokes `/iterate-on-plan` or `/iterate-on-implementation` for a node
- **THEN** iterate SHALL enter or create the change's managed worktree before any mutation
- **AND** SHALL commit on the feature branch
- **AND** SHALL NOT commit to local `main`

<!-- Scenario ID: skill-workflow.merge-still-sync-point -->
#### Scenario: Merge remains the only main writer in the loop

- **WHEN** iterate returns and the node is mergeable
- **THEN** only `/merge-pull-requests` SHALL merge into `main`
- **AND** iterate SHALL NOT call `gh pr merge` or otherwise land the PR

#### Scenario: Scheduled merge conductor keeps iterate on the feature branch

- **WHEN** `/merge-pull-requests` runs as a scheduled invocation under a
  declared sync window and invokes `/iterate-on-plan` or
  `/iterate-on-implementation` for a node
- **THEN** iterate SHALL still commit only on the feature branch
- **AND** only the merge skill SHALL merge into `main`, subject to the window's
  `allowed_sources` and `auto_merge_ceiling`

### Requirement: Iterate Multi-Vendor Review Required When Called From Merge

When `/iterate-on-plan` or `/iterate-on-implementation` is invoked by the merge
conductor, multi-vendor review SHALL run as the iterate exit (the existing
`--vendor-review` path, which is already automatic in the coordinated tier).
The merge conductor SHALL pass `--vendor-review` explicitly so sequential-tier
sessions still dispatch. Disagreement on a finding at or above the remediation
threshold SHALL escalate to a human and SHALL NOT be treated as a merge signal.
Unanimous agreement SHALL NOT by itself prove correctness or release an
OpenSpec `proposal_acceptance` gate.

<!-- Scenario ID: skill-workflow.merge-iterate-always-vendor-review -->
#### Scenario: Merge-triggered iterate always requests vendor review

- **WHEN** the merge conductor invokes iterate for a node
- **THEN** the invocation SHALL include `--vendor-review`
- **AND** iterate SHALL dispatch `/parallel-review-plan` or `/parallel-review-implementation` after the iterate loop (subject to vendor CLI availability)
- **AND** a blocking disagreement SHALL be returned to the merge conductor as a halt, not a merge

### Requirement: Schema-Derived Review Prompt

Every review prompt the dispatcher, `converge()`, plan/implementation review
skills, or PR vendor-review path sends SHALL be built from the canonical
`review-findings.schema.json` via a shared helper. The prompt SHALL list every
required finding field and every enum value. The prompt SHALL NOT carry a
hand-copied field list that can drift from the schema.

#### Scenario: Converge prompt includes axis and severity

- **WHEN** `build_review_prompt()` is invoked
- **THEN** the returned prompt SHALL include the fields `axis` and `severity`
- **AND** SHALL include the enum values defined on those fields in
  `openspec/schemas/review-findings.schema.json`

#### Scenario: Skill prompt uses the same helper

- **WHEN** a plan or implementation review skill writes `review-prompt.md`
- **THEN** the required-field list in that prompt SHALL be produced by the
  same helper `vendor_review.py` uses
- **AND** a test SHALL fail if the helper's required-field set and the schema
  required-field set differ

### Requirement: Finding Coercion Before Validation

The dispatcher SHALL apply a contracted alias table to a parsed findings
payload before schema validation. Coercion SHALL NOT invent findings. Coercion
SHALL be logged. After coercion, schema validation remains mandatory and
fail-closed.

#### Scenario: Known type alias is coerced

- **WHEN** a vendor finding has `"type": "bug"`
- **THEN** coercion SHALL set `type` to `correctness`
- **AND** the wrapper SHALL record that a coercion occurred
- **AND** schema validation SHALL then pass for that field

#### Scenario: Iterate-on-plan axis rejected as type is coerced

- **WHEN** a vendor finding has `"type": "completeness"` or `"type": "testability"`
- **THEN** coercion SHALL replace `type` with a legal review-findings `type`
  enum value and SHALL set `axis` to `architecture` (completeness) or
  `correctness` (testability) when `axis` is missing
- **AND** schema validation SHALL NOT fail solely because of the original
  illegal `type`

#### Scenario: Missing severity filled from criticality

- **WHEN** a finding has `criticality` but omits `severity`
- **THEN** coercion SHALL fill `severity` from the contracted map
- **AND** the reverse fill SHALL apply when `severity` is present and
  `criticality` is omitted

#### Scenario: Unknown enum still fails closed

- **WHEN** a finding has `"type": "not-a-real-type"` that is not in the alias
  table
- **THEN** schema validation SHALL fail
- **AND** the dispatcher SHALL proceed to the repair retry rather than
  accepting the payload

### Requirement: Schema Repair Retry

On parse failure or post-coercion schema failure, the dispatcher SHALL
re-dispatch that vendor exactly once with the validator (or parse) errors and
an instruction to emit only a findings JSON object. A second failure SHALL
mark the vendor unsuccessful. The retry SHALL use the same timeout budget as
the original dispatch.

#### Scenario: Invalid JSON is repaired

- **WHEN** the first dispatch returns stdout that does not parse as a findings
  object
- **THEN** the dispatcher SHALL send one repair dispatch whose prompt includes
  the parse error
- **AND** if the repair stdout parses and validates, the vendor SHALL be
  `success=True`

#### Scenario: Repair is not unbounded

- **WHEN** the repair dispatch also fails to parse or validate
- **THEN** the vendor SHALL be `success=False`
- **AND** the dispatcher SHALL NOT send a third dispatch for that vendor in
  that round

### Requirement: Raw Vendor Output Sidecar

The dispatcher and in-process `converge()` checkpoint SHALL persist the full
stdout (and stderr if non-empty) of every vendor dispatch next to the findings
file, for both success and failure. The sidecar SHALL NOT be truncated to 500
characters.

#### Scenario: Failed dispatch keeps full stdout

- **WHEN** a vendor returns invalid JSON longer than 500 characters
- **THEN** a sidecar file under the output / checkpoint directory SHALL contain
  the complete stdout
- **AND** the `ReviewResult.error` message MAY still be a short summary

#### Scenario: Successful dispatch also keeps stdout

- **WHEN** a vendor returns valid findings
- **THEN** the sidecar SHALL still be written
- **AND** the findings file SHALL still be written as today

### Requirement: Per-Vendor Dispatch Timeout Budget

`dispatch_and_wait` and `CliVendorAdapter.dispatch` SHALL take a per-vendor
timeout from a versioned budget table. `converge()` SHALL pass that budget (or
an explicit override) into `dispatch_and_wait` and SHALL NOT rely on the
function's default `timeout_seconds=300`. A CLI `--timeout` flag SHALL override
the table for every vendor in that invocation.

#### Scenario: Converge passes a timeout

- **WHEN** `converge()` dispatches a review round
- **THEN** the call to `dispatch_and_wait` SHALL include a `timeout_seconds`
  argument derived from the budget table or an override
- **AND** it SHALL NOT omit the argument

#### Scenario: Claude uses a longer budget than the historical 300s default

- **WHEN** a `claude_code` review is dispatched with the default table
- **THEN** the subprocess timeout SHALL be at least 720 seconds

#### Scenario: CLI override wins

- **WHEN** the dispatcher CLI is invoked with `--timeout 120`
- **THEN** every vendor in that invocation SHALL be killed at 120 seconds

### Requirement: Judgment Ingest for Model Reviewers

Findings produced by CLI or SDK model-review dispatch SHALL be ingested with
`evidence_class=judgment` unless the caller explicitly declares the ingest as
deterministic. A findings payload SHALL NOT be allowed to promote itself to
`deterministic`. Deterministic emitters (tests, linters, playwright-validator,
gen-eval) SHALL pass `evidence_class=deterministic` at ingest.

#### Scenario: CLI review findings are judgment

- **WHEN** `CliVendorAdapter.dispatch` returns a valid findings object
- **THEN** each finding that the caller did not declare deterministic SHALL
  have `evidence_class` equal to `judgment` after ingest

#### Scenario: Payload cannot self-promote

- **WHEN** a model returns `"evidence_class": "deterministic"`
- **AND** the caller did not declare deterministic ingest
- **THEN** the ingested finding SHALL still be `judgment`

### Requirement: Empty Or Blinded Review Is Not Success

A vendor dispatch SHALL be `success=True` only when a findings object parsed
and validated (after coercion and optional repair). An empty `findings` array
SHALL NOT count as success if the elapsed time is below a configured floor
(default 15 seconds) or if the raw output classified as AUTH, UNAVAILABLE, or
CAPACITY.

#### Scenario: Fast empty findings do not meet quorum

- **WHEN** a vendor returns `{"findings": []}` in under 15 seconds
- **THEN** `success` SHALL be false
- **AND** the vendor SHALL NOT increment `quorum_received`

#### Scenario: Timeout does not produce a successful empty review

- **WHEN** a vendor is killed by the timeout
- **THEN** `success` SHALL be false
- **AND** if at least two other vendors returned valid findings, synthesis
  SHALL proceed
- **AND** `converge()` SHALL NOT return `reason="quorum_lost"` solely because
  of that timeout

### Requirement: Choices audit workflow integration

The implementation workflow SHALL invoke the choices audit non-blockingly after
its converged review step and before its final summary, and the audit SHALL
also be invocable standalone against any change id or commit range. Validation
and cleanup gates SHALL surface open `needs-user` entries from the ledger at
their existing human decision points, in the same manner deferred tasks are
surfaced; they MUST NOT introduce a new blocking gate for the audit.

A standalone commit-range audit SHALL NOT write into `openspec/changes/`. Its
ledger pair SHALL be persisted under a run-scoped directory dedicated to
standalone audits, and the audited range SHALL be recoverable from the ledger's
own contents rather than from the path it was written to.

#### Scenario: Workflow invocation is non-blocking

- WHEN `iterate-on-implementation` completes its convergence loop and the
  choices audit fails (the driver reports an internal error or the step
  raises) or is unavailable (the skill is not installed, or no independent
  sub-agent can be dispatched)
- THEN the workflow SHALL log a single warning naming the reason
- AND SHALL continue to its summary step with a non-failing outcome
- AND the workflow SHALL NOT commit a partial ledger pair: when only one of
  `choices.json` and `choices.md` was produced, the workflow SHALL treat the
  audit as failed and leave neither file staged

#### Scenario: needs-user entries surface at the validation gate

- WHEN `validate-feature` reaches its human gate and the change's ledger
  contains entries with verdict `needs-user`
- THEN each such entry SHALL be listed in the gate presentation with its
  `stable_id`, confidence and choice headline, least-confident first
- AND the validation result (`PASS`/`FAIL`) SHALL be the same as it would be
  without the ledger
- AND the gate's approve/reject semantics SHALL otherwise remain unchanged

#### Scenario: needs-user entries surface at the cleanup gate

- WHEN `cleanup-feature` reaches its pre-archive decision point and the
  change's ledger contains entries with verdict `needs-user`
- THEN each such entry SHALL be listed with its `stable_id`, confidence and
  choice headline, least-confident first
- AND archive SHALL proceed on the user's existing confirmation without an
  additional gate
- AND the entries SHALL be archived unchanged with the change directory

#### Scenario: Absent or empty ledger is silent at the gates

- WHEN `validate-feature` or `cleanup-feature` reaches its decision point and
  the change has no `choices.json`, or has one with no `needs-user` entries
- THEN the presentation SHALL say so explicitly, in that gate's own
  established form, rather than omitting the subject
- AND the two cases SHALL be distinguishable from each other: "no ledger" and
  "a ledger with nothing open" MUST NOT render identically
- AND neither skill SHALL fail, warn, or prompt on the missing entries

#### Scenario: Standalone invocation against a commit range

- WHEN `/audit-choices` is invoked with a single `<base-sha>..<head-sha>`
  argument and no change directory
- THEN the skill SHALL take the audited base and head from that argument
  rather than resolving them from a change's base commit
- AND the ledger it persists SHALL record `change_id` as
  `range:<base-sha>..<head-sha>`
- AND the ledger pair SHALL be written to a run-scoped directory outside
  `openspec/changes/`, leaving no directory named after the commit range
- AND `audited_range` SHALL carry both full shas, so the audited range is
  recoverable without reading the path
- AND `latest.json` and `latest.md` at the standalone-audit root SHALL be
  updated to copies of that run's pair, so the most recent standalone audit is
  reachable without knowing its run id
- AND the driver SHALL exit with status 0

#### Scenario: A change-id audit is unaffected by the range-form destination

- WHEN `/audit-choices` is invoked with a change id
- THEN the ledger pair SHALL be written to
  `openspec/changes/<change-id>/choices.json` and `choices.md`, exactly as
  before
- AND no file SHALL be written under the standalone-audit directory

#### Scenario: Standalone audit output is bounded

- WHEN the number of run directories under the standalone-audit root exceeds
  the configured retention count
- THEN the oldest of those run directories SHALL be moved to an archive
  subdirectory of that root rather than deleted
- AND no run's ledger pair SHALL be destroyed by retention
- AND a retention failure SHALL NOT change the outcome of a run whose ledger
  pair was written: the run SHALL still report success with both paths set

### Requirement: Gate-Time Review Ledger

The convergence loop SHALL persist findings to
`openspec/changes/<change-id>/.review-ledger/ledger.json` with statuses
`open`, `addressed`, `retired`, and `parked`. Each item SHALL have a stable
id that survives rounds. New consensus findings SHALL merge into an existing
id when the synthesizer match score meets the threshold or the fingerprint
matches.

#### Scenario: Same defect keeps its id

- **WHEN** round 2 synthesizes a finding that matches a round-1 ledger item
- **THEN** the ledger SHALL keep the same `id`
- **AND** SHALL update `last_seen_round` to 2

#### Scenario: Ledger created on first round

- **WHEN** `converge()` runs and `.review-ledger/` does not exist
- **THEN** the directory and `ledger.json` SHALL be created
- **AND** the loop SHALL NOT fail solely because the ledger was absent

### Requirement: Compact Before New Hunt

Before dispatching round N>1, the loop SHALL compact the ledger against
current `HEAD`: retire items whose file is gone or whose description tokens
no longer appear in the file (or line window); return `addressed` items to
`open` if tokens remain.

#### Scenario: Fixed finding is retired

- **GIVEN** an open finding whose description tokens no longer appear in
  `file_path`
- **WHEN** compact runs
- **THEN** the item status SHALL be `retired`

#### Scenario: Claimed fix that did not take reopens

- **GIVEN** an `addressed` finding whose tokens still appear in `file_path`
- **WHEN** compact runs
- **THEN** the item status SHALL be `open`

### Requirement: Fresh Review Resolves Re-verified Items

After merging a round's findings, the loop SHALL retire every item that was
`open` when the round's review packet was built (and so was listed for
re-verification) and that the round's quorum review did not re-raise. The
loop SHALL record the round in the item's `resolution` and SHALL NOT delete
the item. Compact's token presence alone SHALL NOT keep such an item open.

#### Scenario: Fixed finding the fresh review no longer raises resolves

- **GIVEN** a blocking finding that compact reopened because its tokens
  survive the fix
- **WHEN** the next round's review reports no matching finding
- **THEN** the item status SHALL be `retired` with a `resolution` naming the
  round
- **AND** the item SHALL remain in the ledger

#### Scenario: Finding the fresh review still raises stays open

- **GIVEN** an open finding listed for re-verification
- **WHEN** the round's review reports a matching finding
- **THEN** the item status SHALL remain `open`

### Requirement: Delta Review After Round One

Round N>1 review prompts SHALL include open ledger items and the last-fix
diff, and SHALL forbid re-opening `retired` or `parked` items. Round N>1
SHALL NOT be a cold review of the whole artifact.

#### Scenario: Round 2 prompt carries the ledger

- **WHEN** `build_review_prompt` is called for round 2
- **THEN** the prompt SHALL contain the open ledger item descriptions
- **AND** SHALL contain the last-fix diff or an explicit empty-diff marker
- **AND** SHALL instruct the reviewer not to re-open retired or parked items

### Requirement: Parked Disagreement Does Not Abort

When consensus classifies a finding as `disagreement`, the loop SHALL set
that ledger item to `parked`, append it to
`openspec/changes/<change-id>/reviews/parked-disagreements.json`, and
continue with remaining blocking items. The loop SHALL NOT return
`reason="disagreement"`.

#### Scenario: Disagreement plus agreed blocking continues

- **GIVEN** one disagreement finding and one confirmed high deterministic
  finding
- **WHEN** the round's consensus is processed
- **THEN** `fix_callback` SHALL be invoked with the confirmed finding
- **AND** the disagreement SHALL be written to `parked-disagreements.json`
- **AND** `converge()` SHALL NOT return `reason="disagreement"`

#### Scenario: Only disagreement remaining is convergence with leftovers

- **GIVEN** the only remaining consensus findings are disagreements
- **WHEN** the exit condition is checked
- **THEN** the loop SHALL return `converged=True`
- **AND** `escalate_findings` SHALL contain the parked items

### Requirement: Scoped Fix Cluster

`fix_callback` SHALL receive only current blocking ledger items. Allowed
write paths SHALL be each item's `file_path` (plus the spec file when
`type` is `spec_gap`). The fix prompt SHALL forbid new architecture and
out-of-scope edits. Post-fix Layer A validation SHALL run before the next
vendor panel.

#### Scenario: Fix is scoped to cited files

- **GIVEN** a blocking finding with `file_path=src/api.py`
- **WHEN** `fix_callback` is invoked
- **THEN** the allowed-path list SHALL contain `src/api.py`
- **AND** SHALL NOT contain unrelated package paths

#### Scenario: Out of scope fix is rejected

- **GIVEN** a fix dispatch scoped to `src/api.py`
- **WHEN** the fix modifies `src/frontend/app.tsx`
- **THEN** the system SHALL reject the fix as a scope violation

### Requirement: Supervised Background Dispatch Boundary

The skill workflow SHALL treat a supervised background Autopilot agent as an isolated write-capable worker whose public result is the supervised-dispatch result contract rather than its conversation transcript.

#### Scenario: Background agent completes normally
- **WHEN** a supervised Autopilot agent finishes in its verified managed worktree
- **THEN** the host returns a schema-valid outcome and handoff identifier through `dispatch_fn`
- **AND** the parent supervisor does not copy the child transcript into its session or durable state

#### Scenario: Background agent fails without a handoff
- **WHEN** a supervised Autopilot agent exits unsuccessfully and produces no valid handoff
- **THEN** the host returns a correlated failed outcome with a bounded reason
- **AND** the roadmap failure policy handles the failure without treating transcript text as executable context

#### Scenario: Inspect the parent session after two child runs
- **WHEN** a fake host-event capture adapter drives two background child sessions whose transcripts contain unique sentinels and whose public results are schema-valid
- **THEN** the adapter-captured parent-session event stream contains only requests, task handles, lease events, and the two structured outcomes, with no transcript sentinel
- **AND** checkpoint, learning, handoff, and supervisor-record outputs contain no transcript sentinel

### Requirement: Outbox-Ordered Optional Queue Projection

The autopilot state machine SHALL provide an optional queue-projection callback that runs only after the authoritative `loop-state.json` write succeeds. Projection failure SHALL leave the new loop-state durable and SHALL be repairable by invoking reconciliation from the loaded loop-state on resume. With no callback, the state machine SHALL perform no coordinator import, probe, or request.

#### Scenario: State persists before projection

- **GIVEN** a phase transition produces a new loop-state
- **AND** a coordinated caller injected a projection callback
- **WHEN** the transition is persisted
- **THEN** the loop-state write SHALL complete before the callback begins
- **AND** a callback failure SHALL NOT revert the persisted state

#### Scenario: Crash window repairs on resume

- **GIVEN** a process terminates after loop-state persistence but before queue submission
- **WHEN** autopilot resumes with a coordinated reconciliation callback
- **THEN** it SHALL load the authoritative loop-state first
- **AND** it SHALL request reconciliation for the loaded `(change_id, phase, transition_sequence=total_iterations)` before phase execution
- **AND** it SHALL set `transition_sequence` from `LoopState.total_iterations`, not `LoopState.iteration`
- **AND** it SHALL NOT derive any loop-state field from the queue response

#### Scenario: Fallback tiers remain coordinator-free

- **GIVEN** local-parallel or sequential execution supplies no projection callback
- **WHEN** the state machine starts, transitions, or resumes
- **THEN** it SHALL make zero coordinator queue calls
- **AND** existing execution behavior SHALL remain unchanged

### Requirement: Roadmap Approval Gate

The trust-posture contract SHALL define a ninth gate, `roadmap_approval`, that fires when the supervise `cycle` verb asks the operator to authorize a roadmap's DAG of items. `shared.trust_posture.Gate` SHALL enumerate it, `TRUST_POSTURE.template.md` SHALL ship it as `block`, and every schema that embeds the gate enum — `openspec/schemas/trust-posture.schema.json`, `gate-decision.schema.json`, `gate-request.schema.json`, `supervisor-record.schema.json`, and `supervisor-record-mirror.schema.json` — SHALL accept it. An absent `TRUST_POSTURE.md` or an omitted entry SHALL resolve `roadmap_approval` to `block`. `shared.approval_gate` SHALL expose public `console_decision(gate, posture, approved, note)` and `build_gate_decision_record(decision, *, phase, extra)` helpers and an `ApprovalGate.check_filed(gate, approval_id, *, notified)` method that interprets a previously filed coordinator approval with the same status mapping `evaluate` uses (`approved` → proceed, `denied` → rejected, `expired` → the default action, `pending` → no decision), resolving the gate's disposition from the live posture and taking `notified` from the caller's prior record rather than assuming delivery, so an undelivered notification can never be upgraded from a fail-closed block to a `proceed` default; `skills/autopilot/scripts/runner.py` and `autopilot.py` SHALL delegate to the shared helpers so console decisions and ledger records share one shape. The prose-free gate test SHALL cover `skills/supervise/SKILL.md` as well as `skills/autopilot/SKILL.md`.

#### Scenario: Nine gates enumerated and representable
- **WHEN** `test_trust_posture.py` enumerates `Gate` and validates a contract that sets every gate
- **THEN** there SHALL be exactly nine members including `roadmap_approval`
- **AND** the template SHALL validate and resolve every gate to `block`
- **AND** `test_gate_schemas.py::test_gate_enum_matches_trust_posture` SHALL find the same nine values in `gate-request.schema.json` and `gate-decision.schema.json`, and the supervisor-record and mirror schemas SHALL accept a `pending_gates[]` entry with `gate: roadmap_approval`

#### Scenario: Absent posture keeps roadmap approval human
- **GIVEN** no `TRUST_POSTURE.md`
- **WHEN** `ApprovalGate.evaluate(Gate.ROADMAP_APPROVAL, …)` runs
- **THEN** the decision SHALL be `BLOCKED` with resolution `posture_block` and `posture_present: false`

#### Scenario: Autopilot call-site invariant is unchanged
- **WHEN** `test_gate_call_sites.py` runs
- **THEN** each of autopilot's seven gates still has exactly one `gates.evaluate(Gate.X` call site
- **AND** `roadmap_approval`, like `replan_required`, has no call site in `autopilot.py`
- **AND** `roadmap_approval` SHALL have exactly one call site in `skills/supervise/scripts/gate_router.py`, as `replan_required` has exactly one in the roadmap orchestrator, so excluding it from autopilot's set does not exempt it from the one-call-site invariant

#### Scenario: Grep finds no prose-only gate in the supervise skill
- **WHEN** the prose-free gate test scans `skills/supervise/SKILL.md` for the phrases `Then **stop**`, `Accept only durable roadmap-altitude approval`, and `Only a parked `pending_gate` or `policy_pause` may resume with a durable `approval_ref``
- **THEN** none SHALL be present outside a `gate-check` / `gate-answer` / `gate-log` protocol block
- **AND** every backticked or `Gate.`-qualified occurrence of a gate name in that file SHALL be inside such a block, the backtick rule being what keeps the ordinary English word `merge` in unrelated prose from reading as a gate reference
- **AND** the gates supervise is expected to name — `roadmap_approval`, `escalate_resume`, and a parked child's gate — SHALL each have such a block, and the check SHALL be keyed by `trust_posture.Gate` so a renamed member fails rather than silently disappears

#### Scenario: Late coordinator answer is interpreted by the gate service
- **GIVEN** an `ApprovalGate` whose coordinator reports a previously filed approval as `approved`
- **WHEN** `check_filed(Gate.ROADMAP_APPROVAL, approval_id, notified=True)` is called
- **THEN** it SHALL return a decision with outcome `proceed`, resolution `approved`, and that `approval_id`, and SHALL record it to the audit sink
- **AND** when the coordinator reports `pending` it SHALL return `None` and record nothing, regardless of `notified`
- **AND** when the coordinator reports `expired` and the caller passes `notified=True`, it SHALL apply the live posture's `default_action`
- **AND** when the coordinator reports `expired` and the caller passes `notified=False` — the state a `default_action: proceed` gate reaches today because `BridgeCoordinatorClient.push_notification` always returns `False` — it SHALL return `None` and leave the fail-closed block standing
- **AND** the caller SHALL supply `notified` from the gate-decision record's own persisted `notified` field, never a literal or a default, so the block-standing arm above is the one every production `roadmap_approval` timeout reaches
- **AND** when the coordinator is unreachable it SHALL return a `BLOCKED` / `coordinator_unreachable` decision rather than raise

### Requirement: Canonical durable state-artifact inventory

The repository SHALL provide one canonical guide that documents the five durable orchestration artifact classes: per-change loop state, roadmap checkpoint state, roadmap learning entries, phase records, and handoff documents. For each class, the guide SHALL state its path, holder/scope, canonical writer, authority, consumers, and missing or stale behavior.

#### Scenario: All durable classes are discoverable

- **WHEN** a contributor opens the durable state-artifacts guide
- **THEN** all five artifact classes SHALL be named with their exact repository or coordinator path
- **AND** every class SHALL identify its holder, writer, authority, consumers, and missing/stale behavior

#### Scenario: Advisory state conflicts with authoritative state

- **WHEN** a handoff, phase record, learning entry, or queue projection conflicts with a valid loop-state or roadmap checkpoint record for the same scope
- **THEN** the authoritative record SHALL win
- **AND** the conflict SHALL be reported rather than silently merged

### Requirement: Deterministic fresh-session rehydration

The guide SHALL distinguish bootstrap discovery from canonical verification and SHALL define this ordered rehydration sequence for a fresh supervisor session: bootstrap locator, roadmap definition, roadmap execution state, change execution state, learning context, phase history, handoff context, and projection rebuild. The learning-context stage SHALL use a bounded recent-learning window without making its numeric bound part of this documentation contract.

#### Scenario: Fresh supervisor session resumes active work

- **WHEN** a fresh supervisor session receives a supervisor handoff or tracked mirror
- **THEN** it SHALL use that artifact only to locate candidate active roadmaps and changes
- **AND** it SHALL verify roadmap checkpoints before per-change loop state
- **AND** it SHALL load learnings, phase records, and bounded handoff context only after authoritative state
- **AND** it SHALL rebuild coordinator and queue projections only after advisory context has been reconciled with authoritative state

#### Scenario: Never-started roadmap has no checkpoint

- **WHEN** a roadmap definition exists but no locator or advisory record claims prior execution progress
- **AND** its canonical checkpoint does not yet exist
- **THEN** rehydration SHALL treat the roadmap as never started rather than degraded
- **AND** it SHALL NOT synthesize a checkpoint from the roadmap definition or advisory context

#### Scenario: Canonical state is missing

- **WHEN** a bootstrap handoff names an active roadmap or change whose canonical checkpoint or loop-state artifact is missing
- **THEN** rehydration SHALL report a degraded or inconsistent state
- **AND** it SHALL NOT reconstruct authoritative phase state from the handoff, learning log, phase record, or queue

### Requirement: Workflow skill documentation references the canonical guide

The canonical `autopilot`, `autopilot-roadmap`, `session-log`, `supervise`, `implement-feature`, and `validate-feature` skill sources SHALL carry the repository-relative `docs/guides/state-artifacts.md` reference for shared ownership and replay semantics while retaining their phase-specific commands and gate rules.

#### Scenario: Relevant skill documentation is audited

- **WHEN** the focused state-artifact documentation test inspects the relevant canonical skill sources
- **THEN** each of the six named sources SHALL reference `docs/guides/state-artifacts.md`
- **AND** the supervise rehydration section SHALL follow the guide's ordered canonical verification sequence

#### Scenario: Runtime skill mirrors are installed

- **WHEN** the canonical changed skills are installed into `.agents` and `.claude`
- **THEN** each changed mirror SHALL be byte-identical to its canonical `skills/` source

### Requirement: Review Packet As Default Input

The dispatcher and `converge()` SHALL build a review packet before dispatch
containing: the schema-derived prompt contract, a unified or last-fix diff,
traced spec excerpts, and open ledger items when a ledger exists. The packet
SHALL be written to the round directory with a checksum. When the packet is
under the contracted size budget, the prompt SHALL tell the reviewer the
packet is complete and not to explore the repo for missing artifacts.

#### Scenario: Packet includes diff and schema contract

- **WHEN** a review round is dispatched
- **THEN** the round directory SHALL contain a packet file whose body includes
  a diff hunk header or an explicit empty-diff marker
- **AND** includes the required finding fields from the canonical schema

#### Scenario: Missing ledger still builds a packet

- **WHEN** `.review-ledger/` is absent
- **THEN** the packet SHALL still be built from diff, specs, and schema
  contract
- **AND** dispatch SHALL proceed

#### Scenario: Over-budget packet sets tools overflow

- **WHEN** the packet body exceeds the contracted size budget
- **THEN** the packet metadata SHALL set `tools_overflow` true
- **AND** the prompt SHALL allow Read/Grep to recover truncated context

### Requirement: Verify-Then-Wire Structured Output

A vendor's review-mode CLI SHALL gain structured-output / JSON-schema flags
only after an empirical probe recorded in this change's contracts marks that
vendor `verified`. Unprobed or absent flags SHALL leave the vendor on the
phase-1 prompt path. The dispatcher SHALL NOT guess flags.

#### Scenario: Grok remains schema-injected

- **WHEN** a grok review is dispatched
- **THEN** the command SHALL include `--json-schema` with the canonical
  schema sentinel or its injected value

#### Scenario: Unprobed vendor is not given Grok's flags

- **WHEN** a vendor whose structured-output row is `unprobed` or `absent`
  is dispatched
- **THEN** the command SHALL NOT include Grok's `--json-schema` sentinel
  unless that vendor's own probe recorded `verified`

### Requirement: Review Mode Model and Thinking from Tier Map

The review dispatcher (`review_dispatcher.py`) SHALL resolve each reviewer's
model and optional thinking level from the provider tier map (YAML-backed
`model_aliases`, typically the `premium` tier for review) and SHALL inject
vendor-specific thinking/effort flags via a shared `thinking_flags` helper
when building the review CLI command.

`agents.yaml` SHALL NOT hardcode premium model ids or effort/reasoning flags
as the source of truth for review mode. Non-review dispatch modes MAY retain
`cli.model` / fallbacks for capacity retry, but review-mode model and thinking
policy SHALL come from the tier map.

#### Scenario: Review resolves premium from the tier map

- **GIVEN** `archetypes.yaml::model_aliases.<provider>.premium` defines a
  model (and optional thinking)
- **WHEN** the dispatcher builds a `--mode review` command for that provider's
  agent
- **THEN** the effective model SHALL be the premium map entry's model
- **AND** when thinking is present, vendor thinking flags SHALL be injected by
  the helper
- **AND** review SHALL NOT depend on a hardcoded premium model id in
  `agents.yaml` as policy

#### Scenario: Thinking flags are vendor-translated

- **GIVEN** a resolved thinking value for a known vendor
- **WHEN** `thinking_flags` runs
- **THEN** it SHALL return that vendor's CLI flag fragment(s) (e.g. Claude
  `--effort`, Codex `model_reasoning_effort`, Grok reasoning-effort)
- **AND** for an unknown vendor it SHALL return no flags without failing model
  selection

#### Scenario: agents.yaml does not author review premium policy

- **WHEN** review-mode configuration in `agents.yaml` is inspected for policy
  source
- **THEN** it SHALL NOT be the authored source of premium model ids or
  effort/reasoning flags for review
- **AND** changing `model_aliases.<provider>.premium` alone SHALL be
  sufficient to change review model/thinking after reload

### Requirement: Compact-Pending Flag Keyed on Session Identity

The compact hooks SHALL key the compact-pending flag file on an identity that the Stop and PreCompact hooks each derive from their own hook payload, so that one session's pending `/compact` request neither suppresses nor re-arms another session's triggers.

The identity SHALL be resolved in the order: hook-payload `session_id`, `SESSION_ID` environment variable, `AGENT_ID` environment variable, a hash of the payload `transcript_path`, and finally `unknown`. It SHALL be sanitized to be filesystem-safe.

#### Scenario: Flag named after the payload session id

- **WHEN** the Stop hook requests `/compact` and its payload carries `session_id` `S`
- **AND** `AGENT_ID` is unset
- **THEN** the hook SHALL create `~/.claude/compact-pending-S.flag`
- **AND** SHALL NOT create `compact-pending-unknown.flag`
- **AND** the block reason SHALL identify the session as `session=S`

#### Scenario: One session's flag does not suppress another session

- **WHEN** `compact-pending-A.flag` exists
- **AND** the Stop hook runs for session `B` above the threshold
- **THEN** the hook SHALL request `/compact` for session `B`

#### Scenario: PreCompact clears the flag its session's Stop hook created

- **WHEN** the Stop hook created the flag for session `S`
- **AND** the PreCompact hook runs with a payload carrying `session_id` `S`
- **THEN** the PreCompact hook SHALL remove that flag
- **AND** the next Stop above the threshold SHALL request `/compact` again

### Requirement: Pre-Compact Snapshot Uses Only the Session's Handoffs

The `precompact_handoff.py` hook SHALL build its pre-compact snapshot from the newest handoff that belongs to the session in its payload, using the same ownership rule as the phase-boundary detector.

#### Scenario: Another session's newer handoff is ignored

- **WHEN** the session owns handoff `H1`
- **AND** a newer handoff `H2` exists for a change the session never mentioned
- **THEN** the snapshot SHALL be built from `H1`

### Requirement: Skill-Authored Model Vocabulary from Archetypes

Skills under `skills/**/SKILL.md` (and skill-owned templates that instruct
dispatch) SHALL treat `agent-coordinator/archetypes.yaml` as the vocabulary
source for model and thinking selection. When describing which model to use,
skills SHALL name archetypes and/or tiers from that file (via phase mapping
or explicit tier), not raw harness model names or versions as default policy.

Dispatch examples that invoke a harness (`Task`, `Agent`, or vendor CLI) SHALL
resolve to harness-specific model ids at runtime and MUST NOT embed those ids
as the authored selection policy. Observed resolved ids MAY appear in run
artifacts or escape-hatch override documentation when clearly labeled as
non-default.

#### Scenario: Dispatch examples do not hardcode model versions

- **WHEN** a skill documents a fenced harness dispatch that selects a model
- **THEN** the selection policy in that example SHALL reference archetype/tier
  resolution (or an already-resolved variable produced by that resolution)
- **AND** SHALL NOT use a string-literal raw model id as the policy source

#### Scenario: Narrative defaults use tier or vendor-role language

- **WHEN** a skill describes a default generator or annotator model in prose
- **THEN** it SHALL name an archetype, tier, or vendor role resolved from the
  tier map
- **AND** SHALL NOT present a concrete model version string as the standing
  default

#### Scenario: Dual-vendor annotation resolves two economy tiers

- **WHEN** `cite-requirements` (or similar) dispatches two annotators for
  diversity
- **THEN** each annotator’s model SHALL be obtained by resolving a cheap/fast
  (`economy`) tier for a distinct provider
- **AND** the skill SHALL NOT hardcode the two model ids as selection policy

### Requirement: Discovery generators emit canonical candidate work

Bug-scrub, improve-harness, and explore-feature MUST be capable of emitting
candidate-work stubs that conform to `openspec/schemas/candidate-work.schema.json`
while preserving their existing rich artifacts.

#### Scenario: Bug-scrub promotes a finding

- **WHEN** an eligible bug-scrub finding is promoted to candidate work
- **THEN** the emitted stub SHALL validate against the canonical schema
- **AND** provenance SHALL identify the bug-scrub report and finding ID
- **AND** the existing bug-scrub report SHALL remain unchanged

#### Scenario: Improve-harness emits a capability-gap candidate

- **WHEN** improve-harness emits candidate work for a ranked capability gap
- **THEN** the emitted stub SHALL validate against the canonical schema
- **AND** provenance SHALL identify the report and source entry IDs
- **AND** the legacy markdown proposal-stub path SHALL remain available during the migration window

#### Scenario: Explore-feature emits shortlist candidates

- **WHEN** explore-feature persists a ranked shortlist
- **THEN** every eligible untracked opportunity SHALL have a schema-valid candidate-work projection
- **AND** the rich HMW, lens, and rejected-alternative data SHALL remain in `opportunities.json`
- **AND** every projected opportunity SHALL provide a stable opportunity ID
- **AND** already-scaffolded opportunities SHALL NOT create duplicate candidate work
- **AND** hinted or derived IDs SHALL be normalized to the canonical change-ID prefixes
- **AND** only blockers resolving to exact change IDs SHALL populate `depends_on`
- **AND** prose blockers SHALL remain inert rationale or tags

#### Scenario: Producers assign comparable priority

- **WHEN** supported generators project entries into a mixed candidate batch
- **THEN** each adapter SHALL map source evidence onto the shared five-band priority scale
- **AND** source-local rank SHALL NOT be treated as an unbounded cross-generator priority
- **AND** explore-feature SHALL apply its documented 1.0..3.3 weighted-score formula (`focus_match` 0 through 3) and fixed bands rather than mapping shortlist position
- **AND** explore-feature SHALL NOT emit priority 1 because its source contract has no critical or immediate field

#### Scenario: Producer prefixes are normalized

- **WHEN** bug-scrub or improve-harness receives a `fix-` or unprefixed suggested ID
- **THEN** the adapter SHALL normalize it to the canonical `update-` prefix
- **AND** an already canonical add/update/remove/refactor prefix SHALL remain unchanged

#### Scenario: Derived candidate identity is stable

- **WHEN** the same producer source is projected after line, title, report path, collector order/rank, or non-identity provenance changes
- **THEN** its derived suggested ID SHALL remain unchanged
- **AND** the identity object SHALL contain exactly `generator` and `source_id`
- **AND** bug-scrub SHALL use `bug-finding-<semantic-hash>`, improve-harness SHALL use the trimmed, whitespace-collapsed, lowercase capability gap, and explore-feature SHALL use the exact stable opportunity ID
- **AND** bug-scrub base semantic JSON SHALL contain exactly `source`, `source_key`, `category`, `file_path`, `detail`, `origin_change_id`, and `origin_artifact_path`, with one-based `occurrence` as the exact eighth final fingerprint field
- **AND** paths SHALL map `None` to empty and otherwise only slash-normalize while preserving internal whitespace
- **AND** detail SHALL lstrip before matching, strip only an exact full `<file_path>:<numeric-line>:` prefix independent of line metadata, SHALL NOT strip a basename-only prefix, SHALL slash-normalize only the prefix comparison while preserving message backslashes, and SHALL then whitespace-collapse
- **AND** bug-scrub `source_key` SHALL retain exact pytest/security/other collector key strings while applying only the specified volatile ruff/mypy/marker line-suffix, architecture/deferred ordinal, and OpenSpec transformations
- **AND** equal base identities SHALL receive deterministic occurrence ordinals after sorting by `(line_missing, line, origin_task_number, raw str(original_finding_id), report_index)` with no redundant origin path, so repeated equivalent findings remain distinct while singleton line shifts and global collector reorder remain stable
- **AND** bug-scrub SHALL exclude the unmodified finding ID, line, age, origin line/task/index, severity, title, report path, and collector order/rank from base semantic identity while retaining the original finding ID in provenance
- **AND** `semantic-hash` SHALL be the first 16 lowercase SHA-256 hex characters of final canonical JSON, and distinct final fingerprints that collide on the compact source ID MUST fail the complete batch
- **AND** the readable base SHALL derive only from `source_id` by the documented ASCII slug algorithm and `item` fallback
- **AND** canonical serialization SHALL use sorted keys, compact comma/colon separators, unescaped Unicode, and UTF-8 before SHA-256
- **AND** explicit source hints SHALL remain normalized but unsuffixed
- **AND** duplicate final IDs MUST fail the whole batch before replacement

#### Scenario: Bug-scrub mappings reject unknown labels

- **WHEN** bug-scrub projects findings from its supported categories and severities
- **THEN** effort SHALL follow the exhaustive category-only mapping
- **AND** severity SHALL be trimmed, lowercased, and mapped through the critical/high/medium/low/info priority vocabulary
- **AND** an unknown category or severity MUST fail the complete sidecar with a concise validation error before replacement

#### Scenario: Improve-harness effort is independent of urgency

- **WHEN** improve-harness projects gaps with equal `max_severity` but different affected-skill counts
- **THEN** priority SHALL remain equal while effort SHALL follow the documented affected-skill bands
- **AND** missing affected-skill evidence SHALL map to M with an `effort-estimate-default` tag
- **AND** `max_severity` SHALL be trimmed, lowercased, and mapped through the critical/high/medium/low vocabulary
- **AND** an unknown `max_severity` MUST fail with a concise validation error before candidate-sidecar replacement

#### Scenario: Explicit sidecar destination collides

- **WHEN** a producer targets an existing valid non-empty candidate batch owned by another generator
- **THEN** it MUST refuse replacement and identify the generator collision
- **AND** the existing destination bytes SHALL remain unchanged

#### Scenario: Candidate batch validation fails

- **WHEN** any projected candidate violates the canonical schema
- **THEN** the generator MUST fail with a field-level error
- **AND** it MUST NOT replace the destination with a partial batch

#### Scenario: Candidate sidecar is deterministic and complete

- **WHEN** the same input and repository state are processed twice
- **THEN** complete sidecar bytes SHALL be identical
- **AND** every stub SHALL retain generator and source provenance

#### Scenario: Candidate text is rendered safely

- **WHEN** candidate ranking renders title, rationale, tags, or provenance
- **THEN** source text SHALL be escaped as inert Markdown or terminal text
- **AND** provenance URIs SHALL NOT be dereferenced, fetched, or executed

#### Scenario: Requested candidate discovery returns no eligible entries

- **WHEN** a generator with a file-backed or explicitly requested candidate destination succeeds with no eligible entries
- **THEN** it SHALL atomically persist an empty candidate array
- **AND** stale candidates SHALL NOT remain
- **AND** improve-harness stdout-only mode without an explicit candidate destination SHALL remain write-free

### Requirement: Prioritize-proposals ranks mixed candidate work

`/prioritize-proposals` SHALL accept one or more candidate-work objects or arrays through
a repeatable `--candidate-work PATH` option and rank candidate stubs from all supported generators with deterministic tie-breakers.

#### Scenario: Mixed producer batch is ranked

- **WHEN** three supplied sidecars contain valid stubs from bug-scrub, improve-harness, and explore-feature
- **THEN** the loader SHALL validate each file, concatenate them in argument order, and reject duplicate final IDs across the union
- **AND** the prioritization output SHALL include every stub exactly once
- **AND** each entry SHALL retain its generator and provenance
- **AND** repeated ranking of identical input SHALL produce the same order
- **AND** a missing optional provenance generator SHALL use the empty-string tie-break key

#### Scenario: Mixed batch contains a malformed stub

- **WHEN** any member of the candidate batch is malformed
- **THEN** prioritization MUST refuse the entire batch before scoring
- **AND** the error SHALL identify the offending batch index and field

#### Scenario: Mixed batch contains dependencies

- **WHEN** valid candidates contain an acyclic dependency edge and stable-key ties
- **THEN** the dependency SHALL precede its dependent
- **AND** deterministic tie-breakers SHALL produce a stable order
- **AND** candidate entries SHALL remain distinct from proposal entries
- **AND** the shared resolver SHALL collapse duplicate completed/archive lifecycle records and preserve one unique live match
- **AND** an active-incomplete or unknown external dependency SHALL mark its candidate and all transitive in-batch dependents blocked
- **AND** ready components SHALL precede blocked components without violating dependency order

#### Scenario: Mixed batch has a cycle or duplicate change ID

- **WHEN** candidates form a cycle, repeat a suggested change ID, or a dependency has multiple live matches
- **THEN** prioritization MUST refuse the lane before scoring
- **AND** the error SHALL name the conflicting candidates

### Requirement: Coordinated Autopilot Phase Projection

A coordinated Autopilot host SHALL project every durably persisted phase generation to the work queue using the existing idempotent projection contract. The projected identity SHALL be derived only from `(LoopState.change_id, LoopState.current_phase, LoopState.total_iterations)`. Every `task_type=issue` row SHALL be excluded from all work claims. The canonical priority-1 projection row SHALL receive the adapter-owned labels `change:<change_id>` and `projection:autopilot-phase` so the current kanban query path can select it; stale projection rows SHALL lose both labels without modifying ordinary issues. Queue responses SHALL NOT mutate authoritative loop state.

#### Scenario: Live phase transition is mirrored

- **GIVEN** Autopilot is running in the coordinated tier with a projection adapter
- **WHEN** it durably advances to a new phase generation
- **THEN** the matching keyed queue row SHALL be submitted after the loop-state write
- **AND** only a bridge `status=error`, HTTP-409 problem response whose `response.detail` is `reconciliation_required` SHALL advance through reconciliation rather than degrade
- **AND** every direct transition to ESCALATE SHALL increment `total_iterations` exactly once before persistence and projection
- **AND** the canonical `task_type=issue` row SHALL be idempotently labelled `change:<change_id>` and `projection:autopilot-phase`
- **AND** the existing kanban `/issues/list` query and an already connected SSE client SHALL expose that phase within 5 seconds without a reload
- **AND** the row SHALL be derivable from the persisted loop-state tuple

#### Scenario: Host-driven execution uses the same projection

- **GIVEN** the Autopilot skill drives phases through its CLI protocol
- **WHEN** a canonical CLI state mutation is persisted in coordinated mode
- **THEN** `runner.py init` and `runner.py transition` SHALL durably own initialization and ordinary phase advances
- **AND** the host SHALL invoke `runner.py project-state --mode submit` after every successfully persisted runner state mutation
- **AND** resume SHALL invoke `runner.py project-state --mode reconcile` before gate handling or phase work
- **AND** the shared projection adapter SHALL project the resulting durable tuple
- **AND** a supervise-dispatched run SHALL require no supervise-specific phase publisher

#### Scenario: Crash after persistence repairs on resume

- **GIVEN** loop-state advanced but the process ended before queue submission
- **AND** an older queue generation remains active
- **WHEN** coordinated Autopilot resumes
- **THEN** it SHALL reconcile from the loaded loop-state before phase work
- **AND** stale active rows SHALL be cancelled
- **AND** exactly one active canonical row carrying both adapter-owned labels SHALL represent the loaded generation
- **AND** interrupted cleanup across at most 100 concurrently double-labelled projection rows SHALL be retried without modifying ordinary change-labelled issues

#### Scenario: Projection publication is elevated and change-scoped

- **GIVEN** a trust-level-2 principal may submit ordinary work
- **WHEN** it submits a request carrying `projection_key` or calls projection reconciliation
- **THEN** authorization SHALL evaluate the distinct `publish_work_projection` operation against the exact requested change ID
- **AND** the request SHALL fail with HTTP 403 before any projection service or database mutation
- **AND** trust-resolution failure during submit or reconcile SHALL fail closed before the mutating RPC
- **AND** a trust-level-3 coordinator publisher SHALL retain the operation through native policy and synchronized capability profiles

#### Scenario: Pre-registry rows block every labelled generation repair

- **GIVEN** a pre-migration active row carries the reserved projection label and identifies a change by payload or exact change label but lacks registry ownership
- **WHEN** a labelled submit or reconcile requests either the same generation or a newer generation for that change
- **THEN** it SHALL return `projection_key_collision` before head advancement, insertion, cancellation, reactivation, or relabelling
- **AND** the legacy row, requested row, and projection head SHALL remain unchanged
- **AND** repair SHALL succeed only after an administrator verifies provenance and explicitly registers every complete keyed row UUID for the change, including cancelled historical generations; registering only the current row is insufficient

#### Scenario: Reserved projection identity and owned rows reject ordinary issue mutation

- **GIVEN** migration 039 is active
- **WHEN** an ordinary issue create, update, or label-PATCH supplies `projection:autopilot-phase`
- **OR** an ordinary issue update, label-PATCH, or close targets a registry-owned projection row
- **THEN** the issue API SHALL return HTTP 403 before changing the target row
- **AND** a database insert or label update SHALL reject the reserved marker unless the row UUID is already registry-owned
- **AND** a projection RPC SHALL insert without labels, register ownership, and apply the canonical label pair within one transaction
- **AND** ordinary mutation of an unowned pre-registry reserved-labelled row SHALL return a structured `reserved_projection_label` refusal without reaching the label trigger
- **AND** no forged board or SSE projection and no future reconciliation wedge SHALL be created
- **AND** a close request containing multiple issue IDs SHALL lock and validate the complete issue batch before mutation, so any protected projection member leaves every ordinary member unchanged

#### Scenario: Labelled and legacy unlabelled projection modes cannot collide

- **GIVEN** a change has any registry-owned labelled projection row
- **WHEN** a keyed submit or reconcile omits `projection_labels`
- **THEN** it SHALL return `projection_mode_mismatch` before head or row mutation
- **AND** the canonical owned row SHALL retain its status and exact label pair
- **AND** a labelled submit or reconcile SHALL return `projection_key_collision` before mutation when the change already contains any complete unowned projection tuple
- **AND** direct MCP and HTTP-proxy projection calls SHALL accept and forward the exact label pair
- **AND** an associated unowned reserved-labelled upgrade row SHALL return `projection_key_collision` in either mode
- **AND** legacy unlabelled tuple cancellation SHALL remain available for changes with neither owned nor reserved-labelled projection state

#### Scenario: Projection outage is degraded, not authoritative

- **GIVEN** loop-state persistence succeeds
- **AND** the coordinator projection call fails or returns a non-success envelope
- **WHEN** the host reports the transition
- **THEN** the durable loop-state SHALL remain unchanged
- **AND** a failed canonical-row label update or stale-label cleanup SHALL also report projection degradation with a bounded reason
- **AND** label-removal events SHALL derive change identity from OLD labels when NEW labels are empty
- **AND** label operations SHALL target the configured coordinator even when GitHub issues are enabled
- **AND** it SHALL NOT derive state from a queue response

#### Scenario: Coordinator-free tiers stay isolated

- **GIVEN** execution selected local-parallel or sequential tier
- **WHEN** Autopilot starts, transitions, or resumes
- **THEN** no projection adapter SHALL be registered or constructed
- **AND** the projection module SHALL NOT be imported
- **AND** no projection submit, reconcile, or coordinator-only projection-label helper SHALL be called
- **AND** pre-existing coordinator detection and archetype-resolution imports are outside this projection-isolation guarantee

### Requirement: GATEKEEPER Shadow Judgment

The autopilot loop's GATEKEEPER phase SHALL, on every run where `change_dir`
is known, compute a second candidate verdict from a calibrated `Score`-based
judgment and record it alongside the acting verdict without acting on it.

The shadow judgment SHALL derive its candidate verdict in code from two
`Score` distributions (`verifiability`, `risk`) against thresholds sourced
from configuration; a `Choice(verdict, ...)` answer SHALL be recorded only as
a cross-check and SHALL NOT itself determine the candidate verdict.

The acting verdict returned by GATEKEEPER, and every field of `LoopState`
that verdict affects (`gate_verdict`, `val_review_enabled`, any gate
evaluation), SHALL be unaffected by the shadow judgment, for every run,
whether or not the shadow judgment is available.

#### Scenario: A shadow record per gatekeeper run appends judged verdict, both score distributions and the acting verdict

- **GIVEN** a GATEKEEPER run with a known `change_dir` and an available
  shadow judgment
- **WHEN** `_phase_gatekeeper` completes
- **THEN** exactly one `"GATEKEEPER_SHADOW"` entry is appended to
  `state.phase_history` carrying the acting verdict, the code-computed
  candidate verdict, the `Choice` cross-check answer, and both `Score`
  distributions

#### Scenario: The acting verdict is byte-identical to today's for every run in the shadow period

- **GIVEN** a recorded `gate_signals` profile from a real prior autopilot run
- **WHEN** that run is replayed through `_phase_gatekeeper` with the shadow
  judgment enabled and configured to compute a candidate verdict that
  differs from the originally recorded acting verdict
- **THEN** the returned outcome and `state.gate_verdict` are byte-identical
  to the originally recorded acting verdict

#### Scenario: The code-computed verdict is derived from the two Score distributions with thresholds read from config

- **GIVEN** a `verifiability` and a `risk` `Score` answer from the shadow
  judgment
- **WHEN** the candidate verdict is computed
- **THEN** it is produced by a pure function of those two scores and
  threshold values loaded from `gatekeeper_shadow.load_shadow_thresholds()`,
  never from a bare literal in the computation itself, and the `Choice`
  answer plays no role in that computation

#### Scenario: The GATEKEEPER shadow judgment degrades silently on unavailability

- **GIVEN** `system_one_decisions` is not installed, `decide()` returns
  `None`, or the returned answer set is missing an expected key
- **WHEN** `_phase_gatekeeper` runs
- **THEN** no `"GATEKEEPER_SHADOW"` entry is appended to `state.phase_history`
  and the acting verdict is computed exactly as it would be with no shadow
  judgment at all

#### Scenario: A reporting script emits the GATEKEEPER disagreement rate over the shadow period's runs

- **GIVEN** one or more recorded `loop-state.json` files containing
  `"GATEKEEPER_SHADOW"` `phase_history` entries
- **WHEN** `gatekeeper_shadow_report.py` is run against those files
- **THEN** it prints the fraction of entries where the candidate verdict
  differs from the acting verdict, without making any model call itself

#### Scenario: --force and the scope-safety floor are untouched

- **GIVEN** `--force` is set, or the deterministic scope-safety floor in
  `_phase_init` fires
- **WHEN** the autopilot loop runs
- **THEN** GATEKEEPER (and therefore the shadow judgment) is skipped exactly
  as it is today, and every existing test covering `--force` and the
  scope-safety floor continues to pass unmodified

### Requirement: Phase Outcome Shadow Adjudication

`phase_agent.apply_phase_outcome` SHALL, on every non-replay call, attempt a
second, calibrated adjudication of the claimed phase outcome using whichever
of the following signals are available: `expected_outcomes` (from
`_expected_outcomes_for_phase`), a `git diff --stat` of the phase's worktree,
the tail of any recorded test output, and the local-fallback handoff record
for that phase when one exists.

The claimed outcome recorded to `state["phase_history"]` and every field
`transition()` reads SHALL be unaffected by this adjudication, for every
call, whether or not the adjudication is available.

#### Scenario: A shadow record per phase transition appends claimed and judged outcomes with the evidence Noul

- **GIVEN** a non-replay `apply_phase_outcome` call with at least one
  available signal
- **WHEN** the call completes
- **THEN** exactly one `"PHASE_OUTCOME_SHADOW"` entry is appended to
  `state["phase_history"]` carrying the claimed outcome, the judged
  `Choice` outcome, its distribution, and the evidence `Noul` answer

#### Scenario: transition() runs on the claimed outcome unchanged

- **GIVEN** a shadow adjudication whose judged outcome differs from the
  claimed outcome
- **WHEN** `transition(state, outcome)` is subsequently called with the
  claimed outcome
- **THEN** it returns the same next phase it would have returned had the
  shadow adjudication never run

#### Scenario: The adjudication degrades silently on unavailability

- **GIVEN** `system_one_decisions` is not installed, `decide()` returns
  `None`, or every one of `expected_outcomes`, the diff stat, the test
  output tail, and the handoff record is unavailable
- **WHEN** `apply_phase_outcome` runs
- **THEN** no `"PHASE_OUTCOME_SHADOW"` entry is appended, and the claimed
  outcome and existing `phase_history` entry are recorded exactly as they
  are today; this degradation SHALL NOT be recorded via `record_degraded`,
  which marks a different, unrelated acting-decision signal

#### Scenario: A replayed apply-outcome call does not duplicate the shadow entry

- **GIVEN** `apply_phase_outcome` is called twice with the same
  `handoff_id` for the same phase (a retried `apply-outcome` invocation)
- **WHEN** the second call is recognized as a replay
- **THEN** no additional `decide()` call is made and no second
  `"PHASE_OUTCOME_SHADOW"` entry is appended

#### Scenario: Disagreement attribution is exercised against a fixture shadow period

- **GIVEN** a constructed set of `"PHASE_OUTCOME_SHADOW"` entries and a
  caller-supplied mapping of which claimed outcomes a later review round
  found wrong
- **WHEN** `attribute_disagreements` is run over them
- **THEN** it reports, for each disagreement, which side — claimed or
  judged — the review round vindicated

### Requirement: Visual Code Explainer Skill

The repository SHALL provide a user-invocable skill `explain-code` that answers a narrow question about the code with the smallest visual form that makes the key point clear, drawn from a fixed catalogue: indented call tree, component tree with file paths, file tree with one-line responsibility comments, Mermaid sequence diagram, structural (tree) diff, and why chain. The skill SHALL keep prose brief, SHALL place each visual next to the short text it supports, and SHALL include only the calls, files, and boundaries the current question needs. The skill's `SKILL.md` SHALL be an index of at most 150 lines that links directly to one `references/<form>.md` file per visual form, with no nested reference files. Apart from the read-only `scripts/why_trace.py`, the skill SHALL ship no executable code. In this version the skill SHALL NOT write HTML files, SHALL NOT write any file, and SHALL NOT open a browser.

#### Scenario: Narrow question answered with the smallest visual

- **WHEN** a user asks how a specific function, module, or message path works or connects, and the named target is resolvable without an ambiguous-symbol clarification
- **THEN** the skill SHALL reply with exactly one visual form from the catalogue and at most three sentences of prose
- **AND** every node in the visual SHALL carry its file location

#### Scenario: Whole-repository question redirected

- **WHEN** a user asks for the whole architecture, the full dependency graph, or a repository-wide map
- **THEN** the skill SHALL NOT render a repository-wide tree
- **AND** it SHALL name `/codebase-atlas` as the tool for that question and stop

#### Scenario: Progressive disclosure layout

- **WHEN** the skill directory is inspected
- **THEN** `SKILL.md` SHALL be at most 150 lines
- **AND** each catalogue form SHALL have its own `references/<form>.md` reachable by a direct link from `SKILL.md`
- **AND** no reference file SHALL link to a further reference file

#### Scenario: No file or browser side effects

- **WHEN** the skill answers any question
- **THEN** it SHALL emit text and Mermaid inline in the reply only
- **AND** it SHALL NOT create or modify any file, and SHALL NOT open a browser or otherwise present a user-facing file side effect
- **AND** it MAY read the architecture graph and source files read-only, and MAY run the read-only `why_trace.py`, as part of grounding

### Requirement: Explainer Grounding and Coverage Disclosure

Before sketching a call tree, the skill SHALL determine graph freshness by running the read-only `run_architecture.py --check` from the co-installed `refresh-architecture` skill via `<skill-base-dir>/../refresh-architecture/scripts/run_architecture.py`, treating exit code `0` alone as fresh (any non-zero exit means ungrounded; the script returns `1` when provenance is not fresh). When fresh, the skill SHALL obtain callers and callees from `build_atlas.py --tree` (co-installed `codebase-atlas`) and SHALL build the call tree only from nodes that `build_atlas.py --tree` returns. When `--tree` exits `3` (ambiguous target), the skill SHALL list the candidate ids from stderr and ask which one was meant, and SHALL NOT fall back to source reading or sketch a tree. When stale, absent, or failing (including `--tree` exit `2`, `--tree` spawn failure, or any `--tree` exit other than `0`/`2`/`3`), the skill SHALL read source directly and label the sketch unverified. Every sketching reply (a catalogue visual was emitted) SHALL end with exactly one disclosure line: `Grounding: graph @ <sha7>; <language> <percent>% / <language> <percent>% covered` when grounded (coverage list taken from the `--tree` footer by copying the substring after `· ` and before the trailing ` covered`, then re-appending ` covered`, preserving language order and ` / ` separators), or `Grounding: source read, unverified (<reason>)` when not, where `<reason>` is chosen by first-match order: `graph absent` (script or graph missing before `--check`), `graph check failed` (`--check` could not be spawned; or after a fresh `--check`, `--tree` could not be spawned, exits `1`, or returns any exit other than `0`/`2`/`3`), `graph stale` (`--check` ran and exited non-zero), `symbol not in graph` (`--tree` exited `2`), or `form not graph-backed` (non-call-tree catalogue form). For non-call-tree catalogue forms the skill SHALL read the relevant source files before sketching and SHALL still use reason `form not graph-backed` (they are not graph-backed). Ambiguous-symbol clarification replies and whole-repository redirect replies SHALL NOT carry a `Grounding:` line. Only a call tree built from `--tree` after a fresh `--check` MAY use the grounded form; other catalogue forms SHALL use `form not graph-backed`. The skill SHALL NOT run a refresh, `--ensure`, or the analysis pipeline itself.

#### Scenario: Fresh graph grounds the call tree

- **WHEN** `run_architecture.py --check` exits `0` and the question names a symbol present in the graph
- **THEN** the call tree SHALL contain only nodes returned by `build_atlas.py --tree`
- **AND** the disclosure line SHALL read `Grounding: graph @ <sha7>; …` with per-language coverage percentages copied from the `--tree` footer per the substring rule above

#### Scenario: Stale or absent graph falls back to source

- **WHEN** `run_architecture.py --check` exits non-zero, or the script or graph file is missing
- **THEN** the skill SHALL still answer, drawing the sketch from the source files it reads
- **AND** the disclosure line SHALL read `Grounding: source read, unverified (<reason>)` with reason `graph stale`, `graph absent`, or `graph check failed` per the first-match order above
- **AND** the skill SHALL NOT invoke `--ensure` or the analysis pipeline

#### Scenario: Symbol outside graph coverage

- **WHEN** the graph is fresh but `build_atlas.py --tree` exits `2` (target not found) for the requested symbol
- **THEN** the skill SHALL fall back to source reading for that symbol
- **AND** the disclosure line SHALL read `Grounding: source read, unverified (symbol not in graph)`

#### Scenario: Non-call-tree form is not graph-backed

- **WHEN** the skill answers with a catalogue form other than a call tree
- **THEN** the skill SHALL read the relevant source files before sketching
- **AND** the disclosure line SHALL read `Grounding: source read, unverified (form not graph-backed)`
- **AND** the skill SHALL NOT claim the grounded `graph @` form for that reply

#### Scenario: Tree tool failure after fresh check

- **WHEN** `run_architecture.py --check` exits `0` but `build_atlas.py --tree` cannot be spawned or returns an exit other than `0`, `2`, or `3`
- **THEN** the skill SHALL fall back to source reading
- **AND** the disclosure line SHALL read `Grounding: source read, unverified (graph check failed)`

#### Scenario: Ambiguous symbol asks instead of guessing

- **WHEN** the graph is fresh and `build_atlas.py --tree` exits `3` (ambiguous name) for the requested symbol
- **THEN** the skill SHALL list the candidate ids from stderr and ask which one was meant
- **AND** the skill SHALL NOT fall back to source reading or sketch a tree for any candidate
- **AND** the reply SHALL NOT include a `Grounding:` line

#### Scenario: Whole-repository redirect has no disclosure line

- **WHEN** a user asks for the whole architecture, the full dependency graph, or a repository-wide map
- **THEN** the skill SHALL name `/codebase-atlas` and stop
- **AND** the reply SHALL NOT include a `Grounding:` line

#### Scenario: Disclosure line present on every sketching answer

- **WHEN** the skill produces a sketching reply (a catalogue visual was emitted), grounded or not
- **THEN** the final line of the reply SHALL begin with `Grounding:`
- **AND** the reply SHALL contain exactly one such line

### Requirement: Explainer Frontmatter Without Triggers

The `explain-code` `SKILL.md` frontmatter SHALL declare `name`, `description`, `category: Architecture`, `tags`, `user_invocable: true`, and `related: [codebase-atlas, refresh-architecture]`, and SHALL NOT declare a `triggers:` key. The `description` SHALL state, in third person, both what the skill does and when to use it, including that whole-repository views belong to `codebase-atlas`. The skill's `test_skill_md.py` SHALL assert the declared keys explicitly rather than through the shared `assert_required_keys_present` helper while that helper still requires `triggers`, so the test passes whether or not `rewrite-skill-frontmatter` has landed. The `SKILL.md` SHALL end with the `## Common Rationalizations`, `## Red Flags`, and `## Verification` sections required of user-invocable skills.

#### Scenario: Frontmatter valid in both orderings

- **WHEN** `skills/tests/explain-code/test_skill_md.py` runs before or after `rewrite-skill-frontmatter` merges
- **THEN** it SHALL pass in both states
- **AND** it SHALL fail if any of `name`, `description`, `category`, `tags`, `user_invocable`, or `related` is missing or empty

#### Scenario: Frontmatter omits triggers and sets Architecture category

- **WHEN** the `explain-code` `SKILL.md` frontmatter is read
- **THEN** it SHALL NOT declare a `triggers:` key
- **AND** `category` SHALL be `Architecture`
- **AND** `user_invocable` SHALL be `true`
- **AND** `related` SHALL include `codebase-atlas` and `refresh-architecture`

#### Scenario: Skill markdown ends with required tail sections

- **WHEN** the `explain-code` `SKILL.md` body is read
- **THEN** it SHALL end with the `## Common Rationalizations`, `## Red Flags`, and `## Verification` sections

#### Scenario: Description carries the trigger condition

- **WHEN** the frontmatter `description` is read
- **THEN** it SHALL name the capability (visual explanation of a specific piece of code) and the use condition (a narrow question about how code works or connects)
- **AND** it SHALL direct whole-repository requests to `codebase-atlas`

### Requirement: Explainer Distribution Wiring

`skills/install-manifest.json` SHALL declare `"explain-code": {"distribution": "portable"}` and a `cross_skill_dependencies` entry `"explain-code": ["codebase-atlas", "explore-feature", "refresh-architecture"]`. `skills/pyproject.toml` `testpaths` SHALL list `tests/explain-code`. All runtime references from `explain-code` to sibling skills SHALL use the `<skill-base-dir>/../<skill>/` form.

#### Scenario: Manifest validation passes

- **WHEN** `skills/install.sh --check` runs after the skill is added
- **THEN** the manifest validator SHALL report zero errors
- **AND** every sibling reference in `skills/explain-code/**` SHALL be covered by the declared cross-skill dependencies

#### Scenario: Manifest declares portable distribution and sibling dependencies

- **WHEN** `skills/install-manifest.json` is read after the skill is added
- **THEN** `explain-code` SHALL declare `"distribution": "portable"`
- **AND** `cross_skill_dependencies` SHALL list `codebase-atlas`, `explore-feature`, and `refresh-architecture` for `explain-code`

#### Scenario: Sibling skill paths use skill-base-dir form

- **WHEN** `skills/explain-code/**` references a co-installed sibling skill
- **THEN** the reference SHALL use the `<skill-base-dir>/../<skill>/` form

#### Scenario: Tests collected by the default sweep

- **WHEN** `skills/.venv/bin/python -m pytest` runs from `skills/` with no path arguments
- **THEN** tests under `skills/tests/explain-code/` SHALL be collected without import errors

### Requirement: Code-Emitted Dispatch Result

`skills/autopilot/scripts/runner.py` SHALL provide `emit-result <change-id> --dispatch-id ID --generation N --attempt A` that derives a `dispatch-result.schema.json` version-2 result from the committed `loop-state.json` through `dispatch_contract.result_from_loop_state`, writes it to `openspec/changes/<change-id>/dispatch-results/<dispatch-slug>-g<N>.json` (where `dispatch-slug` replaces each character outside `[A-Za-z0-9._-]` with `-`), and prints it to stdout. The mapping SHALL be, first match wins: `park` set -> `parked/<park.kind>`; `pending_gate` set -> `parked/pending_gate` with the pending gate; `ESCALATE` -> `parked/policy_pause` with `previous_phase` in `resume_hint`; `DONE` with `goal_gate.verdict` `abandoned` -> `failed:abandoned`; `DONE` with verdict `passed` and a `last_handoff_id` -> `success`; any other `DONE` -> `failed:goal_gate_unverified`. Evidence SHALL be the loop-state path, the `HEAD` commit, and the SHA-256 of `loop-state.json` at `HEAD`. Worker prompts and SKILL.md files SHALL instruct workers to return only the path and commit of this file, never a hand-composed result.

#### Scenario: Every terminal and parked shape maps to a schema-valid result
- **WHEN** the end-to-end test builds a committed loop state for each of: `DONE`/passed, `DONE`/abandoned, `DONE`/refused, `ESCALATE`, `pending_gate` for each gate the result schema permits, `park` of kind `permission_blocked`, and `park` of kind `capability_unavailable`, and runs `emit-result` for each
- **THEN** each written file SHALL validate against `dispatch-result.schema.json`, its outcome and kind SHALL equal the mapping above, and `ExecutionAdapter.apply` SHALL accept it for a matching prepared attempt

#### Scenario: A non-terminal phase produces no result
- **WHEN** `emit-result` runs while `current_phase` is `IMPLEMENT` with no `pending_gate` or `park`
- **THEN** it SHALL exit 5, write no file, and print `runner: loop state is not terminal or parked`

#### Scenario: Uncommitted loop state is refused
- **WHEN** `loop-state.json` differs from its `HEAD` version
- **THEN** `emit-result` SHALL exit 2 and write no file

#### Scenario: Abandoned work is not reported as success
- **WHEN** the loop reached `DONE` through `ESCALATE --abandoned-->`
- **THEN** the result outcome SHALL be `failed:abandoned`

### Requirement: Loop State Parks and Degradations

`LoopState` SHALL advance to `schema_version` 6, adding `park: dict | None` and `degradations: list[dict]`, and `load_state()` SHALL migrate a version-5 file by defaulting both. `runner.py park <change-id> --kind permission_blocked --tool T --rule R --command C --reason X` and `runner.py park <change-id> --kind capability_unavailable --phase P --missing-lane L ...` SHALL be the only writers of `park`; `runner.py record-degradation <change-id> --code CODE --phase P --detail D` SHALL be the only writer of `degradations`, accepting only the enumerated codes of `dispatch-result.schema.json`. `_apply_transition` SHALL refuse to move a phase while `park` is set, and `runner.py gate-answer --gate escalate_resume --approval-ref R` SHALL clear it.

#### Scenario: Version-5 state migrates
- **WHEN** `load_state()` reads a `schema_version` 5 file
- **THEN** the result SHALL have `schema_version` 6, `park` None, `degradations` [], and every v5 field unchanged

#### Scenario: A park blocks transitions
- **WHEN** `park` is set and `runner.py apply-outcome` is called
- **THEN** it SHALL exit non-zero naming the park kind, and `current_phase` SHALL be unchanged

#### Scenario: An unknown degradation code is rejected
- **WHEN** `record-degradation` is called with `--code made_up`
- **THEN** it SHALL exit 2 and `degradations` SHALL be unchanged

#### Scenario: The park command is redacted before it is stored
- **WHEN** `park --kind permission_blocked --command 'curl -H "Authorization: Bearer abc123def456ghi789"'` runs
- **THEN** the stored `park.command` SHALL not contain `abc123def456ghi789`

### Requirement: Gate Authority and Re-Evaluation on Resume

Gate authority SHALL depend on whether the child is dispatched (a launch marker is returned by `dispatch_contract.read_launch_marker`). In a dispatched child the supervisor SHALL be authoritative: the child SHALL apply a gate decision only from the marker's `gate_answer` through `runner.py gate-answer --approval-ref`, SHALL NOT re-evaluate an existing `pending_gate` itself, and, when its worktree posture digest differs from the marker's `posture_digest`, SHALL NOT take an `auto` disposition for any gate but SHALL park `pending_gate` with `posture`-provenance instead. In a standalone run, `runner.py gate-check` SHALL, when a `pending_gate` has a `posture.posture_digest` different from the worktree's current posture digest, re-evaluate that gate before printing it: a `proceed` SHALL clear `pending_gate`, record a `posture`-provenance decision, apply the pending edge, and exit 3; a block SHALL replace `pending_gate` with one carrying the new digest; a gate whose last decision has `human` provenance SHALL NOT be re-evaluated. A human rejection of a gate SHALL stay in force until a later `human`-provenance `proceed` on `escalate_resume` (the operator resuming the run); while it is in force, `gate-check --gate` for that gate SHALL record nothing, SHALL enter `ESCALATE` if the loop is not already there, and SHALL exit 4, and a `posture`-provenance resume SHALL NOT end it. `gate-answer` SHALL record `--approval-ref gate-decision:<id>` in the decision's `provenance` and SHALL refuse (exit 2, nothing recorded) a dispatched child's reference that differs from the marker's `gate_answer.approval_ref`.

#### Scenario: A dispatched child applies the supervisor's answer
- **GIVEN** a dispatched child parked at `pending_gate/proposal_approval` and a resumed marker whose `gate_answer` is `{gate: proposal_approval, decision: approved, approval_ref: gate-decision:Y}`
- **WHEN** the child runs `gate-answer --gate proposal_approval --decision approved --approval-ref gate-decision:Y`
- **THEN** `pending_gate` SHALL be None, the last decision SHALL carry `provenance: {source: human, approval_ref: gate-decision:Y}` or, when the supervisor's decision was posture-derived, `{source: posture, posture_digest}` copied from the answer, and the pending edge SHALL have been applied

#### Scenario: A dispatched child does not self-re-evaluate
- **WHEN** a dispatched child with a `pending_gate` and no `gate_answer` in its marker runs `gate-check` after its worktree posture changed
- **THEN** `pending_gate` SHALL be printed unchanged and exit 0, and no decision SHALL be recorded

#### Scenario: Posture drift between child and supervisor blocks auto
- **WHEN** a dispatched child's worktree posture has `proposal_approval: auto` but its digest differs from the marker's `posture_digest`
- **THEN** the gate SHALL park as `pending_gate` with reason containing `posture digest differs from dispatch`, and the child SHALL NOT proceed

#### Scenario: A standalone stale posture block clears without an answer
- **GIVEN** a standalone run with `pending_gate` for `pr_creation` recorded under posture digest D1 (gate `block`)
- **WHEN** the worktree posture changes `pr_creation` to `auto` and `gate-check` runs
- **THEN** `pending_gate` SHALL be None, the last decision SHALL have `outcome: proceed` and `provenance.source: posture`, and the exit code SHALL be 3

#### Scenario: A human rejection is not re-evaluated
- **WHEN** the last decision for the gate has `provenance.source: human` and outcome `blocked`, and the posture changes to `auto`
- **THEN** `gate-check` SHALL NOT record a new decision and the loop SHALL remain in `ESCALATE`

#### Scenario: An operator resume ends a human rejection
- **GIVEN** a human rejection of `merge` followed by a `human`-provenance `escalate_resume` `proceed`
- **WHEN** the resumed phase runs `gate-check --gate merge`
- **THEN** the gate SHALL be evaluated again under the current posture

#### Scenario: A mismatched approval reference is refused
- **WHEN** a dispatched child runs `gate-answer --approval-ref gate-decision:X` and the marker's `gate_answer.approval_ref` is `gate-decision:Y`
- **THEN** it SHALL exit 2 and loop state SHALL be byte-identical

### Requirement: Honest Review Quorum

When the launch marker of a dispatched child carries `review_requirements`, a review phase whose verified lanes from `execution_profile` are fewer than `review_requirements.min_quorum[phase]` SHALL record `park(kind=capability_unavailable, phase, missing_lanes)` and stop, and SHALL NOT run the review with a lower quorum. A standalone run (no launch marker) SHALL keep disabling CLI review below quorum and SHALL record a `review_skipped` degradation, or a `single_vendor_review` degradation when exactly one lane reviewed.

#### Scenario: Dispatched child below quorum parks
- **WHEN** `review_requirements.min_quorum.PLAN_REVIEW` is 2 and only `claude_code` is verified
- **THEN** the loop SHALL have `park.kind == capability_unavailable` with `missing_lanes` naming the counting lanes not verified, no review dispatch SHALL have run, and `emit-result` SHALL return `parked/capability_unavailable`

#### Scenario: A single-lane review under a quorum-1 policy is recorded
- **WHEN** a dispatched child's `review_requirements.min_quorum.PLAN_REVIEW` is 1 by policy data and exactly one review lane dispatches, the others having failed to dispatch
- **THEN** the review SHALL run and `degradations` SHALL contain a `single_vendor_review` entry for `PLAN_REVIEW` whose detail names the vendor
- **AND** the child SHALL NOT have read environment variables or credentials to decide that only one lane exists

#### Scenario: GATEKEEPER review scheduling on the host-driven path
- **WHEN** `runner.py transition --outcome proceed_with_review` is applied in `GATEKEEPER`
- **THEN** `val_review_enabled` SHALL be True and `gate_verdict` SHALL be `proceed_with_review`

#### Scenario: Standalone run below quorum records a degradation
- **WHEN** no launch marker exists and `--check-vendors` reports one vendor
- **THEN** `cli_review_enabled` SHALL be False and `degradations` SHALL contain one `review_skipped` entry for `PLAN_REVIEW`

### Requirement: Why Trace Script

The `explain-code` skill SHALL ship a read-only script `skills/explain-code/scripts/why_trace.py` that, given a target `<path>:<line>` (and an optional `--symbol <name>`), emits exactly one JSON object on stdout describing the chain blame → commit → PR → change-id → decisions for that line. The object SHALL carry `schema_version: 1` and the keys `target`, `status`, `blame`, `commit`, `pr`, `pr_reason`, `change_ids`, `decisions`, and `null_result`. `status` SHALL be one of `traced`, `uncommitted`, `history_truncated`, `no_change_id`, or `no_decision_record`. A change id found only in commit or PR-merge text SHALL count only when it resolves to a change directory under `openspec/changes/` (active or archived), so a mention of a file such as `openspec/config.yaml` SHALL NOT yield a change id. The script SHALL parse Decision bullets only through `extract_decisions` and resolve supersession only through the supersession resolver in `skills/explore-feature/scripts/decision_index.py`; it SHALL NOT contain a second session-log parser. The script SHALL run only read-only git subcommands (`blame`, `show`, `log`, `rev-parse`, `ls-files`), SHALL NOT write any file, and SHALL NOT make network calls. Every blame, commit, and PR record SHALL carry a `pointer` of the form `git:<sha>`, and every decision record SHALL carry a `pointer` of the form `<session-log repo-relative path>#<phase-slug>/D<n>` and a boolean `mentions_target`. Output SHALL be deterministic for a given repository state.

#### Scenario: Full chain traced in a fixture repository

- **WHEN** `why_trace.py <path>:<line>` runs in a git repository where the line was last changed by a commit whose subject ends with `(#N)` and which touches `openspec/changes/archive/<date>-<id>/`, and that change's `session-log.md` has an `architectural:`-tagged Decision bullet
- **THEN** it SHALL exit `0` with `status` equal to `traced` and `null_result` equal to `null`
- **AND** `blame.sha` and `commit.sha` SHALL equal that commit's full sha, and `pr.number` SHALL equal `N`
- **AND** `change_ids` SHALL contain `<id>` with its `change_dir` resolved to the archive directory
- **AND** `decisions` SHALL contain that decision with its `title`, `rationale`, `capability`, `phase`, and `pointer`

#### Scenario: No change id resolvable

- **WHEN** the commit that last changed the line touches no `openspec/changes/` path and neither it nor its PR-merge commit names an `openspec/<id>` branch
- **THEN** it SHALL exit `0` with `status` equal to `no_change_id`
- **AND** `decisions` SHALL be `[]`
- **AND** `null_result.reason` SHALL be `no_change_id` with a non-empty `null_result.message`

#### Scenario: OpenSpec file mention is not a change id

- **WHEN** the commit that last changed the line touches no `openspec/changes/` path and its message names `openspec/config.yaml`
- **THEN** `change_ids` SHALL NOT contain `config`
- **AND** `status` SHALL be `no_change_id`

#### Scenario: Change found but no decision record covers it

- **WHEN** a change id is resolved but its `session-log.md` is absent or holds no `architectural:`-tagged Decision bullet
- **THEN** it SHALL exit `0` with `status` equal to `no_decision_record`, `decisions` equal to `[]`, and `null_result.reason` equal to `no_decision_record`
- **AND** `null_result.message` SHALL say, per change id, whether the change directory, its `session-log.md`, or an `architectural:`-tagged Decision bullet was the missing record

#### Scenario: Uncommitted line

- **WHEN** the target line exists in the working tree but has not been committed, in a SHA-1 or a SHA-256 repository
- **THEN** it SHALL exit `0` with `status` equal to `uncommitted`, `commit` equal to `null`, `decisions` equal to `[]`, and `null_result.reason` equal to `uncommitted`

#### Scenario: Shallow-clone boundary reported as history_truncated

- **WHEN** the target line blames to a commit that git marks as a `boundary` and that commit is listed in the repository's shallow file, as in a `git clone --depth 1`
- **THEN** it SHALL exit `0` with `status` equal to `history_truncated` and `null_result.reason` equal to `history_truncated`
- **AND** `blame.sha` SHALL be the boundary commit's sha, and `commit`, `pr`, `change_ids` and `decisions` SHALL be `null`, `null`, `[]` and `[]`
- **AND** `null_result.message` SHALL name the boundary sha and say that the history is shallow
- **AND** a root commit in a full (non-shallow) history SHALL still be traced

#### Scenario: Invalid input rejected

- **WHEN** the target is not of the form `<path>:<positive integer>`, the path is not tracked by git, or the line is beyond the end of the file
- **THEN** it SHALL exit `2` and write a one-line error to stderr
- **AND** it SHALL write nothing to stdout

#### Scenario: Superseded decision reported

- **WHEN** a decision in the traced change is named by a later decision's `supersedes:` reference anywhere under `openspec/changes/**/session-log.md`
- **THEN** that decision's `superseded_by` SHALL be the superseding decision's reference, as resolved by `decision_index`

#### Scenario: Target mention flag

- **WHEN** a decision's title or rationale names the target's repo-relative path, its basename, or the `--symbol` value as a whole token
- **THEN** that decision's `mentions_target` SHALL be `true`
- **AND** otherwise it SHALL be `false`

#### Scenario: Path suffix or dot-slash form sets the mention flag

- **WHEN** the target is `pkg/core/io.py` and a decision names `core/io.py` or `./pkg/core/io.py`
- **THEN** that decision's `mentions_target` SHALL be `true`
- **AND** a decision that names only `vendor/core/io.py` SHALL have `mentions_target` equal to `false`

#### Scenario: Near-miss name does not set the mention flag

- **WHEN** the target is `app.py` with `--symbol load` and a decision names only `myapp.py`, `lib/app.py`, `app.pyc`, or `loader`
- **THEN** that decision's `mentions_target` SHALL be `false`

#### Scenario: No side effects

- **WHEN** the script runs on any target
- **THEN** the repository's working tree, index, and refs SHALL be unchanged afterwards

### Requirement: Why Chain Reply Contract

The `explain-code` catalogue SHALL include a *why chain* form, documented in `skills/explain-code/references/why.md`, for questions of the form "why is this code like this?". No standalone `why` skill SHALL be added. `SKILL.md` SHALL document a five-tier evidence vocabulary — Direct, Supported, Inferred, Speculative, Unknown — and SHALL require that every claim sentence in a why-chain reply ends with a bracketed tier tag. Direct and Supported tags SHALL cite at least one `pointer` from the `why_trace` output. A link from a decision to the target line SHALL be tagged Direct only when that decision's `mentions_target` is `true`. `SKILL.md` SHALL document the **null-result rule**: when `why_trace` reports a non-null `null_result`, the reply SHALL lead with the statement that no decision record covers the line, tagged Unknown, and SHALL NOT present an inferred or speculative rationale as the answer. `SKILL.md` SHALL document the **embedded-hypothesis rule**: a reason asserted in the user's question SHALL be restated as a claim and given exactly one verdict — confirmed, contradicted, or untested — and SHALL NOT be used as a premise of the answer. A why-chain reply SHALL end with the existing non-call-tree grounding disclosure line.

#### Scenario: Why question answered with a tagged chain

- **WHEN** a user asks why a specific line or symbol is the way it is
- **THEN** the skill SHALL run `why_trace.py` for the resolved `<path>:<line>`
- **AND** the reply SHALL contain one fenced why chain and at most three tagged claim sentences
- **AND** the reply SHALL end with `Grounding: source read, unverified (form not graph-backed)`

#### Scenario: Null result reported as the finding

- **WHEN** the trace's `null_result` is non-null
- **THEN** the reply SHALL open with `No decision record covers <path>:<line>` and the reason, tagged `[Unknown]`
- **AND** at most one further sentence MAY offer a reading, tagged Inferred or Speculative

#### Scenario: Hypothesis in the question tested, not adopted

- **WHEN** the question asserts a reason, for example "this retry was added for the flaky coordinator, right?"
- **THEN** the reply SHALL restate that reason as a claim with exactly one verdict of confirmed, contradicted, or untested
- **AND** a confirmed or contradicted verdict SHALL cite a pointer, and an untested verdict SHALL be tagged Unknown

#### Scenario: Tier vocabulary documented in one place

- **WHEN** `skills/explain-code/SKILL.md` and `skills/explain-code/references/why.md` are inspected
- **THEN** `SKILL.md` SHALL name all five tiers and both rules and link directly to `references/why.md`
- **AND** the tier names listed in `references/why.md` SHALL, lowercased, equal the `evidence_level` enum in `review-findings.schema.json`

### Requirement: Review Finding Evidence Level

`openspec/schemas/review-findings.schema.json` and its install-assets mirror SHALL define, in `findings.items.properties`, an optional string property `evidence_level` with the enum `["direct", "supported", "inferred", "speculative", "unknown"]`. The property SHALL NOT be listed in `required`, SHALL NOT declare a `default`, and SHALL NOT be `readOnly`. The diff of each schema copy against its base SHALL consist of that one property only, and the two copies SHALL remain byte-identical. `review_findings_schema.prompt_contract()` SHALL expose the `evidence_level` enum, and both `prompt_contract_block()` and `vendor_review.build_review_prompt()` SHALL name the field as optional. No consensus or blocking logic SHALL read `evidence_level`. At ingest, findings coercion SHALL normalise a case or whitespace variant of an enum value to that value, and SHALL remove any other `evidence_level` value from the finding, recording a coercion note either way; an invalid `evidence_level` SHALL NOT cause the finding or the vendor payload to be rejected.

#### Scenario: Prompt contract includes the field

- **WHEN** `review_findings_schema.prompt_contract()` is called
- **THEN** its enums SHALL include `evidence_level` with the five values in schema order
- **AND** `prompt_contract_block()` SHALL contain a line naming `evidence_level` as OPTIONAL

#### Scenario: Vendor prompt names every enum value

- **WHEN** `vendor_review.build_review_prompt()` renders its vocabulary block
- **THEN** every `evidence_level` enum value SHALL appear in the prompt

#### Scenario: Existing findings documents still validate

- **WHEN** every committed per-vendor findings document under `openspec/changes/**/findings-*.json` is validated against the schema with `evidence_level`
- **THEN** its validation errors SHALL be a subset of its validation errors against the same schema without `evidence_level`

#### Scenario: Finding with an evidence level validates

- **WHEN** an otherwise valid finding carries `"evidence_level": "inferred"`
- **THEN** it SHALL validate
- **AND** a finding carrying `"evidence_level": "certain"` SHALL fail validation

#### Scenario: Invalid evidence level dropped, finding kept

- **WHEN** a vendor payload of several findings is ingested and one finding carries `"evidence_level": "very-high"`
- **THEN** the dispatch SHALL succeed with every finding kept
- **AND** that finding SHALL have no `evidence_level`, and the result's coercion notes SHALL record the drop
- **AND** a finding carrying `"evidence_level": "Direct"` SHALL be kept with `evidence_level` equal to `direct`

