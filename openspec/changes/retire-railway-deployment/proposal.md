# Retire the Railway deployment

> Change ID: `retire-railway-deployment`

## Why

The coordinator moved from Railway to a self-hosted GX-10 stack on 2026-10-25.
Cloudflare reaches it through a tunnel, and Railway is no longer used. The specs,
config and docs still describe Railway as production.

- Two requirements exist only for Railway, and seven more mention it.
- No requirement describes the deployment in use. Its rules exist only as tests
  and scripts under `deploy/gx10/`.
- "Cloudflare Tunnel Configuration" requires the tunnel to publish OpenBao at
  `vault.<domain>` and the MCP transport at `mcp.<domain>`. The GX-10 secrets
  renderer refuses both, because that OpenBao holds every secret on the host.
  Anyone implementing the spec as written would expose it.
- "Tunnel Health Verification" expects an unauthenticated `curl` to return 200.
  Behind Cloudflare Access that result would mean the protection is missing.

## What Changes

- **Specs, `agent-coordinator`:** remove both Railway requirements, add two for the
  self-hosted deployment and its origin verification, and rewrite seven for the
  tunnel, including the two wrong ones above.
- **Specs, `setup-coordinator`:** the remote profile becomes `cloudflare`.
- **BREAKING, profiles:** `profiles/railway.yaml` is folded into
  `profiles/cloudflare.yaml`. Selecting `railway` fails and names the replacement.
- **BREAKING, scripts:** `setup_cloud.py` and `add_agent_keys.py` lose their Railway
  options. `add_agent_keys.py` instead writes the file that
  `provision-coordinator.sh --import-keys` reads.
- **Deleted:** `railway.toml`, `seed-from-railway.sh`, `migrate_railway_to_local.sh`,
  its `make migrate-to-local` target, and the Railway-to-local migration runbook.
- **Docs:** rewrite the cloud deployment and Cloudflare guides for the tunnel. In the
  GX-10 README keep the Access, token and tunnel setup, and drop the cutover steps.

## Approaches Considered

### Approach A: retire Railway in one change (Recommended)

- **Pros:** specs, code and docs agree at every commit on `main`; the unsafe tunnel
  requirement goes too.
- **Cons:** a wide diff, although most of it is deletion and prose.

### Approach B: correct the specs now, remove code and docs later

- **Pros:** small, and fixes the unsafe requirement soonest.
- **Cons:** the specs would describe a `cloudflare` profile the skill does not accept
  until the second change lands.

### Approach C: keep Railway as a supported alternative

- **Pros:** no breaking changes.
- **Cons:** nobody runs it, so nothing would catch it breaking.

## Impact

- Affected specs: `agent-coordinator`, `setup-coordinator`
- Affected code: `agent-coordinator/{profiles,scripts,Makefile}`,
  `skills/setup-coordinator/`, `deploy/gx10/`, `railway.toml`
- Anyone with `COORDINATOR_PROFILE=railway` must switch to `cloudflare`.
- The running GX-10 stack does not change: it reads neither profile file.
- Overlaps:
  - `followup-add-prime-agent-harness` also edits `test_setup_cloud.py`.
  - `clamp-trust-by-isolation-posture` relies on `add_agent_keys.py --isolation`,
    which stays.
  - Roadmap item `pca-03` later deletes `setup_cloud.py` entirely.

## Out of Scope

- Deleting the stopped Railway project or its rollback volume. That is an operator
  decision.
- The `use-railway` skill, which is general tooling.
- The CI image check builds amd64, while the GX-10 is arm64. Only its stated reason
  is corrected here. Services are expected to move to an x86 host, so changing the
  architecture is a separate decision.
- `/health` and `/ready` semantics, corrected in `correct-health-endpoint-spec`.
