## MODIFIED Requirements

### Requirement: Health Check with Database Connectivity

The `/health` endpoint MUST include a database connectivity check that reports both API and database status in the response body. It SHALL return HTTP 200 whether or not the database is reachable, so that a database fault does not fail a liveness check. The `/ready` endpoint SHALL report the same connectivity check through its status code. A consumer that must detect an unreachable database SHALL use the status code of `/ready` or the `db` field of `/health`, not the status code of `/health`.

The database is unreachable when a connection fails or is not established within 2 seconds.

#### Scenario: Database is reachable
- **WHEN** a GET request is made to `/health` and the database is responsive
- **THEN** the response SHALL include `"status": "ok"` and `"db": "connected"` with HTTP 200

#### Scenario: Database is unreachable
- **WHEN** a GET request is made to `/health` and the database is unreachable
- **THEN** the response SHALL include `"status": "degraded"` and `"db": "unreachable"` with HTTP 200

#### Scenario: Readiness fails without the database
- **WHEN** a GET request is made to `/ready` and the database is unreachable
- **THEN** the response SHALL include `"status": "degraded"` and `"db": "unreachable"` with HTTP 503
