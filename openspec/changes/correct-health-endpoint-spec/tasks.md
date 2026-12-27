# Tasks: correct the health endpoint spec

## 1. Spec

- [x] 1.1 Modify "Health Check with Database Connectivity" to give `/health` 200 and `/ready` 503 when the database is unreachable.
- [x] 1.2 `openspec validate correct-health-endpoint-spec --strict` passes.

## 2. Tests

- [x] 2.1 Pin `/health` and `/ready` for a reachable, a refused and an unresponsive database in `agent-coordinator/tests/test_coordination_api.py`.
