# CLAUDE.md - Agent Coordinator Project Context

## Project Summary

For OpenBao work, use [the cutover guide](../docs/openbao-secret-management.md).
`agents.yaml` projects one role and policy per keyed agent and separate
identity-reader and egress-gateway service roles. Set `BAO_BOOTSTRAP_DIR` for
principal-specific wrapped bundles. `BAO_INTERNAL_ROLE_ID` and
`BAO_INTERNAL_SECRET_ID` authenticate only coordinator-internal reads at
`secret/coordinator`; they never authenticate agent or vendor reads. OpenBao
mode fails closed and does not accept a shared SecretID or static API-key
override.

This is a **multi-agent coordination system** that enables AI coding agents (Claude Code, Codex, Antigravity, Grok, Pi) to collaborate safely on shared codebases. It provides:

- **File locking** - Prevent merge conflicts when multiple agents edit files
- **Persistent memory** - Episodic memory for cross-session learning
- **Work queue** - Task assignment, tracking, and dependency management
- **Guardrails** - Detect and block destructive operations
- **Agent profiles** - Trust levels and operation restrictions
- **Audit trail** - Immutable log of all coordination operations

## Architecture

```
LOCAL AGENTS (Claude Code)     CLOUD AGENTS (Claude API)
         │                              │
         │ MCP (stdio)                  │ HTTP API
         ▼                              ▼
┌─────────────────┐           ┌─────────────────┐
│ coordination_   │           │ coordination_   │
│ mcp.py          │           │ api.py          │
└────────┬────────┘           └────────┬────────┘
         └────────────┬────────────────┘
                      ▼
              ┌───────────────┐
              │ Service Layer │
              │ (locks, memory│
              │  work_queue,  │
              │  guardrails,  │
              │  profiles,    │
              │  audit, ...)  │
              └───────┬───────┘
                      ▼
            ┌─────────────────┐
            │   PostgreSQL    │
            │ (file_locks,    │
            │  memory_*,      │
            │  work_queue)    │
            └─────────────────┘
```

## Key Files

| File | Purpose |
|------|---------|
| `src/coordination_mcp.py` | MCP server - tools for local agents |
| `src/coordination_api.py` | HTTP API - endpoints for cloud agents |
| `src/http_proxy.py` | HTTP proxy transport for MCP server (fallback when local DB unavailable) |
| `src/config.py` | Configuration from environment variables |
| `src/locks.py` | File locking service |
| `src/memory.py` | Episodic memory service |
| `src/code_search.py` | Semantic code-search service (`search_code` tool / `POST /search/code`, behind `CODE_SEARCH_ENABLED`) |
| `src/work_queue.py` | Task queue service |
| `src/guardrails.py` | Destructive operation detection |
| `src/profiles.py` | Agent profiles and trust levels |
| `src/audit.py` | Audit trail service |
| `src/policy_engine.py` | Authorization (native or Cedar) |
| `src/db.py` | Database abstraction layer |
| `src/db_postgres.py` | Direct PostgreSQL backend |
| `src/event_bus.py` | Generalized LISTEN/NOTIFY event bus |
| `src/notifications/` | Pluggable notifier (Gmail, Telegram, webhook channels) |
| `src/status.py` | Notification token lifecycle management |
| `src/watchdog.py` | Periodic health monitoring (stale agents, aging approvals) |
| `src/session_board.py` | Agent board read model behind `GET /status/agents`: handles, derived state, queued message counts |
| `src/messaging.py` | Message board service: posting, `@name` resolution, kind stamping, inbox, receipts, hop cap, rate limit, expiry |
| `src/messaging_api.py` | `/messages*` routes; every one answers 404 `messaging_disabled` while `COORDINATOR_MESSAGING_ENABLED` is off |
| `src/board_cli.py` | Terminal board: `agents`, `msg send/reply/inbox`, `board-key new` |
| `scripts/report_status.py` | Claude/Codex Stop hook for status reporting |
| `database/migrations/*.sql` | Database schema |

## Production Cloud API Path

- Primary production cloud write API runtime is `src/coordination_api.py`.
- Legacy `verification_gateway/` is retired and should not be used for runtime or new integration work.

## Development Commands

```bash
# Install dependencies
uv sync --all-extras

# Run MCP server (for testing)
python -m src.coordination_mcp --transport=http --port=8082

# Run HTTP API (separate-process mode — fast iteration)
python -m src.coordination_api  # Runs on :8081

# Or run the API in Docker for full deploy + smoke + e2e validation
# (uses the production Dockerfile, depends on the in-stack postgres)
docker compose --profile api up -d --build coordinator-api

# Run tests
pytest -m "not e2e and not integration"

# Type checking
mypy --strict src/

# Linting
ruff check .

# Verify Dockerfile COPY coverage for src/ imports
# (catches the class of bug where code imports from a local package
# that isn't bundled in the runtime container)
python scripts/check_docker_imports.py --data-dir cedar --data-dir profiles
```

## Dockerfile ↔ src/ Contract

The Dockerfile's selective `COPY` statements are effectively part of the deployment contract:
every local package imported by anything in `src/` must have a matching
`COPY <pkg>/ /app/<pkg>/` in the runtime stage, or the import will succeed in
tests (where the full source tree is mounted) but fail at runtime in production.

Two CI jobs enforce this contract:

1. **`check-docker-imports`** — a static analyzer (`scripts/check_docker_imports.py`)
   that parses every `.py` file under `src/`, collects top-level package names,
   and verifies each is either stdlib, installed in the venv, or COPY'd in the
   Dockerfile. Also auto-detects runtime data directories referenced via
   `Path(__file__).parent... / "dirname"` patterns and verifies those are
   COPY'd too. Fast (~1s), catches both import and data-directory bugs.
2. **`docker-smoke-import`** — builds the actual Docker image and runs a smoke
   test that imports the critical modules (`src.coordination_api`,
   `src.coordination_mcp`, `src.http_proxy`, `gen_eval.mcp_service`)
   inside the built container, then constructs the FastAPI app factory.
   Catches anything the static check misses (system libs, PYTHONPATH issues,
   lazy imports from third-party code).

If you add a new top-level package import in `src/`, add a matching `COPY`
statement to `Dockerfile` **and** update the smoke test's `modules` list.

## MCP Tools Available

When this MCP server is configured, these tools are available:

- `acquire_lock(file_path, reason?)` - Get exclusive file access
- `release_lock(file_path)` - Release a lock
- `check_locks(file_paths?)` - Check active locks
- `remember(event_type, summary, ...)` - Store a memory
- `recall(tags?, event_type?, limit?)` - Retrieve relevant memories
- `get_work(task_types?)` - Claim task from queue
- `complete_work(task_id, success, result?)` - Mark task done
- `submit_work(task_type, description, ...)` - Create subtask
- `check_guardrails(operation_text, file_paths?)` - Check for destructive patterns
- `get_my_profile()` - View agent profile
- `query_audit(agent_id?, operation?, limit?)` - Query audit trail
- `report_status(agent_id, change_id, phase, ...)` - Report agent status (heartbeat side effect)
- `send_message(body, to?, reply_to?, request_id?)` - Post to the message board (only registered when `COORDINATOR_MESSAGING_ENABLED` is on)
- `check_inbox(limit?)` - Read and receipt queued messages; the delivery path for harnesses without a printing hook
- `ack_message(message_id)` - Mark a delivered message as acted on

## HTTP API Endpoints

All write endpoints require `X-API-Key` header.

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/locks/acquire` | POST | Yes | Acquire file lock |
| `/locks/release` | POST | Yes | Release file lock |
| `/locks/status/{path}` | GET | No | Check lock status |
| `/memory/store` | POST | Yes | Store episodic memory |
| `/memory/query` | POST | Yes | Query memories |
| `/work/claim` | POST | Yes | Claim task |
| `/work/complete` | POST | Yes | Complete task |
| `/work/submit` | POST | Yes | Submit new task |
| `/guardrails/check` | POST | Yes | Check operation safety |
| `/handoffs/write` | POST | Yes | Write handoff document |
| `/handoffs/read` | POST | Yes | Read handoff documents |
| `/policy/check` | POST | Yes | Check policy authorization |
| `/policy/validate` | POST | Yes | Validate Cedar policy text |
| `/profiles/me` | GET | Yes | Get agent profile |
| `/audit` | GET | Yes | Query audit trail |
| `/reviews/jobs` | POST | Producer token or key | Enqueue a PR review job for a head SHA (supersedes older heads) |
| `/reviews/results` | POST | Yes (claimant) | Record a review pass's lane results; publishes the COMMENT review at quorum |
| `/reviews/rounds` | GET | Yes | Latest (or a given) review round for a PR head, with every lane |
| `/archetypes/resolve_for_phase` | POST | Yes | Resolve archetype + model + system_prompt for an autopilot phase (per-phase archetype resolution) |
| `/health` | GET | No | Health check |
| `/status/report` | POST | No | Report agent status (heartbeat side effect) |
| `/notifications/test` | POST | Yes | Send test notification to all channels |
| `/notifications/status` | GET | No | Channel health and config status |
| `/status/agents` | GET | Yes | Agent board: sessions grouped by project and change, with derived state |
| `/messages` | POST / GET | Yes (`X-Board-Key` for a person) | Post a message, or read a thread; flag-gated |
| `/messages/inbox` | GET | Yes | Deliveries waiting for the caller; reading marks nothing |
| `/messages/delivered` | POST | Yes | Receipt sent after a hook has printed a batch |

## Database Tables

**Core:**
- `file_locks` - Active locks with TTL
- `work_queue` - Task assignment
- `notification_tokens` - Short-lived reply tokens for email/messaging

**Memory:**
- `memory_episodic` - Past experiences (the only wired memory layer)

**Security:**
- `operation_guardrails` - Destructive patterns
- `agent_profiles` - Agent trust/permissions
- `audit_log` - Operation audit trail

## Environment Variables

```bash
# Required: choose ONE database backend

# Option A: PostgreSQL via ParadeDB (default for local dev — set DB_BACKEND=postgres)
DB_BACKEND=postgres
POSTGRES_DSN=postgresql://postgres:postgres@localhost:54322/postgres

# Option B: Supabase (cloud-managed alternative — set DB_BACKEND=supabase)
# DB_BACKEND=supabase
# SUPABASE_URL=https://xxx.supabase.co
# SUPABASE_SERVICE_KEY=...

# Agent identity
AGENT_ID=claude-code-1
AGENT_TYPE=claude_code

# HTTP proxy transport (optional fallback when local DB unavailable)
# When set, the MCP server probes POSTGRES_DSN at startup; if unreachable,
# it routes tool calls through the HTTP API at COORDINATION_API_URL instead.
COORDINATION_API_URL=https://coord.yourdomain.com
COORDINATION_API_KEY=your-api-key
COORDINATION_ALLOWED_HOSTS=coord.yourdomain.com  # SSRF allowlist for non-localhost

# HTTP API
API_HOST=0.0.0.0
API_PORT=8081
# Both are OPTIONAL. When unset, the identity map and the accepted-key allowlist are
# derived from agents.yaml — the registry is the single source of truth for agent
# identity and trust (see "Registry-derived identity" below). Setting the vars
# explicitly overrides the registry only when BAO_ADDR is unset. In OpenBao
# mode the Bao identity snapshot is the sole accepted-key allowlist; these
# values cannot restore or bypass a rotated key.
COORDINATION_API_KEYS=key1,key2
COORDINATION_API_KEY_IDENTITIES={"key1": {"agent_id": "agent-1", "agent_type": "codex"}}

# Registry-derived identity and profile sync (derive-agent-identity-from-registry)
# On startup the coordinator projects agents.yaml into the agent_profiles table:
# it upserts one row per registry agent (trust level and allowed operations derived
# from the entry's capabilities and trust level) and DISABLES enabled rows that are
# neither declared in the registry nor named in the unmanaged-profile allowlist
# (role profiles such as `evaluator`, which are not harness identities). Every
# mutation emits a `profile_sync` audit event. Sync failure fails boot loudly —
# deliberately unlike the other startup steps, which warn and continue.
PROFILE_SYNC_ENABLED=true   # default; set false to skip all sync writes (rollback lever)

# Cloudflare Access origin verification (SERVER side; see docs/cloudflare-access-setup.md)
# When both TEAM_DOMAIN and AUD are set (or CF_ACCESS_ENABLED=true), the API
# verifies the Cf-Access-Jwt-Assertion header Cloudflare injects and rejects
# any non-exempt request that did not transit Access (fail-closed). Unset in
# local/dev → pass-through, no behavior change.
CF_ACCESS_TEAM_DOMAIN=https://yourteam.cloudflareaccess.com
CF_ACCESS_AUD=<access-application-audience-tag>   # comma-separated for multiple apps
# CF_ACCESS_ENABLED=true                          # force on/off; inferred from the two above
# CF_ACCESS_EXEMPT_PATHS=/live,/ready,/health,/metrics   # default shown
# CF_ACCESS_JWKS_CACHE_SECONDS=3600

# Cloudflare Access service token (CLIENT side; set on cloud agents, not the server)
# CF_ACCESS_CLIENT_ID=<client-id>.access
# CF_ACCESS_CLIENT_SECRET=<client-secret>

# Compose `coordinator-api` service overrides (for `docker compose --profile api up`)
# Each operator-facing var has a docker-internal default that works out of the box.
COORDINATOR_POSTGRES_DSN=postgresql://postgres:postgres@postgres:5432/postgres  # default
COORDINATOR_API_KEYS=dev-key-001                                                # default
COORDINATOR_API_KEY_IDENTITIES={}                                               # default
COORDINATOR_AGENT_ID=cloud-coordinator                                          # default
COORDINATOR_AGENT_TYPE=coordinator                                              # default
AGENT_COORDINATOR_REST_PORT=8081                                                # host port for the API

# Notifications (optional — omit NOTIFICATION_CHANNELS to disable)
NOTIFICATION_CHANNELS=gmail              # gmail,telegram,webhook (comma-separated)
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=you@gmail.com
SMTP_PASSWORD=your-app-password
IMAP_HOST=imap.gmail.com
IMAP_PORT=993
IMAP_USER=you@gmail.com
IMAP_PASSWORD=your-app-password
NOTIFICATION_SENDER_EMAIL=you@gmail.com
NOTIFICATION_RECIPIENT_EMAIL=you@gmail.com
NOTIFICATION_ALLOWED_SENDERS=you@gmail.com
TELEGRAM_BOT_TOKEN=...                   # Optional: Telegram Bot API token
TELEGRAM_CHAT_ID=...                     # Optional: Telegram chat to notify
WEBHOOK_URL=https://ntfy.sh/my-topic     # Optional: generic webhook endpoint
WATCHDOG_INTERVAL_SECONDS=60             # Watchdog check frequency (default 60)

# Agent board and messaging (see docs/agent-coordinator.md)
COORDINATOR_MESSAGING_ENABLED=false      # default off: /messages* answer 404 and the three MCP tools are not registered
COORDINATION_BOARD_KEYS={}               # JSON map of human id -> SHA-256 of that person's board key (never the key itself)
BOARD_NOTIFICATION_HUMAN=...             # Person that inbound Telegram and email replies post as; unset = inbound relay off
BOARD_STALE_WORKING_SECONDS=900          # A working session with no report for this long reads as stale
BOARD_STALE_WAITING_SECONDS=86400        # Same, for a session waiting on its person
BOARD_MAX_AGENT_HOPS=3                   # Agent-to-agent chain length before a message is held
BOARD_RATE_LIMIT_COUNT=20                # Posts per sender per BOARD_RATE_LIMIT_WINDOW_SECONDS (600)
BOARD_MESSAGE_TTL_SECONDS=259200         # Undelivered deliveries expire after 72 hours

# Cross-host PR review queue (factory Phase 1; see src/review_routes.py)
REVIEW_PRODUCER_TOKEN=...                # Submit-only token for the GitHub Action producer;
                                         # authorizes POST /reviews/jobs and nothing else
REVIEW_ALLOWED_REPOS=owner/name          # Comma-separated allowlist; the producer token
                                         # reaches only these (empty = none)
REVIEW_MAX_PASSES=3                      # Claim passes before a job publishes as unreachable
REVIEW_GITHUB_APP_ID=...                 # GitHub App that posts the consolidated COMMENT
REVIEW_GITHUB_APP_INSTALLATION_ID=...    # review; publishing is off unless all three are set
REVIEW_GITHUB_APP_PRIVATE_KEY=...
REVIEW_GITHUB_API_URL=https://api.github.com  # default

# Adaptive model routing
ROUTING_ADAPTIVE=off                     # CLIENT side: on/true/1/yes delegates phase model resolution
                                         # to POST /routing/select_model; unset/off = static tiers
ROUTING_ADAPTIVE_TIMEOUT_SECONDS=2       # CLIENT side: bound on the router call (max 2); timeout = static
ROUTING_INCUMBENT_MARGIN=0.05            # SERVER side: utility lead an evidenced challenger needs over
                                         # the static incumbent. Evidence = posterior samples >= 1 or a
                                         # benchmark prior > 0; with none, the static model is kept.
                                         # Every decision records retention.reason: no-evidence,
                                         # below-margin, challenger-evidenced-above-margin,
                                         # incumbent-unresolved, incumbent-infeasible-evidenced-alternative,
                                         # incumbent-infeasible-no-evidenced-alternative, exploration-evidenced
```

## Current Implementation Status

- [x] Core schema designed
- [x] MCP server implemented (Phase 1-3 tools)
- [x] HTTP API implemented (service-layer delegation)
- [x] Service layer (locks, memory, work queue, guardrails, profiles, audit)
- [x] Policy engine (native + Cedar backends)
- [x] Agent discovery and heartbeat
- [x] Session handoff documents
- [x] Tests for coordination API
- [ ] E2E tests against running services
- [ ] Docker deployment
- [ ] Documentation
