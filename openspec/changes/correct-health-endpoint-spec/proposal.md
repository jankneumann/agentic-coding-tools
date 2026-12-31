# Correct the health endpoint spec

> Change ID: `correct-health-endpoint-spec`

## Why

The `agent-coordinator` spec says `GET /health` returns HTTP 503 when the
database is unreachable. The code returns 200 with `"db": "unreachable"`, on
purpose: `/health` must not fail a liveness check over a database fault. Since
2026-04-04 (`1a6b5c6f`) the 503 has been the job of `GET /ready`, but the
requirement was not updated. It also contradicts `live-service-testing`, whose
smoke test expects 200 from `/health`.

The wrong text matters. The GX-10 coordinator ran without its database from
2026-11-16 to 2026-12-26 behind a container healthcheck that reads only the
status code of `/health`. By the spec, that check would have caught it.

No test covers either endpoint with an unreachable database.

## What Changes

- **Spec:** modify "Health Check with Database Connectivity". `/health` returns
  200 and reports the database in its body; `/ready` returns 503 when the
  database is unreachable. Only the `db` field names the database: `/ready` also
  returns 503 when agent identities are not usable.
- **API contract:** `health.yaml` still promised the 503 on `/health`. It is
  written by hand, so archiving this change would not have corrected it. The new
  enum values count as breaking and are acknowledged in
  `contracts/accepted-breaking-changes.yaml`.
- **Tests:** pin both endpoints for a reachable, a refused and an unresponsive
  database, including the two-second limit.
- **No runtime change.**

## Approaches Considered

### Approach A: correct the spec to match the code (Recommended)

- **Pros:** no deployment changes behaviour; `/live`, `/ready` and `/health`
  keep distinct meanings; agrees with `live-service-testing`.
- **Cons:** a check on the `/health` status code still cannot see a database
  fault. The requirement now says so.

### Approach B: change `/health` to return 503

- **Pros:** existing checks on `/health` would notice a dead database.
- **Cons:** duplicates `/ready`. The GX-10 and local compose healthchecks both
  use `/health`, so a database fault would also mark the API container
  unhealthy.

## Impact

- Affected specs: `agent-coordinator`
- Affected contract: `openspec/contracts/agent-coordinator/openapi/health.yaml`
- Affected code: `agent-coordinator/tests/test_coordination_api.py` only

## Out of Scope

- The local and GX-10 compose healthchecks and `probe_http_api` in `http_proxy.py`
  give `/health` two seconds, the same as the connect limit. A database that never
  answers can still time them out, so the container is marked unhealthy or the API
  is taken to be down. Raising those timeouts changes runtime behaviour.
- The Railway requirements in `agent-coordinator` and `setup-coordinator` are
  obsolete: the coordinator runs on the GX-10 behind a Cloudflare Tunnel. Retiring
  them and specifying the current deployment needs its own change.
- The two-second limit covers connecting, not the query that follows. A database
  that accepts a connection and then stalls can hold `/health` and `/ready` open.
- The compose healthchecks give `/health` two seconds, the same as the connect
  limit. A database that never answers can therefore still fail the liveness check.
  Raising that timeout changes a deployment, so it needs its own change.
