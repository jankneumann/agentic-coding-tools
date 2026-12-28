## MODIFIED Requirements

### Requirement: Profile-Aware Setup

The setup-coordinator skill SHALL accept a `--profile <local|cloudflare>` argument and drive setup steps from the active profile.

Responsibility for each setup step SHALL be explicit. Profile resolution, precondition checking, harness detection, the permissions allow-list write, and capability reporting SHALL be performed by the skill's own script entrypoint rather than by shell fragments narrated in `SKILL.md`. Container lifecycle, MCP-server registration, and hook installation SHALL remain operator-invoked commands published by the coordinator checkout; the skill SHALL report whether each has taken effect and SHALL NOT perform them itself. No clause of this requirement SHALL oblige the entrypoint to perform a step that another clause forbids it from reaching.

- When `--profile` is not provided, the skill SHALL read `COORDINATOR_PROFILE` env var, defaulting to `"local"`
- The skill SHALL read `agents.yaml` to determine which agents to configure, resolving its location from the `AGENTS_YAML` env var when set and otherwise from `$COORDINATOR_DIR/agents.yaml`
- The skill SHALL check for `.secrets.yaml` and, when it is missing, SHALL report the exact copy command to run from `.secrets.yaml.example` rather than performing the copy itself
- Profile resolution SHALL be implemented against the profile YAML directly and SHALL NOT import `agent-coordinator` source modules

#### Scenario: Local profile setup
- **WHEN** `--profile local` is specified
- **THEN** the skill SHALL report, for each of the following, whether it is satisfied and — when it is not — the exact operator command that satisfies it:
  1. Container runtime present (Docker / Podman)
  2. ParadeDB container running and healthy
  3. MCP server registered in the vendor's own configuration
  4. Coordination tools discoverable through the registered MCP server
- **AND** SHALL report capability flags
- **AND** SHALL NOT start containers, write vendor MCP configuration, or install hooks itself
- **AND** SHALL NOT reference `agent-coordinator` internal functions as the source of registration values, since a sibling clause of this requirement forbids importing that source

#### Scenario: Cloudflare profile setup
- **WHEN** `--profile cloudflare` is specified
- **THEN** the skill SHALL:
  1. Verify `COORDINATION_API_URL` is resolved (from profile + secrets)
  2. Test API health via `curl $COORDINATION_API_URL/health`
  3. Verify API key acceptance on a write endpoint
  4. Run `coordination_bridge.py detect` to verify capability flags
  5. Report capability flags

#### Scenario: Retired profile name
- **WHEN** `railway` is selected through `--profile` or `COORDINATOR_PROFILE`
- **THEN** the skill SHALL exit non-zero
- **AND** the error SHALL name `cloudflare` as the replacement

#### Scenario: Secrets file missing
- **WHEN** `.secrets.yaml` does not exist
- **THEN** the skill SHALL report it as an unsatisfied precondition
- **AND** SHALL emit the exact command that copies `.secrets.yaml.example` to `.secrets.yaml`
- **AND** SHALL prompt the user to fill in real values before continuing
- **AND** SHALL NOT create the file itself, so that the settings allow-list write remains the entrypoint's only mutating operation

#### Scenario: Agents file resolved from configuration
- **WHEN** the skill resolves which agents to configure
- **THEN** it SHALL read the file named by `AGENTS_YAML` if that variable is set
- **AND** otherwise read `$COORDINATOR_DIR/agents.yaml`
- **AND** when neither location yields a readable file it SHALL report both locations it tried and exit non-zero rather than configuring a default agent set

#### Scenario: Agent roster is never fetched over the network
- **WHEN** the skill resolves the agent roster with `COORDINATION_API_URL` set in the environment
- **THEN** it SHALL resolve only from the filesystem locations named above
- **AND** SHALL NOT issue a network request to obtain a roster
- **AND** SHALL NOT fall back to a roster relative to the current working directory
