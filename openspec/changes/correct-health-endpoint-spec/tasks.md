# Tasks: correct the health endpoint spec

## 1. Tests

- [x] 1.1 Pin `/health` and `/ready` for a reachable, a refused and an unresponsive database, the two-second limit, and a `/ready` 503 that is not the database's fault.
  **Spec scenarios**: agent-coordinator.1 (reachable), agent-coordinator.2 (unreachable), agent-coordinator.3 (readiness fails), agent-coordinator.4 (readiness failure with a reachable database)
  **Files**: `agent-coordinator/tests/test_coordination_api.py`
  **Dependencies**: None

## 2. Spec

- [x] 2.1 Modify "Health Check with Database Connectivity" to give `/health` 200 and `/ready` 503 when the database is unreachable.
  **Files**: `openspec/changes/correct-health-endpoint-spec/specs/agent-coordinator/spec.md`
  **Dependencies**: 1.1
- [x] 2.2 Correct the `/health` and `/ready` responses in the hand-written API contract.
  **Files**: `openspec/contracts/agent-coordinator/openapi/health.yaml`
  **Dependencies**: 2.1
