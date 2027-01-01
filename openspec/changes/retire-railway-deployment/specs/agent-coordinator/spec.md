## ADDED Requirements

### Requirement: Self-Hosted Production Deployment

The coordinator's production deployment SHALL run the coordination API, its own ParadeDB Postgres and a Cloudflare Tunnel connector as containers on an operator-controlled host. The tunnel SHALL be the only inbound path from the internet.

#### Scenario: No port is published on the host
- **WHEN** the production compose file is evaluated
- **THEN** no service SHALL publish a port on the host

#### Scenario: Tunnel connector is isolated from shared services
- **WHEN** the tunnel connector is running
- **THEN** it SHALL be attached only to the coordinator's private network and its own outbound network
- **AND** it SHALL NOT be attached to a network shared with another deployment

#### Scenario: API does not read the secret store
- **WHEN** the coordination API starts
- **THEN** its secrets SHALL already be rendered to a runtime environment file by a separate step
- **AND** the API container SHALL NOT hold credentials for the secret store

### Requirement: Public Origin Verification

A coordination API published through the tunnel SHALL verify for itself that each request passed Cloudflare Access, except for configured exempt paths and trusted peers.

#### Scenario: Request without an Access assertion
- **WHEN** a request to a non-exempt path arrives without a valid Cloudflare Access assertion
- **AND** its TCP peer is not a configured trusted peer
- **THEN** the API SHALL reject the request

#### Scenario: Access settings are missing
- **WHEN** Access verification is enabled and the team domain or audience is not set
- **THEN** the API SHALL fail to start instead of serving requests unverified

## MODIFIED Requirements

### Requirement: Cloud Deployment Guide

A deployment guide MUST document the self-hosted production setup: ParadeDB Postgres configuration, secrets and API key provisioning, Cloudflare Tunnel and Access configuration, migration execution, and verification steps.

#### Scenario: Follow deployment guide to production
- **WHEN** an operator follows `docs/cloud-deployment.md` and the host runbook it links to
- **THEN** they SHALL have a working coordination API and ParadeDB Postgres reachable through the tunnel
- **AND** cloud agents that present an Access service token SHALL be able to call `/health` and receive a 200 response

#### Scenario: Database migration execution
- **WHEN** the coordination API starts against a database with pending migrations
- **THEN** all pending migration files SHALL be applied
- **AND** the guide SHALL document how to confirm that they were applied

### Requirement: SSRF Allowlist Documentation

The coordination bridge MUST document how to configure `COORDINATION_ALLOWED_HOSTS` for cloud deployment URLs, covering Cloudflare custom domains and wildcard patterns.

#### Scenario: Cloud URL in SSRF allowlist
- **WHEN** `COORDINATION_ALLOWED_HOSTS` includes the deployment hostname
- **THEN** the coordination bridge SHALL allow HTTP requests to that host
- **AND** requests to unlisted hosts SHALL still be blocked

#### Scenario: Cloudflare custom domain in SSRF allowlist
- **WHEN** `COORDINATION_ALLOWED_HOSTS` includes a Cloudflare custom domain
- **THEN** the coordination bridge SHALL allow HTTP requests to that domain

### Requirement: Cloudflare Zone and DNS Configuration

The operator runbook SHALL document how to add a domain to Cloudflare, configure the DNS zone, and route the coordinator's subdomain to the named tunnel.

#### Scenario: DNS route to the tunnel
- **WHEN** the operator routes `coord.<domain>` to the named tunnel
- **THEN** the DNS record SHALL be proxied by Cloudflare and point to the tunnel
- **AND** responses SHALL include a `CF-Ray` header confirming Cloudflare edge routing

#### Scenario: Encryption to the origin
- **WHEN** a client calls `https://coord.<domain>`
- **THEN** Cloudflare SHALL terminate TLS at the edge
- **AND** traffic from Cloudflare to the connector SHALL travel inside the encrypted tunnel

### Requirement: Cloudflare Deployment Profile

The coordinator SHALL provide a deployment profile (`profiles/cloudflare.yaml`) that extends the base profile and configures HTTP access through a Cloudflare-managed domain.

#### Scenario: Profile loads with custom domain
- **WHEN** the profile is loaded with `CUSTOM_DOMAIN` set
- **THEN** `coordination_allowed_hosts` SHALL include the coordinator subdomain (e.g., `coord.<domain>`)
- **AND** the transport SHALL be set to `http`

#### Scenario: Profile is self-contained
- **WHEN** the cloudflare profile is loaded
- **THEN** it SHALL define the Postgres DSN, API host and port, and worker settings itself
- **AND** it SHALL inherit only from the base profile

### Requirement: Cloudflare Tunnel Configuration

The coordinator project SHALL include a templateable Cloudflare Tunnel configuration file that publishes the coordinator HTTP API through a named tunnel. The tunnel SHALL NOT publish the secret store, a database, or the MCP transport.

#### Scenario: Ingress routing
- **WHEN** the cloudflared daemon starts with the provided config template
- **THEN** it SHALL route `coord.<domain>` to the coordinator HTTP API
- **AND** the template SHALL contain no ingress rule for the MCP transport, OpenBao or Postgres

#### Scenario: Catch-all rule safety
- **WHEN** a request arrives for an unrecognized hostname
- **THEN** the tunnel SHALL return HTTP 404
- **AND** it SHALL NOT forward the request to any local service

#### Scenario: Production refuses an unsafe tunnel configuration
- **WHEN** the production tunnel configuration names the secret store, a database or the MCP transport
- **THEN** the secrets renderer SHALL exit with an error before the stack starts

### Requirement: SSRF Allowlist Custom Domain Support

The coordination bridge's SSRF allowlist SHALL accept Cloudflare custom domains when configured via `COORDINATION_ALLOWED_HOSTS`, with documentation examples.

#### Scenario: Custom domain in SSRF allowlist
- **WHEN** `COORDINATION_ALLOWED_HOSTS` includes `coord.customdomain.com`
- **THEN** the coordination bridge SHALL allow HTTP requests to `https://coord.customdomain.com`
- **AND** requests to unlisted hosts SHALL still be blocked

#### Scenario: Wildcard subdomain pattern
- **WHEN** `COORDINATION_ALLOWED_HOSTS` includes `*.customdomain.com`
- **THEN** the coordination bridge SHALL allow requests to any subdomain of `customdomain.com`

### Requirement: Tunnel Health Verification

The operator runbook SHALL include verification steps that confirm both that the coordinator is reachable through the tunnel and that Cloudflare Access protects it.

#### Scenario: Health check without credentials
- **WHEN** the operator runs `curl https://coord.<domain>/health` without an Access service token
- **THEN** Cloudflare SHALL answer with a redirect or HTTP 403
- **AND** the runbook SHALL state that an answer from the coordinator means Access is not protecting it

#### Scenario: Health check with a service token
- **WHEN** the operator sends the same request with a valid Access service token
- **THEN** the response SHALL be HTTP 200 with a valid health payload from the coordinator
- **AND** the response SHALL include a `CF-Ray` header

## REMOVED Requirements

### Requirement: Railway Deployment Configuration

**Reason**: Railway is no longer used. The coordinator is self-hosted behind a Cloudflare Tunnel.

**Migration**: "Self-Hosted Production Deployment" describes the replacement; `deploy/gx10/README.md` is its runbook.

### Requirement: Railway Custom Domain Configuration

**Reason**: The custom domain now routes to the tunnel, not to a Railway service.

**Migration**: See "Cloudflare Zone and DNS Configuration".
