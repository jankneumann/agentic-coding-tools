# Agent setup review · 29 December 2026

**Keep the workflow, hide internal helpers and choose connections explicitly.**
The repository distributes a toolkit to other projects. Some tools matter to
consumers even when this repository rarely invokes them. Retain 41 direct workflow
and engineering skills, treat 22 specialized commands as optional and keep
15 helpers available to callers. No skill folders need deletion.

## What changed in this draft

- The [catalogue](../skills-catalogue.md) reported 66 skills and omitted 11
  current names. The [generated list](../architecture-analysis/skills-inventory.md)
  found 78 but marked only 14 public. The generator now honors the existing
  default for valid entries. Four internal libraries gain an explicit flag and
  all 15 helpers get the [Claude menu flag](https://code.claude.com/docs/en/skills).
  Playwright retains direct use through its documented change-id argument.
- The combined discovery descriptions shrink from 16,519 to 8,807 characters
  (trimmed YAML values). This measures text size. It does not predict token
  savings, routing accuracy or cost. Keep the actual procedures, safety checks
  and trigger aliases available when a skill loads.
- Keep [shared guidance](../../AGENTS.md) short, with both standing grants and
  the generated rule and principle indexes intact. Correct the stale symlink
  advice, first-push instructions and unsafe blanket stash cleanup.
- Keep project and personal configuration separate. See the
  [registration and migration guide](../cross-repo-setup.md#mcp-server-access).
  The Langfuse Stop wrapper now checks explicit consent before loading credentials.
  Having MCP access used to enable tracing whenever both keys were available.

## Scope and evidence

Reviewed the rolling year ending 2026-12-29 on `main` at `3891e973`. History
starts on January 16. The counts include work integrated from agents, with
direct authorship separated below. There were **354 non-merge commits** touching
a top-level canonical skill definition, **269 authored by Jan Neumann**.
Jan authored edits to 62 of the 78 current definition paths. The other 16
also ship in this repository. Generated copies, test fixtures and
plugin-managed skills are excluded.
This is a history of definitions, not a complete log of runtime calls. No
personal configuration, session text or raw coordinator records are included.

The baseline `skill-audit` pass used the current conventions and a 365-day
window. Its bounded coordinator query returned no per-tier signals. Of 1,860
sections, 799 remained unclassified with the optional model disabled. The
786 suggestions include 620 possible missing contract checks, 67 constraints
without a reason, 67 convention differences, 20 missing deviation protocols
and 12 procedures without a probe. Treat these as prompts for review. A
missing tail section or an upstream vendor format does not show disuse.
One supposed missing reference was a Neon documentation URL. The check now
distinguishes external URLs from installed files.

To reproduce the historical counts and inspect individual suggestions, run
these from a checkout of that revision with the skills environment installed.

```bash
git log --no-merges --no-renames --name-only --format='%as %an %h' 3891e973 -- ':(glob)skills/*/SKILL.md'
git log --no-merges --format='%as %an %h %s' 3891e973 -- AGENTS.md CLAUDE.md openspec/AGENTS.md
git log --no-merges --format='%as %an %h %s' 3891e973 -- .mcp.json 'skills/*/.mcp/*' scripts/mcp-profile.sh agent-coordinator/Makefile agent-coordinator/src/coordination_mcp.py
unset SKILL_AUDIT_MODEL_CMD
skills/.venv/bin/python skills/skill-audit/scripts/skill_audit.py --all --convention current --evidence-window 365 --output-dir "$(mktemp -d)"
```

The evidence window rolls forward. The table preserves the original findings
counts without embedding path-bearing reports.

## Skills

Dates are the earliest and latest author dates in 2026 for this exact
`skills/<name>/SKILL.md` path before the draft. **Edits** counts non-merge
commits by Jan / all authors. **Logs** counts the tracked change session and merge
logs containing a slash followed by the full skill name, including paths.
These 159 files provide evidence of references, not call counts. A zero can
also mean a skill is loaded indirectly or used only by consumers.
**Flags** counts audit suggestions, including
those with a keep recommendation. **Optional** means enable for that task
or environment. All still ship in both mirrors. **Internal** means a helper
should remain available to its callers and stay off the manual command menu.

| Definition | First | Last | Edits | Logs | Flags | Recommendation |
|---|---|---|---:|---:|---:|---|
| [`agent-ergonomics`](../../skills/agent-ergonomics/SKILL.md) | 08-31 | 08-31 | 1/1 | 0 | 3 | Optional • Plan usability studies |
| [`agent-metrics`](../../skills/agent-metrics/SKILL.md) | 06-05 | 06-05 | 0/1 | 0 | 4 | Optional • Coordinator reporting |
| [`api-and-interface-design`](../../skills/api-and-interface-design/SKILL.md) | 05-01 | 05-01 | 0/1 | 0 | 11 | Keep |
| [`archive-roadmap`](../../skills/archive-roadmap/SKILL.md) | 04-24 | 07-20 | 2/3 | 0 | 7 | Keep |
| [`audit-choices`](../../skills/audit-choices/SKILL.md) | 08-21 | 12-10 | 5/8 | 2 | 3 | Keep |
| [`autopilot`](../../skills/autopilot/SKILL.md) | 04-10 | 12-14 | 28/38 | 19 | 6 | Keep |
| [`autopilot-roadmap`](../../skills/autopilot-roadmap/SKILL.md) | 04-13 | 09-08 | 8/13 | 7 | 5 | Keep |
| [`bao-vault`](../../skills/bao-vault/SKILL.md) | 03-25 | 09-24 | 3/4 | 1 | 2 | Internal |
| [`browser-testing-with-devtools`](../../skills/browser-testing-with-devtools/SKILL.md) | 05-01 | 05-01 | 0/1 | 0 | 9 | Internal |
| [`bug-scrub`](../../skills/bug-scrub/SKILL.md) | 02-21 | 09-30 | 5/6 | 0 | 4 | Keep |
| [`changelog-version`](../../skills/changelog-version/SKILL.md) | 04-01 | 07-20 | 3/3 | 0 | 6 | Keep |
| [`cite-requirements`](../../skills/cite-requirements/SKILL.md) | 08-07 | 10-14 | 3/4 | 2 | 8 | Keep |
| [`claimable-postgres`](../../skills/claimable-postgres/SKILL.md) | 02-28 | 04-18 | 2/2 | 0 | 12 | Optional • Disposable databases |
| [`cleanup-feature`](../../skills/cleanup-feature/SKILL.md) | 01-22 | 12-10 | 31/34 | 33 | 13 | Keep |
| [`codebase-atlas`](../../skills/codebase-atlas/SKILL.md) | 07-25 | 09-16 | 1/3 | 1 | 2 | Optional • Interactive architecture maps |
| [`collect-transcripts`](../../skills/collect-transcripts/SKILL.md) | 06-05 | 07-23 | 1/2 | 0 | 6 | Optional • Approved session analysis |
| [`context-engineering`](../../skills/context-engineering/SKILL.md) | 05-01 | 07-27 | 3/4 | 1 | 12 | Internal |
| [`coordination-bridge`](../../skills/coordination-bridge/SKILL.md) | 03-25 | 10-09 | 4/7 | 2 | 2 | Internal |
| [`coordinator-task-status-renderer`](../../skills/coordinator-task-status-renderer/SKILL.md) | 05-15 | 07-20 | 2/2 | 2 | 1 | Internal |
| [`debugging-and-error-recovery`](../../skills/debugging-and-error-recovery/SKILL.md) | 05-01 | 07-27 | 1/2 | 0 | 12 | Keep |
| [`defuddle`](../../skills/defuddle/SKILL.md) | 05-21 | 05-21 | 0/1 | 0 | 5 | Optional • Extracting web articles |
| [`deprecation-and-migration`](../../skills/deprecation-and-migration/SKILL.md) | 05-01 | 05-01 | 0/1 | 0 | 6 | Keep |
| [`documentation-and-adrs`](../../skills/documentation-and-adrs/SKILL.md) | 05-01 | 07-20 | 1/2 | 0 | 9 | Keep |
| [`evidence-ledger`](../../skills/evidence-ledger/SKILL.md) | 10-12 | 10-12 | 0/2 | 2 | 1 | Internal |
| [`expedite`](../../skills/expedite/SKILL.md) | 05-08 | 11-15 | 3/6 | 1 | 3 | Keep |
| [`explain-code`](../../skills/explain-code/SKILL.md) | 09-16 | 10-23 | 2/3 | 2 | 5 | Optional • Small inline code diagrams |
| [`explore-feature`](../../skills/explore-feature/SKILL.md) | 02-17 | 09-13 | 13/15 | 3 | 8 | Keep |
| [`fix-scrub`](../../skills/fix-scrub/SKILL.md) | 02-21 | 09-13 | 9/9 | 1 | 10 | Keep |
| [`frontend-ui-engineering`](../../skills/frontend-ui-engineering/SKILL.md) | 05-01 | 05-01 | 0/1 | 0 | 10 | Optional • React and TypeScript UI work |
| [`gen-eval`](../../skills/gen-eval/SKILL.md) | 04-02 | 05-30 | 3/4 | 6 | 8 | Keep |
| [`gen-eval-scenario`](../../skills/gen-eval-scenario/SKILL.md) | 04-03 | 05-30 | 2/2 | 0 | 8 | Optional • Writing live scenarios |
| [`implement-feature`](../../skills/implement-feature/SKILL.md) | 01-22 | 10-12 | 37/41 | 29 | 21 | Keep |
| [`improve-harness`](../../skills/improve-harness/SKILL.md) | 06-05 | 10-10 | 1/5 | 1 | 3 | Keep |
| [`iterate-on-implementation`](../../skills/iterate-on-implementation/SKILL.md) | 02-02 | 09-13 | 35/35 | 5 | 25 | Keep |
| [`iterate-on-plan`](../../skills/iterate-on-plan/SKILL.md) | 02-02 | 12-14 | 21/24 | 9 | 19 | Keep |
| [`json-canvas`](../../skills/json-canvas/SKILL.md) | 05-21 | 05-21 | 0/1 | 0 | 16 | Optional • Canvas files |
| [`langfuse`](../../skills/langfuse/SKILL.md) | 04-18 | 07-20 | 2/4 | 1 | 48 | Optional • Observability and prompts |
| [`merge-pull-requests`](../../skills/merge-pull-requests/SKILL.md) | 01-31 | 12-10 | 27/32 | 14 | 19 | Keep |
| [`neon-postgres`](../../skills/neon-postgres/SKILL.md) | 02-28 | 02-28 | 1/1 | 0 | 7 | Optional • Neon operations |
| [`obsidian-bases`](../../skills/obsidian-bases/SKILL.md) | 05-21 | 05-21 | 0/1 | 0 | 19 | Optional • Vault database views |
| [`obsidian-cli`](../../skills/obsidian-cli/SKILL.md) | 05-21 | 06-05 | 1/2 | 0 | 8 | Optional • Local vault automation |
| [`obsidian-markdown`](../../skills/obsidian-markdown/SKILL.md) | 05-21 | 05-21 | 0/1 | 0 | 10 | Optional • Vault-specific syntax |
| [`ownership-runtime`](../../skills/ownership-runtime/SKILL.md) | 10-09 | 10-09 | 0/3 | 1 | 3 | Internal |
| [`parallel-infrastructure`](../../skills/parallel-infrastructure/SKILL.md) | 03-28 | 10-24 | 3/6 | 15 | 6 | Internal |
| [`parallel-review-implementation`](../../skills/parallel-review-implementation/SKILL.md) | 02-27 | 09-14 | 12/14 | 1 | 7 | Keep |
| [`parallel-review-plan`](../../skills/parallel-review-plan/SKILL.md) | 02-27 | 09-14 | 11/13 | 0 | 5 | Keep |
| [`performance-optimization`](../../skills/performance-optimization/SKILL.md) | 05-01 | 05-01 | 0/1 | 0 | 17 | Keep |
| [`plan-feature`](../../skills/plan-feature/SKILL.md) | 01-22 | 12-14 | 28/34 | 10 | 14 | Keep |
| [`plan-roadmap`](../../skills/plan-roadmap/SKILL.md) | 04-13 | 09-13 | 9/16 | 5 | 2 | Keep |
| [`playwright-validator`](../../skills/playwright-validator/SKILL.md) | 05-08 | 09-08 | 3/4 | 2 | 3 | Optional • Deployed frontend scenarios |
| [`prioritize-proposals`](../../skills/prioritize-proposals/SKILL.md) | 02-08 | 09-13 | 4/5 | 4 | 7 | Keep |
| [`project-context-refresh`](../../skills/project-context-refresh/SKILL.md) | 07-24 | 08-27 | 7/7 | 5 | 3 | Internal |
| [`project-context-runtime`](../../skills/project-context-runtime/SKILL.md) | 07-24 | 07-24 | 1/1 | 0 | 4 | Internal |
| [`prototype-feature`](../../skills/prototype-feature/SKILL.md) | 05-03 | 12-14 | 2/4 | 1 | 4 | Optional • Competing variants |
| [`quick-task`](../../skills/quick-task/SKILL.md) | 04-02 | 07-27 | 4/4 | 0 | 5 | Optional • Small vendor tasks |
| [`refine-roadmap`](../../skills/refine-roadmap/SKILL.md) | 08-28 | 10-09 | 4/5 | 3 | 7 | Keep |
| [`refresh-architecture`](../../skills/refresh-architecture/SKILL.md) | 02-14 | 10-03 | 10/10 | 5 | 7 | Keep |
| [`review-artifacts`](../../skills/review-artifacts/SKILL.md) | 05-23 | 07-20 | 2/2 | 3 | 5 | Optional • VS Code review |
| [`roadmap-runtime`](../../skills/roadmap-runtime/SKILL.md) | 04-13 | 08-28 | 3/3 | 9 | 2 | Internal |
| [`security-review`](../../skills/security-review/SKILL.md) | 02-20 | 08-16 | 8/10 | 0 | 6 | Keep |
| [`session-bootstrap`](../../skills/session-bootstrap/SKILL.md) | 04-11 | 12-10 | 12/14 | 0 | 5 | Keep |
| [`session-log`](../../skills/session-log/SKILL.md) | 03-27 | 12-14 | 9/12 | 12 | 5 | Keep |
| [`setup-coordinator`](../../skills/setup-coordinator/SKILL.md) | 02-23 | 08-25 | 14/14 | 1 | 2 | Keep |
| [`simplify`](../../skills/simplify/SKILL.md) | 05-01 | 08-02 | 3/4 | 0 | 8 | Keep |
| [`skill-audit`](../../skills/skill-audit/SKILL.md) | 09-16 | 10-13 | 0/2 | 2 | 3 | Keep |
| [`source-driven-development`](../../skills/source-driven-development/SKILL.md) | 05-01 | 05-01 | 0/1 | 0 | 8 | Internal |
| [`supabase-postgres-best-practices`](../../skills/supabase-postgres-best-practices/SKILL.md) | 02-28 | 04-18 | 2/2 | 0 | 71 | Optional • SQL and schema reviews |
| [`supervise`](../../skills/supervise/SKILL.md) | 08-16 | 10-09 | 17/22 | 9 | 6 | Keep |
| [`tech-debt-analysis`](../../skills/tech-debt-analysis/SKILL.md) | 04-06 | 08-27 | 5/6 | 1 | 4 | Keep |
| [`test-driven-development`](../../skills/test-driven-development/SKILL.md) | 05-01 | 05-01 | 0/1 | 0 | 17 | Keep |
| [`update-specs`](../../skills/update-specs/SKILL.md) | 01-31 | 07-20 | 2/3 | 1 | 8 | Keep |
| [`use-railway`](../../skills/use-railway/SKILL.md) | 02-28 | 07-20 | 3/3 | 0 | 115 | Optional • Railway deployments |
| [`validate-feature`](../../skills/validate-feature/SKILL.md) | 02-07 | 10-23 | 46/51 | 19 | 12 | Keep |
| [`validate-flows`](../../skills/validate-flows/SKILL.md) | 03-25 | 08-27 | 4/4 | 0 | 3 | Internal |
| [`validate-packages`](../../skills/validate-packages/SKILL.md) | 03-25 | 08-27 | 5/5 | 3 | 6 | Internal |
| [`vendor-status`](../../skills/vendor-status/SKILL.md) | 04-02 | 10-30 | 3/3 | 1 | 3 | Keep |
| [`vision`](../../skills/vision/SKILL.md) | 08-17 | 08-20 | 0/4 | 0 | 4 | Optional • Project direction workshops |
| [`worktree`](../../skills/worktree/SKILL.md) | 03-25 | 07-20 | 2/2 | 4 | 3 | Internal |

### Retired and renamed entries

| Period and evidence | Earlier entries | Current decision |
|---|---|---|
| Jan–Feb · `a4d4f353`, `06beaeb9` | Flat plan, implement and cleanup Markdown files and nested `openspec/{proposal,apply,archive}` | Use the feature lifecycle plus native OpenSpec or the CLI. |
| Feb · `65337116`, `8aeac644` | `improve-and-iterate` and `parallel-implement` | Use `iterate-on-implementation` and `implement-feature`. |
| Mar · `1e42edbb` | `linear-{cleanup-feature,explore-feature,implement-feature,iterate-on-implementation,iterate-on-plan,plan-feature,validate-feature}` and `parallel-{cleanup-feature,explore-feature,implement-feature,plan-feature,validate-feature}` | Keep unified tier selection and existing trigger aliases. The two `parallel-review-*` skills still have separate responsibilities. |
| Apr · `0d05185c`, `38bb9895` | `auto-dev-loop` and generated `openspec-{apply-change,archive-change,bulk-archive-change,continue-change,explore,ff-change,new-change,onboard,sync-specs,verify-change}` | Use `autopilot` and let the OpenSpec installation own the generated commands. |
| May · `be31038d` | `openspec-beads-worktree` | Leave retired. The coordinator tracker, worktree and DAG helpers cover its jobs. |
| Apr–Jul · `df3574ea`, `e5c021d0` | Nested mirrors and legacy `.agent`, `.codex`, `.gemini`, `.agents` and `.claude` copies | Maintain only the canonical source here. Sync the two supported mirrors after updating the checkout. |

## MCP and client integrations

| Added or changed | Need today | Recommendation |
|---|---|---|
| Jan 31 · `9f4798a5`, Mar · `bc861558`, `180dc393`, Jul · `e985fcff` | Coordination server, registration and cross-repo launcher | Keep for locks, work, handoffs and discovery. The server has 44 non-merge edits. Use the HTTP bridge when appropriate. Both current CLI targets start the absolute launcher and suppress DSN output. Keep the retired Gemini target out. |
| Feb 28 · `c62a4c4d` | Neon template and Railway, Supabase skills | Default Neon inspection to [read-only](https://neon.com/docs/ai/neon-mcp-server#read-only-mode). Use separate authorization for writes. Reuse a Railway connection only for Railway projects. Supabase guidance needs no MCP. |
| Apr 12 · `6c9684aa` | Claude profile switcher for coordination and newsletter-aggregator | Keep coordinator switching. The newsletter server belongs to another app. Require an explicit server or `all` to avoid touching unrelated user registrations. |
| May 1 · `23ffe48e` | Chrome DevTools example | Optional for live debugging. Use the [official package](https://github.com/ChromeDevTools/chrome-devtools-mcp) and isolated browser data. Keep Playwright for repeatable scenarios. |
| May 7–8 · `8fbcbe78`, `8fc13be1`, Jul · `50871690` | Langfuse project entry, skill template, per-client installer and Stop hook | Retain project tools. Switch to [bearer auth](https://langfuse.com/docs/api-and-data-platform/features/mcp-server) via environment references. Opt in to each global client. Tracing requires `LANGFUSE_ENABLED=true`. Review old Basic entries separately. |

The gen-eval MCP client and service are test infrastructure. They do not require
a permanent user registration. Tool availability from a connected app is
independent of repository-managed registrations.

### Vendor input review

All five [pinned sources](../../skills/vendor-manifest.json) had newer repository
heads at review time (`bash skills/fetch-vendor-skills.sh --check`). A changed
head alone does not establish which imported files changed. Keep the existing
source pins for this setup change. Compare per path before importing a new
snapshot. The fetcher can overwrite local integrations.

| Vendor | Pin → observed head | Preserve on refresh |
|---|---|---|
| Neon | `38c7da85` → `7fe7e4b6` | Read-only template and region-independent guidance |
| Railway | `fde1b6da` → `a4064f24` | Target selection and portable script paths |
| Supabase | `7a646f88` → `c9be0e93` | Nested Postgres reference and its upstream attribution |
| Langfuse | `af1aaf67` → `e2b82c9d` | Credential handling, wrapper opt-in and installed paths |
| Obsidian | `ac939873` → `43d0e1fa` | Five optional content tools and their file-specific triggers |

## Shared instruction history

| Revision | Decision today |
|---|---|
| Jan 22 · `3483569e` | The original OpenSpec pointer in `AGENTS.md` led to `openspec/AGENTS.md`. Keep that nested pointer retired after the Feb 17 workflow migration (`06beaeb9`). |
| Feb 12 · `7ab0818d` | `AGENTS.md` became a symlink to `CLAUDE.md`. Include the latter’s history through Sep 8 when reviewing shared rules. |
| Feb 28 · `c62a4c4d` | [Supabase AGENTS.md](../../skills/supabase-postgres-best-practices/AGENTS.md) is a vendor Postgres reference. Keep it scoped there. Ignore old copies under generated mirrors. |
| Mar–Apr · `9ca7ebba`, `3f762686`, `3ee7d706`, `dfc555c5`, `056b99bf` | Keep worktree isolation, sync-point guard, hybrid merges, coordinator issue tracking and branch overrides. Avoid reviving Beads and obsolete per-tier instructions. |
| May–Jun · `81aceb6f`, `5fe437b1` | Keep the worktree boundary and topic guides. Reference the existing catalogue and installer rather than duplicating large tables at startup. |
| Aug 3 · `870c92e3` | Keep the standing dispatch grant inside the named orchestrators and the explicit limits on unrelated delegation. |
| Sep 8 · `c12e5389` | Keep `AGENTS.md` canonical, the `@AGENTS.md` import in Claude Code and the archive-safe path helper. |
| Oct 9 · `472d766e` | Retain team-mode guidance without adding gates for solo work. |
| Nov 9 and 15 · `615f107d`, `1aec2dbf` | Retain named review providers, scope and exclusions. Keep Bash permission advice in the Claude-only file. |
| Dec 10–14 · `666a39db`, `d610298b`, `c252fbff` | Retain generated enforcement proofs, plan lint and principles. Use their source files and render checks to maintain the indexes. |
