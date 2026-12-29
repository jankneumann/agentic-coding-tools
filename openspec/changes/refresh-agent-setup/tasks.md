## 1. Discovery and guidance

- [x] 1.1 Audit definitions and history, align visibility and regenerate the inventory.
  - **Files**: skills/*/SKILL.md, skills/project-context-refresh/scripts/producer_documentation.py, docs/skills-catalogue.md, docs/architecture-analysis/skills-inventory.md, docs/reports/agent-setup-2026.md
  - **Dependencies**: None
  - **Spec scenarios**: skill-workflow.1
- [x] 1.2 Reconcile shared instructions, workflow and client setup guidance.
  - **Files**: AGENTS.md, CLAUDE.md, README.md, docs/guides/, docs/skills-workflow.md, docs/cross-repo-setup.md, agent-coordinator/README.md
  - **Dependencies**: 1.1
  - **Spec scenarios**: skill-workflow.1, skill-workflow.2

## 2. Registration and verification

- [x] 2.1 Update client registration, server defaults and the tracing opt-in.
  - **Files**: .mcp.json, skills/langfuse/, skills/neon-postgres/.mcp/mcp.json, scripts/mcp-profile.sh, agent-coordinator/Makefile
  - **Dependencies**: None
  - **Spec scenarios**: skill-workflow.2, skill-workflow.3, skill-workflow.4, skill-workflow.5
- [x] 2.2 Test discovery, installed references, registration and tracing with isolated clients.
  - **Files**: skills/tests/_shared/, skills/tests/docs/, skills/tests/project-context-refresh/, skills/tests/langfuse/, skills/tests/setup-coordinator/
  - **Dependencies**: 1.1, 2.1
  - **Spec scenarios**: skill-workflow.1, skill-workflow.2, skill-workflow.3, skill-workflow.4, skill-workflow.5
