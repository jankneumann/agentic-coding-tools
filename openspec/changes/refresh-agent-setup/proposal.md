# Refresh skill discovery and MCP setup

## Why

The annual review found conflicting skill inventories and client setup instructions.
The installer could persist an encoded Langfuse credential in unrelated client
configs. A registered Stop hook could also enable transcript uploads even with
tracing disabled. Operators need to know what a sync or registration will change.

## What Changes

- Keep all workflow and optional skills, shorten discovery descriptions and
  distinguish direct commands from internal helpers in both indexes.
- Keep shared instructions in AGENTS.md and preserve the dispatch and review
  grants. Update the install, client scope and handoff guides.
- **BREAKING** Langfuse registration defaults to the project. Use explicit
  user client flags and supply the project secret at launch. Enable session
  tracing only with an explicit opt-in.
- **BREAKING** Select a server or both when switching Claude MCP profiles.
  Register the coordinator through its portable launcher, use the read-only
  Neon template and correct the Chrome DevTools package.

## Impact

Affects skill metadata, documentation generation, toolkit setup scripts and
client registration examples. The coordinator API and database are unchanged.
Existing user configs stay in place until explicitly reconfigured. Basic-only
self-hosted deployments should retain their compatible registration until
upgraded. See the [annual review](../../../docs/reports/agent-setup-2026.md)
and [migration guide](../../../docs/cross-repo-setup.md#mcp-server-access).
