# Contracts — causal-trace-ids

Machine-readable interfaces for this change. They are the coordination boundary between the
parallel work packages and the surface later roadmap items (`ri-04`, `ri-18`, `ri-19`, `ri-08`)
build on.

| Sub-type | File | Status |
|---|---|---|
| JSON Schema | `schemas/trace-context.schema.json` | The trace envelope (`ActionTrace`, `EventTrace`, `Principal`). Promoted by task 1.2 to `openspec/schemas/` and to `skills/trace-context/install_assets/openspec/schemas/`; the three copies are pinned byte-identical by task 1.1 |
| OpenAPI | `openapi/v1.yaml` | Change-local draft: propagation headers, trace fields on audit / approval / handoff bodies, the two chain endpoints, error codes. The canonical per-area contracts under `openspec/contracts/agent-coordinator/openapi/` are edited by task 5.4 together with the routes, because `test_openapi_contract_verification.py` fails on a contracted operation that is not yet served |
| Database | `db/schema.sql`, `db/seed.sql` | Columns, constraints, indexes, function names and parameter lists that migration `047_causal_trace.sql` implements; a fixture chain |
| Events | `events/coordinator-event.schema.json` | The NOTIFY payload with the added top-level `trace` |
| Generated types | `generated/models.py` | Hand-derived dataclass stubs fixing names and shapes for both implementations |

## Evaluated and not applicable

- `generated/types.ts`: no TypeScript consumer reads the new fields in this change. The
  kanban UI may show them later; it would generate its types from the canonical OpenAPI then.

## Notes for implementers

- **Error bodies.** The coordinator's existing errors are FastAPI `{"detail": ...}` bodies.
  The four new error conditions (`causal_loop_guard`, `principal_required`,
  `unknown_principal`, `trace_mismatch`) and the 403 `principal_mismatch` return a problem
  object with a stable `code`, and also keep a top-level `detail` string so existing clients
  that read `detail` keep working.
- **Positional rule.** `on_behalf_of` ending in a human is enforced by `validate_chain()` in
  both libraries, not by JSON Schema. The fixture set under
  `skills/tests/trace-context/fixtures/chains/` is the shared oracle.
- **One context per operation.** `reparent_current(cause)` (coordinator `trace_context.py`)
  is the only way an operation's causal fields change after `establish_trace()`. It is called
  by `decide_request()` and by a handoff write that supplies an envelope, before their first
  write; the approval or handoff envelope, the audit entries, the event trace and the
  response headers then agree (design D17).
- **Audit operation names added by this change.** `trace.loop_guard_rejected` and
  `trace.action_recorded`. The second is written once per uploaded handoff that supplies an
  envelope and carries that envelope's fields, which is what puts phase-record actions in
  the spine.
- **Stability.** Within `schema_version: 1` no envelope field is added, removed or renamed
  (the schema is closed, so any field change is a new `schema_version`), and the chain text
  codec (`"agent, agent, human"`) does not change.
  `ri-04` depends on that promise for commit trailers.
