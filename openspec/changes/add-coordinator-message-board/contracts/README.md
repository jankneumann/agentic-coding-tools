# Message board contracts

- `openapi/v1.yaml`: the HTTP surface. It covers two changed routes
  (`POST /discovery/register`, `POST /status/report`), one route that the main spec already
  names and this change serves for the first time (`GET /status/agents`), and seven message
  routes. Every operation requires the coordinator key in `X-API-Key`. Posting or releasing as a
  person also requires that person's board key in `X-Board-Key`.
- `db/schema.sql`: the shape that migrations `047_agent_session_board.sql` and
  `048_agent_messages.sql` must produce. All columns added to `agent_sessions` are nullable or
  defaulted, so existing rows and existing callers are unaffected.
- `events/coordinator_message.schema.json`: the payload on the event bus channel
  `coordinator_message`. It has no body field and allows no extra properties.

## Who reads which file

| Package | Reads |
|---------|-------|
| `wp-session-status` | `openapi/v1.yaml` (register, status), `db/schema.sql` (047 part) |
| `wp-hooks` | `openapi/v1.yaml` (register, status, inbox, delivered) |
| `wp-messaging-core` | all three |
| `wp-kanban` | `openapi/v1.yaml` (status read, message routes) |
| `wp-notifications` | `events/coordinator_message.schema.json` |
| `wp-docs-bridge` | `openapi/v1.yaml` (message routes) |

## Relation to the canonical contracts

The files under `openspec/contracts/agent-coordinator/openapi/` are the source of truth that
`agent-coordinator/tests/test_openapi_contract_verification.py` checks the running app against.
Implementation copies each operation from `openapi/v1.yaml` into `discovery.yaml`, `status.yaml`
and a new `messages.yaml` there, and removes `GET /status/agents` from
`agent-coordinator/tests/openapi_contract_drift_baseline.yaml`, where it is listed today as
contracted but not served.

## No generated code

No models are generated from these files. The coordinator's request models are written by hand
in `coordination_api.py` and the new `messaging_api.py`, as the existing routes are, and the
contract verification test compares them with the canonical documents.
