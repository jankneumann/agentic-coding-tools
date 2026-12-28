# Tasks: retire the Railway deployment

## 1. Profiles and setup skill

- [ ] 1.1 Write failing tests: `cloudflare` resolves and loads without `railway.yaml`; `railway` exits non-zero and names `cloudflare`, from both the flag and `COORDINATOR_PROFILE`.
  **Spec scenarios**: setup-coordinator.2, setup-coordinator.3, agent-coordinator.12, agent-coordinator.13
  **Design decisions**: D2
  **Files**: `skills/tests/setup-coordinator/test_cli.py`, `agent-coordinator/tests/test_profile_loader.py`
  **Dependencies**: None
- [ ] 1.2 Fold `railway.yaml` into `cloudflare.yaml`, delete `railway.yaml`, and switch the setup skill and `.env.example` to `cloudflare`.
  **Design decisions**: D2
  **Files**: `agent-coordinator/profiles/cloudflare.yaml`, `agent-coordinator/profiles/railway.yaml`, `agent-coordinator/.env.example`, `skills/setup-coordinator/SKILL.md`, `skills/setup-coordinator/scripts/setup_coordinator.py`
  **Dependencies**: 1.1

## 2. Key scripts

- [ ] 2.1 Write failing tests: `add_agent_keys.py` output is mode 0600 and accepted by `provision-coordinator.sh --import-keys`; neither script calls the Railway CLI.
  **Spec scenarios**: agent-coordinator.6
  **Design decisions**: D3
  **Files**: `agent-coordinator/tests/test_add_agent_keys.py`, `agent-coordinator/tests/test_setup_cloud.py`
  **Dependencies**: None
- [ ] 2.2 Remove the Railway options from both scripts and the `cloud-setup` target, and write the import file.
  **Design decisions**: D3
  **Files**: `agent-coordinator/scripts/add_agent_keys.py`, `agent-coordinator/scripts/setup_cloud.py`, `agent-coordinator/Makefile`
  **Dependencies**: 2.1

## 3. Deployment contract

- [ ] 3.1 Test that the tunnel template publishes only the HTTP API and ends in a 404 rule, and that the renderer rejects a config naming each private service. Today's renderer test only searches the script's text.
  **Spec scenarios**: agent-coordinator.14, agent-coordinator.15, agent-coordinator.16
  **Design decisions**: D1
  **Files**: `agent-coordinator/tests/test_gx10_deployment.py`
  **Dependencies**: None
- [ ] 3.2 Verify that existing tests cover the remaining deployment and Access scenarios, and fill any gap.
  **Spec scenarios**: agent-coordinator.1, agent-coordinator.2, agent-coordinator.3, agent-coordinator.4, agent-coordinator.5
  **Files**: `agent-coordinator/tests/test_gx10_deployment.py`, `agent-coordinator/tests/test_cloudflare_access.py`
  **Dependencies**: None
- [ ] 3.3 Delete the Railway config and the one-time migration tools, along with everything that references them.
  **Design decisions**: D4
  **Files**: `railway.toml`, `deploy/gx10/seed-from-railway.sh`, `agent-coordinator/scripts/migrate_railway_to_local.sh`, `agent-coordinator/Makefile`, `agent-coordinator/tests/test_gx10_deployment.py`
  **Dependencies**: 2.2, 3.1

## 4. Docs

- [ ] 4.1 Rewrite the deployment and Cloudflare guides for the tunnel, including the credential-free and service-token health checks and the allowlist examples.
  **Spec scenarios**: agent-coordinator.6, agent-coordinator.7, agent-coordinator.8, agent-coordinator.9, agent-coordinator.10, agent-coordinator.11, agent-coordinator.17, agent-coordinator.18, agent-coordinator.19, agent-coordinator.20
  **Files**: `docs/cloud-deployment.md`, `docs/cloudflare-setup.md`, `docs/cloudflare-access-setup.md`, `agent-coordinator/README.md`
  **Dependencies**: 1.2, 2.2
- [ ] 4.2 Reduce the GX-10 README's cutover section to the setup a rebuild needs, delete the Railway migration runbook, and fix links to it.
  **Design decisions**: D4
  **Files**: `deploy/gx10/README.md`, `docs/coordinator-railway-to-local-migration.md`, `docs/local-migration.md`, `docs/guides/documentation.md`, `agent-coordinator/cloudflared/config.yaml`
  **Dependencies**: 3.3
- [ ] 4.3 Correct leftover Railway comments and examples. Keep the `.railway-vars` ignore rule and the guard patterns.
  **Design decisions**: D5
  **Files**: `agent-coordinator/Dockerfile`, `agent-coordinator/.dockerignore`, `.github/runner-lanes.yaml`, `docs/cross-repo-setup.md`, `docs/cloud-session-hooks.md`, `skills/coordination-bridge/scripts/coordination_bridge.py`
  **Dependencies**: 3.3

## 5. Verification

- [ ] 5.1 Search for remaining Railway references and confirm each is history, general tooling, or listed in D5. Run the coordinator and skills test suites, and sync the runtime skill copies.
  **Spec scenarios**: agent-coordinator.1, setup-coordinator.3
  **Files**: None
  **Dependencies**: 1.2, 2.2, 3.2, 4.1, 4.2, 4.3
