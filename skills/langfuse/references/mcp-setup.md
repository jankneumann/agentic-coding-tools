# Langfuse MCP Server — Setup

Use the server for native access to project data. The table covers common prompt operations. Check the live tool list for other capabilities.

Documentation: https://langfuse.com/docs/api-and-data-platform/features/mcp-server

## Prompt tools

| Tool | Mode | Purpose |
|---|---|---|
| `mcp__langfuse__getPrompt` | Read | Fetch a specific prompt by name + version (or label) |
| `mcp__langfuse__listPrompts` | Read | List all prompts in the project |
| `mcp__langfuse__createTextPrompt` | Write | Create a new text-prompt version |
| `mcp__langfuse__createChatPrompt` | Write | Create a new chat-prompt version |
| `mcp__langfuse__updatePromptLabels` | Write | Move labels (e.g. `production`) between versions |

## Endpoints by region

| Region | URL |
|---|---|
| EU cloud | `https://cloud.langfuse.com/api/public/mcp` |
| US cloud | `https://us.cloud.langfuse.com/api/public/mcp` |
| Japan cloud | `https://jp.cloud.langfuse.com/api/public/mcp` |
| HIPAA cloud | `https://hipaa.cloud.langfuse.com/api/public/mcp` |
| Self-hosted | `<your-langfuse-host>/api/public/mcp` |

## Authentication

The [Langfuse MCP guide](https://langfuse.com/docs/api-and-data-platform/features/mcp-server)
uses a project secret as a bearer token. Export `LANGFUSE_SECRET_KEY` through
your secret manager **before starting the client**. Match the key to the region
and use a project key with the minimum permissions needed. For OpenBao, run

```bash
eval "$(bash "<skill-base-dir>/../bao-vault/scripts/langfuse_env.sh")"
test -n "$LANGFUSE_SECRET_KEY"
```

The helper can also provide the public key, host and legacy Basic token.
MCP setup itself needs no credentials. Avoid shell tracing and never print
key values. If a self-hosted version requires Basic auth, keep its compatible
registration until the server supports bearer tokens.

## Cross-agent registration

Run from the target repository. Choose the command for the intended scope.

```bash
# Claude Code project only, EU by default
bash "<skill-base-dir>/scripts/install-mcp.sh"

# Claude project plus both user-wide clients, US region
bash "<skill-base-dir>/scripts/install-mcp.sh" --host us --codex --grok
```

| Client | Registration | Credential source |
|---|---|---|
| [Claude Code](https://code.claude.com/docs/en/mcp) | Project `.mcp.json` | `Bearer ${LANGFUSE_SECRET_KEY}` expanded on launch |
| [Codex](https://developers.openai.com/codex/mcp/) | `--codex` runs `codex mcp add` | `bearer_token_env_var = "LANGFUSE_SECRET_KEY"` |
| [Grok](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/07-mcp-servers.md) | `--grok` runs `grok mcp add --scope user` | `Bearer ${LANGFUSE_SECRET_KEY}` expanded on launch |

Only request user-wide targets when the CLI is installed and that host is
appropriate across projects. The installer replaces the selected `langfuse`
entries. Review any custom tool restrictions first and reapply them as needed.
A client error can leave earlier targets updated. Correct it and rerun the same
command. Existing registrations in unselected clients remain unchanged.

**Migration.** Previously the default wrote Basic credentials to both user
configs. Select each previously configured client explicitly to replace those
entries, or remove its unused `langfuse` entry. Check for older Gemini entries
separately. Rotate any key that was exposed. Keep the legacy selectors separate
from positive flags. `--claude-only` skips both user clients, `--no-codex`
selects Grok, and `--no-grok` selects Codex. Combining both skip flags selects
only Claude Code.

Use `--repo-root DIR` to override the target directory. Choose `--host eu`,
`us`, `jp`, `hipaa`, or `--host self-hosted --url <full-MCP-URL>`. Verify the
destination before launching a client with credentials.

## Permission limits and verification

`--lock-read-only` requires an existing `.claude/settings.json`. It denies the
three prompt writes listed above for Claude Code. Other tools and clients
remain unaffected. For read-only access across tools, enforce the boundary
with project key permissions.

Restart the selected clients and call `listPrompts`. For a missing tool,
check the registration scope and restart. For an authentication error, check
the region, client environment and key permissions. Remove only the
`langfuse` entry to undo registration. [Session tracing](stop-hook.md) has
its own installer and opt-in.
