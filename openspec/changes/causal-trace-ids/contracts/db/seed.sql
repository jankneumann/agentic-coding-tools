-- causal-trace-ids — test fixture: one three-action chain, one broken chain, one
-- pre-change row. Used by test_causal_trace_migration.py and the integration test.
-- correlation C = 7a9c2f10-1c5e-4a2b-8f3d-5e6f7a8b9c0d

INSERT INTO audit_log (agent_id, agent_type, operation, success,
                       action_id, correlation_id, causation_id, hop, on_behalf_of, attribution_source, trace_origin)
VALUES
  -- root: a human request
  ('claude-local', 'claude_code', 'submit_work', true,
   '0b0e5a56-6b0f-4b5e-9a57-0c7a4c1d2e3f', '7a9c2f10-1c5e-4a2b-8f3d-5e6f7a8b9c0d', NULL, 0,
   '[{"id":"claude-local","kind":"agent"},{"id":"jan","kind":"human"}]', 'solo', '{"kind":"human_request"}'),
  -- child: two entries under one action (D2)
  ('claude-local', 'claude_code', 'claim_task', true,
   'c2d3e4f5-a6b7-4c8d-9e0f-1a2b3c4d5e6f', '7a9c2f10-1c5e-4a2b-8f3d-5e6f7a8b9c0d', '0b0e5a56-6b0f-4b5e-9a57-0c7a4c1d2e3f', 1,
   '[{"id":"claude-local","kind":"agent"},{"id":"jan","kind":"human"}]', 'solo', '{"kind":"human_request"}'),
  ('claude-local', 'claude_code', 'acquire_lock', true,
   'c2d3e4f5-a6b7-4c8d-9e0f-1a2b3c4d5e6f', '7a9c2f10-1c5e-4a2b-8f3d-5e6f7a8b9c0d', '0b0e5a56-6b0f-4b5e-9a57-0c7a4c1d2e3f', 1,
   '[{"id":"claude-local","kind":"agent"},{"id":"jan","kind":"human"}]', 'solo', '{"kind":"human_request"}'),
  -- grandchild by a delegated sub-agent
  ('worker-1', 'claude_code', 'complete_work', true,
   'd4e5f6a7-b8c9-4d0e-8f1a-2b3c4d5e6f70', '7a9c2f10-1c5e-4a2b-8f3d-5e6f7a8b9c0d', 'c2d3e4f5-a6b7-4c8d-9e0f-1a2b3c4d5e6f', 2,
   '[{"id":"worker-1","kind":"agent"},{"id":"claude-local","kind":"agent"},{"id":"jan","kind":"human"}]', 'asserted', '{"kind":"human_request"}'),
  -- broken chain: cause minted offline, never recorded here
  ('codex-local', 'codex', 'write_handoff', true,
   'e5f6a7b8-c9d0-4e1f-9a2b-3c4d5e6f7081', '11111111-2222-4333-8444-555555555555', '99999999-8888-4777-8666-555555555555', 4,
   '[{"id":"codex-local","kind":"agent"},{"id":"jan","kind":"human"}]', 'solo', '{"kind":"unknown"}');

-- a row written before the change: all trace columns NULL
INSERT INTO audit_log (agent_id, agent_type, operation, success)
VALUES ('claude-local', 'claude_code', 'acquire_lock', true);
