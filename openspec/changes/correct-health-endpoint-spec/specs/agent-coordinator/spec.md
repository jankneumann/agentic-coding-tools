## MODIFIED Requirements

### Requirement: Health Check with Database Connectivity

The `/health` endpoint MUST include a database connectivity check that reports both API and database status in the response body. It SHALL return HTTP 200 whether or not the database is reachable, so that a database fault does not fail a liveness check. The `/ready` endpoint SHALL run the same check, report it in its `db` field, and return HTTP 503 when the database is unreachable. `/ready` also returns HTTP 503 when agent identities are not usable, so its status code says that a required dependency is unavailable, not which one. A consumer that must know whether the database is reachable SHALL read the `db` field of either endpoint, and SHALL NOT use the status code of `/health`.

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

#### Scenario: Readiness failure with a reachable database
- **WHEN** a GET request is made to `/ready`, the database is reachable and agent identities are not usable
- **THEN** the response SHALL include `"db": "connected"` and `"identity": "degraded"` with HTTP 503
