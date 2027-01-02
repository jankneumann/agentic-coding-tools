# Cross-Repo Setup Guide

How to set up a new repository to use the skills, scripts, and MCP servers
from `agentic-coding-tools`.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) installed
- A supported client such as Claude Code or Codex. Claude-specific steps below are optional.
- `agentic-coding-tools` cloned locally (skills source)

## Quick Start

Replace `your-repo` with the destination checkout name.

```bash
# From the agentic-coding-tools directory:
cd ~/Coding/agentic-coding-tools

# Install skills into the target repo
bash skills/install.sh \
  --target "$HOME/Coding/your-repo" \
  --mode rsync \
  --deps none --python-tools none
```

This copies all skills (SKILL.md + scripts/) into `<your-repo>/.claude/skills/`
and `<your-repo>/.agents/skills/`.

Before syncing, `install.sh` validates `skills/install-manifest.json` and the
complete portable payload. The install stops if a skill references private
coordinator source, a canonical source-tree command, an escaping local link, or
an undeclared skill/library. After syncing, verify that both installed runtime mirrors still match the canonical payload without changing the consumer:

```bash
cd ~/Coding/agentic-coding-tools
bash skills/install.sh --target "$HOME/Coding/your-repo" --check
```

Changes that move behavior between coordinator and skills boundaries must also
run the clean-consumer regression suite:

```bash
cd ~/Coding/agentic-coding-tools/skills
uv run pytest tests/install_sh/test_consumer_portability.py -q
```

That suite installs both `.claude/skills/` and `.agents/skills/` into a temporary
repository with no canonical `skills/` or `agent-coordinator/` tree, then runs
the safe smoke entry points declared by the installed manifest.

## Step-by-Step Setup

### 1. Install Skills

```bash
cd ~/Coding/agentic-coding-tools

bash skills/install.sh \
  --target "$HOME/Coding/your-repo" \
  --mode rsync \
  --deps none --python-tools none
```

**Flags explained:**

| Flag | Purpose |
|------|---------|
| `--target <path>` | Base directory of the target repo |
| `--mode rsync` | Copy files (not symlinks — works across git repos) |
| `--force` | Optional. Replace conflicting destination types only after reviewing them |
| `--deps none` | Skip per-skill dependency hooks (target repo manages its own deps) |
| `--python-tools none` | Skip pytest/mypy/ruff bootstrap (target repo has its own venv) |

**Re-syncing after skill updates:**

Run the same command again. `--mode rsync` is idempotent.

### 2. Create Python Environment

If the target repo has a `pyproject.toml`:

```bash
cd "$HOME/Coding/your-repo"
uv sync --all-extras
```

If not, create a minimal one:

```bash
cd "$HOME/Coding/your-repo"
uv init
uv sync
```

### 3. Optional Claude Code settings

Merge only the rules and hooks needed by the consumer. Include the SessionStart entry only if you also install the script in step 4. Review each allowed domain.

```json
{
  "permissions": {
    "allow": [
      "WebFetch(domain:localhost)",
      "WebFetch(domain:*.rotkohl.ai)",
      "WebFetch(domain:api.github.com)",
      "WebFetch(domain:raw.githubusercontent.com)"
    ],
    "deny": [
      "Bash(rm -rf *)",
      "Bash(git reset --hard *)",
      "Bash(git clean *)",
      "Read(~/.aws/**)",
      "Read(**/.env)",
      "Read(**/.env.*)"
    ]
  },
  "hooks": {
    "SessionStart": [{
      "matcher": "",
      "hooks": [{
        "type": "command",
        "command": "\"$CLAUDE_PROJECT_DIR\"/scripts/bootstrap-cloud.sh",
        "timeout": 300
      }]
    }]
  }
}
```

Add coordinator lifecycle hooks if you want session registration/handoff
(copy from [session bootstrap](../skills/session-bootstrap/SKILL.md#2-claudesettingsjson--hooks)).

### 4. Create Bootstrap Script (Optional)

For cloud sessions that need environment verification on start/resume,
create `scripts/bootstrap-cloud.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
log() { echo "[bootstrap] $*" >&2; }

# Verify venv
if [[ ! -f "$PROJECT_DIR/.venv/bin/activate" ]]; then
    log "Creating venv..."
    cd "$PROJECT_DIR" && uv sync --all-extras
fi

# Verify skills
if [[ ! -d "$PROJECT_DIR/.claude/skills" ]]; then
    log "Skills missing — run install.sh from agentic-coding-tools"
fi

log "Bootstrap complete"
```

### 5. Commit the installed skills in a consumer

Review the staged diff, including any changed OpenSpec assets. Add only the
mirrors you installed and omit `.claude/settings.json` if unchanged or absent.
This toolkit repository itself ignores both mirrors and writes no stamp.

```bash
cd "$HOME/Coding/your-repo"
git add .claude/skills/ .agents/skills/ .agentic-toolkit/stamp.json
git commit -m "chore: install agentic-coding-tools skills"
```

Skills are committed as copies (not symlinks) so the repo is self-contained
and cloud environments work without access to `agentic-coding-tools`.

## MCP Server Access

### Choose the smallest scope

Check the tools already available to the client first. Installing skills copies
templates and scripts. It does not activate their MCP servers. Shared config
should contain only placeholders for credentials.

| Need | Suggested setup |
|---|---|
| Coordinator locks, queue, handoffs or issues | Use `/setup-coordinator` for diagnostics. For one CLI run `make -C agent-coordinator claude-mcp-setup` or `make -C agent-coordinator codex-mcp-setup` from a stable toolkit clone. Hosted sessions can use `coordination-bridge` over HTTP. |
| Langfuse project tools | The toolkit root ships a Claude project entry. [Register explicitly in other repositories](#adopting-langfuse-in-another-repo). |
| Neon branch inspection | Merge the [read-only template](../skills/neon-postgres/.mcp/mcp.json) into a selected client. [Restrict access to one project](https://neon.com/docs/ai/neon-mcp-server#project-scoped-mode) when possible. |
| Railway operations | Reuse an existing Railway connection or use the [Railway CLI skill](../skills/use-railway/SKILL.md). No project registration is required. |
| Interactive Chrome debugging | Use [Chrome DevTools MCP](../skills/browser-testing-with-devtools/SKILL.md#installation) with isolated browser data. Playwright validation has its own runner. |
| Newsletter ingestion and search | Use the optional `aca` profile only with that separate application. |

[Claude Code scopes](https://code.claude.com/docs/en/mcp#local-scope) for a
server name resolve in local, project, then user order.

| Scope | Where the server lives |
|---|---|
| Local to one developer and project | `~/.claude.json` under the project path |
| Shared project | `<repo>/.mcp.json` |
| All projects for a user | Top-level `mcpServers` in `~/.claude.json` |

Claude permissions and hooks belong in settings files. [Codex MCP](https://developers.openai.com/codex/mcp/)
uses `config.toml` and supports project settings in trusted projects.
Avoid registering the same server in multiple scopes.

### Switching between local and cloud

The toolkit’s `scripts/mcp-profile.sh` replaces selected **Claude user** entries.
It resolves credentials at switch time, so the resulting client config is
sensitive. Prefer a stable toolkit clone for absolute paths. Set `POSTGRES_DSN`
for local coordination or `COORDINATION_API_URL` and `COORDINATION_API_KEY` for the
remote coordinator. The coordinator always launches over stdio via `run_mcp.py`.
For the separate newsletter app, set `ACA_PROJECT_DIR` for local stdio or
`ACA_MCP_URL` and `ACA_MCP_ADMIN_KEY` for remote SSE.

```bash
scripts/mcp-profile.sh status
scripts/mcp-profile.sh list
scripts/mcp-profile.sh switch local coord
scripts/mcp-profile.sh switch cloud aca
```

Select `coord`, `aca` or `all` explicitly. Older commands with no server argument
need `all` to retain the former behavior. Restart Claude Code after switching.

### HTTP Transport for Cloud Sessions

In cloud coding sessions (Claude Code web, Codex), stdio MCP servers that
depend on another repo's venv won't work — the other repo isn't cloned.
Options:

1. **Run the MCP server as an HTTP service** (e.g., on Railway) and connect
   via SSE/streamable-http transport
2. **Bundle the MCP server** with the hosted environment
3. **Use the coordination HTTP bridge** (`coordination-bridge` skill) which
   auto-detects MCP vs HTTP and falls back accordingly

## Cloud vs CLI Differences

| Concern | CLI (local) | Cloud (Claude Code web / Codex) |
|---------|-------------|----------------------------------|
| Skills source | `install.sh --target` from local clone | Committed consumer mirrors or session bootstrap |
| Python venv | `uv sync` once, persists | `setup-cloud.sh` recreates each session |
| MCP servers | User-scope stdio with absolute paths | HTTP transport or bundled in repo |
| Coordinator | User-scope MCP (stdio to local DB or HTTP proxy) | HTTP bridge (`COORDINATION_API_URL`) |
| Docker/DB | Optional (`--skip-docker`) | Depends on the runner and its network access |

## Updating Skills

When skills are updated in `agentic-coding-tools`:

```bash
# Re-sync to target repo
cd ~/Coding/agentic-coding-tools
bash skills/install.sh \
  --target "$HOME/Coding/your-repo" \
  --mode rsync \
  --deps none --python-tools none

# Commit the updates in the target repo
cd "$HOME/Coding/your-repo"
git add .claude/skills/ .agents/skills/ .agentic-toolkit/stamp.json
git commit -m "chore: sync skills from agentic-coding-tools"
```

## Adopting Langfuse in another repo

For prompt management, choose a [Langfuse MCP endpoint](../skills/langfuse/references/mcp-setup.md)
matching the project key. In the **consumer** repository, run the installed
script from either mirror. It requires `jq`. This example targets EU cloud.

```bash
bash .claude/skills/langfuse/scripts/install-mcp.sh --host eu
```

The default updates only `.mcp.json`. Select `--codex` or `--grok` to also
register user-wide entries using the respective CLI. Launch clients with
`LANGFUSE_SECRET_KEY` supplied by the secret manager. Existing Basic-auth
users should check the [migration notes](../skills/langfuse/references/mcp-setup.md#cross-agent-registration)
before replacing their registrations.

**Optional session tracing** sends transcript data outside the checkout.
Only install the [Claude Stop hook](../skills/langfuse/references/stop-hook.md)
when that sharing is intended. The installer is
`python3 .claude/skills/langfuse/scripts/install_stop_hook.py`. The wrapper
requires `LANGFUSE_ENABLED=true` before resolving credentials. Leave it unset
for MCP access without session tracing.

## Reference

- [`skills/install.sh --help`](../skills/install.sh) — Full flag reference
- [`scripts/setup-cli.sh`](../scripts/setup-cli.sh) — One-time setup for agentic-coding-tools itself
- [`scripts/mcp-profile.sh`](../scripts/mcp-profile.sh) — MCP profile switcher (local ↔ cloud)
- [`session-bootstrap/SKILL.md`](../skills/session-bootstrap/SKILL.md) — Cloud hooks and wiring
- [Parallel Agentic Development](parallel-agentic-development.md) — Full parallel execution reference
